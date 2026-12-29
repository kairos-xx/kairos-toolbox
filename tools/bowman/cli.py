# Copyright (c) 2026 Project contributors.
"""Command-line interface over the Bowman public API.

Every public module is reachable through ``bowman <domain> <verb>`` —
for example ``bowman delegation issue --issuer a --subject b --caps x``
or ``bowman keys rotate --path ring.json --key-id k1``.  Results are
written as JSON on stdout; failures exit non-zero with the message on
stderr.

In-memory managers are hydrated through their public methods from the
``--store`` JSON file so ``secrets``/``revocation``/``shortener`` verbs
remain useful across invocations.
"""

from __future__ import annotations

from dataclasses import asdict, fields, is_dataclass
from datetime import UTC, datetime, timedelta
from enum import Enum
from json import dumps, loads
from os import getpid
from pathlib import Path
from sys import argv, stdout
from typing import TYPE_CHECKING, Final, NoReturn, Protocol, final

from bowman.audit import AuditEvent, AuditRecord, HashChainAuditLog
from bowman.context import Deadline, RequestContext, RequestIdentity
from bowman.delegation import Delegation, DelegationManager, DelegationRequest
from bowman.elevation import ElevationGrant, PrivilegeBroker
from bowman.elevation_uri import ElevationURIManager, PrivilegedRegistry
from bowman.envelope import EnvelopeSigner, SignedEnvelope
from bowman.errors import BowmanError
from bowman.helper import HelperGrant, HelperGrantSigner
from bowman.identity import ExecutablePolicy
from bowman.json_types import JSONValue
from bowman.keys import KeyRing
from bowman.link import LinkEndpoint, LinkKind, SignedLinkManager
from bowman.models import (
    CallerInfo,
    SecurityContext,
    URIResponse,
    URIStatus,
)
from bowman.oauth import OAuthClient, PKCEPair
from bowman.protection import IdempotencyStore, RateLimiter, Redactor
from bowman.revocation import RevocationRegistry
from bowman.secrets import MemorySecretStore
from bowman.security import (
    AuthorizationPolicy,
    NonceStore,
    OAuthToken,
    SignedSessionManager,
    StaticOAuthValidator,
)
from bowman.shortener import UriShortener
from bowman.tmux import (
    TmuxFormat,
    TmuxStatusConfig,
    TmuxStatusManager,
)
from bowman.trace import SpanStatus, Trace
from bowman.trust import (
    AuthenticationStrength,
    Evidence,
    EvidenceKind,
    Principal,
    TrustLevel,
)
from bowman.uri import SignedURIManager
from bowman.validity import (
    ValidityCode,
    ValidityPolicy,
    ValidityResult,
    ValidityWindow,
)

if TYPE_CHECKING:
    from argparse import ArgumentParser, Namespace
    from collections.abc import Callable, Mapping, Sequence
    from dataclasses import Field
    from typing import ClassVar, TypeIs
else:
    from argparse import ArgumentParser
from bowman.elevation_uri import ArgumentValue
from bowman.uri import URIValue

type ArgValue = (
    str
    | int
    | float
    | bool
    | list[str]
    | None
    | JSONValue
    | frozenset[str]
    | tuple[str, ...]
    | datetime
    | Path
)
"""Namespace/JSON value kinds moved between argparse and dataclasses."""
type ScalarValue = str | int | float | bool | None
"""Scalar JSON kinds accepted for URI values and elevation arguments."""


class _DataShape(Protocol):
    """Structural shape of a dataclass instance.

    ``dataclasses.DataclassInstance`` only exists in Python 3.14+
    typesheds, so the CLI declares the attribute it relies on.

    """

    __dataclass_fields__: ClassVar[dict[str, Field[JSONValue]]]


type Emitted = (
    ArgValue | _DataShape | tuple[_DataShape, ...] | Mapping[str, ArgValue]
)
"""Value kinds ``_emit`` can serialise (dataclasses handled by ``_encode``)."""
type Options = dict[str, ArgValue]
"""Typed view over a parsed argparse namespace."""


@final
class Constants:
    """Grouped CLI constants.

    Attributes:
        store_name: Default filename for file-backed state.
        failure: Generic failure exit status.

    """

    store_name: Final[str] = "bowman-store.json"
    failure: Final[int] = 1


# -------------------------------------------------------------------
# Generic helpers
# -------------------------------------------------------------------
def _emit(*, value: Emitted) -> None:
    """Write one JSON line to stdout.

    Args:
        value: JSON-compatible value (dataclasses are converted).

    """
    _ = stdout.write(dumps(obj=value, default=_encode, sort_keys=True) + "\n")


def _is_dataclass(value: ArgValue | _DataShape, /) -> TypeIs[_DataShape]:
    """Check whether a value is a dataclass instance (not the class).

    Args:
        value: Value to check.

    Returns:
        Whether the value is a dataclass instance.

    """
    return is_dataclass(obj=value) and not isinstance(value, type)


def _encode(value: JSONValue, /) -> JSONValue:
    """Translate dataclass/enum/datetime values for ``json.dumps``.

    Args:
        value: Value to translate.

    Returns:
        A JSON-compatible representation.

    """
    result: JSONValue
    if _is_dataclass(value):
        result = asdict(obj=value)
    elif isinstance(value, datetime):
        result = value.isoformat()
    elif isinstance(value, timedelta):
        result = value.total_seconds()
    elif isinstance(value, Enum):
        result = value.value
    elif isinstance(value, (frozenset, set)):
        result = sorted(value, key=str)
    elif isinstance(value, tuple):
        result = list(value)
    elif isinstance(value, Path):
        result = str(object=value)
    else:
        result = str(object=value)
    return result


def _fail(*, message: str) -> int:
    """Print an error and return the failure status.

    Args:
        message: Human-readable error text.

    Returns:
        Failure exit status.

    """
    _ = stdout.write(f"error: {message}\n")
    return Constants.failure


# -------------------------------------------------------------------
# Typed namespace access — argparse attrs are otherwise unknown-typed
# -------------------------------------------------------------------
def _opts(*, args: Namespace) -> Options:
    """Return the parsed namespace as a typed mapping.

    Args:
        args: Parsed arguments.

    Returns:
        Attribute mapping keyed by destination name.

    """
    return args.__dict__


def _s(*, opts: Options, name: str, default: str = "") -> str:
    """Read a required-ish string option.

    Args:
        opts: Parsed options.
        name: Attribute name.
        default: Fallback when unset or not a string.

    Returns:
        String value.

    """
    value: ArgValue = opts.get(name)
    return value if isinstance(value, str) else default


def _o(*, opts: Options, name: str) -> str | None:
    """Read an optional string option.

    Args:
        opts: Parsed options.
        name: Attribute name.

    Returns:
        String value or ``None``.

    """
    value: ArgValue = opts.get(name)
    return value if isinstance(value, str) else None


def _f(*, opts: Options, name: str, default: float = 0.0) -> float:
    """Read a numeric option as ``float``.

    Args:
        opts: Parsed options.
        name: Attribute name.
        default: Fallback when unset or non-numeric.

    Returns:
        Float value.

    """
    value: ArgValue = opts.get(name)
    return float(value) if isinstance(value, (int, float)) else default


def _fo(*, opts: Options, name: str) -> float | None:
    """Read an optional numeric option.

    Args:
        opts: Parsed options.
        name: Attribute name.

    Returns:
        Float value or ``None``.

    """
    value: ArgValue = opts.get(name)
    return float(value) if isinstance(value, (int, float)) else None


def _i(*, opts: Options, name: str, default: int = 0) -> int:
    """Read a numeric option as ``int``.

    Args:
        opts: Parsed options.
        name: Attribute name.
        default: Fallback when unset or non-numeric.

    Returns:
        Integer value.

    """
    value: ArgValue = opts.get(name)
    return int(value) if isinstance(value, (int, float)) else default


def _b(*, opts: Options, name: str) -> bool:
    """Read a boolean flag option.

    Args:
        opts: Parsed options.
        name: Attribute name.

    Returns:
        Boolean value.

    """
    value: ArgValue = opts.get(name)
    return value if isinstance(value, bool) else False


def _l(*, opts: Options, name: str) -> tuple[str, ...]:
    """Read a positional-arguments list option.

    Args:
        opts: Parsed options.
        name: Attribute name.

    Returns:
        Tuple of positional words.

    """
    value: ArgValue = opts.get(name)
    return (
        tuple(item for item in value if isinstance(item, str))
        if isinstance(value, list)
        else ()
    )


def _caps(*, opts: Options, name: str) -> frozenset[str]:
    """Read a comma-separated capability option.

    Args:
        opts: Parsed options.
        name: Attribute name.

    Returns:
        Frozen set of items.

    """
    text: str | None = _o(opts=opts, name=name)
    return frozenset(text.split(sep=",")) if text else frozenset()


def _dt(*, text: str | None) -> datetime | None:
    """Parse an ISO-8601 timestamp.

    Args:
        text: Timestamp text, or ``None``.

    Returns:
        Parsed datetime, or ``None``.

    """
    return None if text is None else datetime.fromisoformat(text)


def _now() -> datetime:
    """Return the current aware UTC timestamp.

    Returns:
        Current UTC time.

    """
    return datetime.now(tz=UTC)


def _ttl(*, seconds: float | None, default: float = 3600.0) -> timedelta:
    """Return a timedelta for ``--ttl`` values.

    Args:
        seconds: Requested lifetime in seconds, or ``None``.
        default: Default lifetime in seconds.

    Returns:
        Lifetime as a timedelta.

    """
    return timedelta(seconds=default if seconds is None else seconds)


def _store_load(*, opts: Options) -> dict[str, str]:
    """Read the ``--store`` JSON file.

    Args:
        opts: Parsed options.

    Returns:
        Stored string mapping (empty when the file is absent).

    """
    path: Path = Path(
        _s(opts=opts, name="store", default=Constants.store_name),
    )
    if not path.is_file():
        return {}
    data: JSONValue = loads(s=path.read_text(encoding="utf-8"))
    return (
        {str(object=k): str(object=v) for k, v in data.items()}
        if isinstance(data, dict)
        else {}
    )


def _store_save(*, opts: Options, data: Mapping[str, str]) -> None:
    """Write the ``--store`` JSON file.

    Args:
        opts: Parsed options.
        data: Mapping to persist.

    """
    Path(_s(opts=opts, name="store", default=Constants.store_name)).write_text(
        data=dumps(obj=data, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _decode[D: _DataShape](*, cls: type[D], raw: str | None) -> D:
    """Rebuild a dataclass instance from ``--json`` text.

    Args:
        cls: Dataclass type to construct.
        raw: JSON object text.

    Returns:
        Constructed instance.

    """
    data: JSONValue = loads(s=raw or "{}")
    kwargs: dict[str, ArgValue] = {}
    for field in fields(class_or_instance=cls):
        if isinstance(data, dict) and field.name in data:
            kwargs[field.name] = _coerce(
                field_type=str(object=field.type),
                value=data[field.name],
            )
    return cls(**kwargs)


def _coerce(*, field_type: str, value: JSONValue) -> ArgValue:
    """Coerce a JSON value toward the annotated field type.

    Args:
        field_type: Annotation text of the target field.
        value: JSON value.

    Returns:
        Coerced value.

    """
    result: ArgValue = value
    if value is not None:
        if "frozenset" in field_type and isinstance(value, list):
            result = frozenset(item for item in value if isinstance(item, str))
        elif "tuple" in field_type and isinstance(value, list):
            result = tuple(item for item in value if isinstance(item, str))
        elif "datetime" in field_type and isinstance(value, str):
            parsed: datetime = datetime.fromisoformat(value)
            result = parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
        elif "Path" in field_type and isinstance(value, str):
            result = Path(value)
    return result


def _json_map(*, raw: str | None) -> dict[str, JSONValue]:
    """Parse a ``--values``/``--context`` JSON object.

    Args:
        raw: JSON object text, or ``None``.

    Returns:
        Parsed mapping.

    """
    data: JSONValue = loads(s=raw) if raw else {}
    return data if isinstance(data, dict) else {}


def _scalar_map(
    *,
    raw: str | None,
    allow_none: bool,
) -> dict[str, ScalarValue]:
    """Parse a ``--values`` JSON object restricted to scalar values.

    Args:
        raw: JSON object text, or ``None``.
        allow_none: Whether ``null`` values are permitted.

    Returns:
        Parsed scalar mapping.

    Raises:
        ValueError: When a value is not a scalar.

    """
    values: dict[str, ScalarValue] = {}
    for key, item in _json_map(raw=raw).items():
        if item is None and not allow_none:
            msg: str = f"value for {key!r} must not be null"
            raise ValueError(msg)
        if not isinstance(item, (str, int, float, bool)) and item is not None:
            msg = f"value for {key!r} must be a scalar"
            raise ValueError(msg)
        values[key] = item
    return values


def _caller() -> CallerInfo:
    """Return a synthetic CLI caller identity.

    Returns:
        Caller metadata describing this process.

    """
    return CallerInfo(
        transport="cli",
        pid=getpid(),
        parent_pid=None,
        executable=None,
        process_name="bowman-cli",
        user=None,
        session_id=None,
        source_application=None,
        metadata={},
    )


def _nonces() -> NonceStore:
    """Return a fresh in-memory nonce store.

    Returns:
        Nonce store with a five-minute retention window.

    """
    return NonceStore(retention=timedelta(minutes=5))


class _NoTransport:
    """OAuth transport placeholder for requests needing no network."""

    def post_form(self, *, url: str, form: Mapping[str, str]) -> NoReturn:
        """Reject transport use from the CLI.

        Args:
            url: Target endpoint.
            form: Form fields.

        Raises:
            RuntimeError: Always raised with the endpoint and class name.

        Returns:
            Never returns.

        """
        msg: Final[str] = (
            f"{type(self).__name__} cannot POST to {url} ({len(form)} fields)"
        )
        raise RuntimeError(msg)


def _uris(*, opts: Options) -> SignedURIManager:
    """Construct a signed-URI manager from common flags.

    Args:
        opts: Parsed options.

    Returns:
        Configured manager.

    """
    return SignedURIManager(
        scheme=_s(opts=opts, name="scheme", default="sign"),
        issuer=_s(opts=opts, name="issuer", default="bowman-cli"),
        audience=_s(opts=opts, name="audience", default="bowman-cli"),
        key=_s(opts=opts, name="key", default="bowman-cli-key").encode(),
        nonces=_nonces(),
        shortener=UriShortener(),
        default_ttl=_ttl(seconds=_fo(opts=opts, name="ttl")),
    )


# -------------------------------------------------------------------
# Domain handlers — each returns an int exit status
# -------------------------------------------------------------------
def _audit(*, args: Namespace) -> int:
    """Handle ``bowman audit`` subcommands.

    Args:
        args: Parsed arguments.

    Returns:
        Exit status.

    """
    opts: Options = _opts(args=args)
    path: Path = Path(_s(opts=opts, name="file"))
    verb: str = _s(opts=opts, name="verb")
    if verb == "append":
        log: HashChainAuditLog = HashChainAuditLog(path=path)
        record: AuditRecord = log.append(
            event=AuditEvent(
                timestamp=_now().isoformat(),
                request_id=_s(opts=opts, name="request_id"),
                trace_id=_s(opts=opts, name="trace_id"),
                principal=_o(opts=opts, name="principal"),
                action=_s(opts=opts, name="action"),
                outcome=_s(opts=opts, name="outcome"),
            ),
        )
        _emit(value=record)
        return 0
    if verb == "list":
        lines: list[JSONValue] = (
            [
                loads(s=line)
                for line in path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            if path.is_file()
            else []
        )
        _emit(value=lines)
        return 0
    return _fail(message=f"unknown audit verb: {verb}")


def _context(*, args: Namespace) -> int:
    """Handle ``bowman context`` subcommands.

    Args:
        args: Parsed arguments.

    Returns:
        Exit status.

    """
    opts: Options = _opts(args=args)
    subject: str | None = _o(opts=opts, name="subject")
    request_id: str = _s(opts=opts, name="request_id")
    ttl: float | None = _fo(opts=opts, name="ttl")
    _emit(
        value=RequestContext(
            request=RequestIdentity(
                request_id=request_id,
                operation=_s(opts=opts, name="operation"),
                uri=_s(opts=opts, name="uri"),
            ),
            caller=_caller(),
            principal=Principal(
                subject=subject,
                strength=AuthenticationStrength[
                    _s(opts=opts, name="strength", default="process")
                ],
                scopes=_caps(opts=opts, name="scopes"),
                capabilities=_caps(opts=opts, name="caps"),
                evidence=(),
                attributes={},
            ),
            security=SecurityContext(
                authenticated=bool(subject),
                principal=subject,
                authentication_method="cli",
                capabilities=_caps(opts=opts, name="caps"),
                scopes=_caps(opts=opts, name="scopes"),
                claims={},
                expires_at=None,
                elevated=False,
            ),
            validity=ValidityResult(
                valid=True,
                code=ValidityCode.valid,
                reason="cli",
            ),
            trace=Trace(trace_id=_s(opts=opts, name="trace_id"), spans=[]),
            deadline=Deadline(at=_now() + _ttl(seconds=ttl)) if ttl else None,
        ),
    )
    return 0


def _delegation(*, args: Namespace) -> int:
    """Handle ``bowman delegation`` subcommands.

    Args:
        args: Parsed arguments.

    Returns:
        Exit status.

    """
    opts: Options = _opts(args=args)
    manager: DelegationManager = DelegationManager(
        revocations=RevocationRegistry(),
    )
    verb: str = _s(opts=opts, name="verb")
    if verb == "issue":
        _emit(
            value=manager.issue(
                request=DelegationRequest(
                    issuer=_s(opts=opts, name="issuer"),
                    subject=_s(opts=opts, name="subject"),
                    issuer_capabilities=_caps(opts=opts, name="issuer_caps"),
                    capabilities=_caps(opts=opts, name="caps"),
                    ttl=_ttl(seconds=_fo(opts=opts, name="ttl")),
                    depth=_i(opts=opts, name="depth"),
                    max_depth=_i(opts=opts, name="max_depth"),
                ),
            ),
        )
        return 0
    if verb == "validate":
        delegation: Delegation = _decode(
            cls=Delegation,
            raw=_o(opts=opts, name="json"),
        )
        try:
            manager.validate(delegation=delegation)
        except (BowmanError, TypeError, ValueError, KeyError) as error:
            return _fail(message=str(object=error))
        _emit(value={"valid": True})
        return 0
    return _fail(message=f"unknown delegation verb: {verb}")


def _elevation(*, args: Namespace) -> int:
    """Handle ``bowman elevation`` subcommands.

    Args:
        args: Parsed arguments.

    Returns:
        Exit status.

    """
    opts: Options = _opts(args=args)
    broker: PrivilegeBroker = PrivilegeBroker()
    verb: str = _s(opts=opts, name="verb")
    if verb == "grant":
        _emit(
            value=broker.grant(
                capabilities=_caps(opts=opts, name="caps"),
                reason=_s(opts=opts, name="reason"),
                ttl=_ttl(seconds=_fo(opts=opts, name="ttl")),
            ),
        )
        return 0
    if verb == "valid":
        grant: ElevationGrant = _decode(
            cls=ElevationGrant,
            raw=_o(opts=opts, name="json"),
        )
        _emit(value={"valid": grant.valid})
        return 0
    if verb == "shell":
        _emit(
            value={
                "command": broker.shell_command(
                    executable=Path(_s(opts=opts, name="executable")),
                    arguments=_l(opts=opts, name="arguments"),
                ),
            },
        )
        return 0
    return _fail(message=f"unknown elevation verb: {verb}")


def _elevation_uri(*, args: Namespace) -> int:
    """Handle ``bowman elevation-uri`` subcommands.

    Args:
        args: Parsed arguments.

    Returns:
        Exit status.

    """
    opts: Options = _opts(args=args)
    operation: str = _s(opts=opts, name="operation", default="run")
    registry: PrivilegedRegistry = PrivilegedRegistry()
    registry.register(
        name=operation,
        executable_path=Path(
            _s(opts=opts, name="executable", default="/bin/true"),
        ),
        argument_names=(),
        capability=_s(opts=opts, name="capability", default=operation),
    )
    manager: ElevationURIManager = ElevationURIManager(
        key=_s(opts=opts, name="key").encode(),
        issuer=_s(opts=opts, name="issuer"),
        audience=_s(opts=opts, name="audience"),
        scheme=_s(opts=opts, name="scheme", default="elev"),
        registry=registry,
        nonces=_nonces(),
        default_ttl=_ttl(seconds=_fo(opts=opts, name="ttl")),
    )
    verb: str = _s(opts=opts, name="verb")
    if verb == "create":
        arguments: dict[str, ArgumentValue] = {
            key: value
            for key, value in _scalar_map(
                raw=_o(opts=opts, name="values"),
                allow_none=False,
            ).items()
            if isinstance(value, (str, int, float, bool))
        }
        _emit(
            value={
                "uri": manager.create(
                    operation=operation,
                    arguments=arguments,
                    subject=_s(opts=opts, name="subject"),
                    reason=_s(opts=opts, name="reason"),
                    ttl=_ttl(seconds=_fo(opts=opts, name="ttl")),
                ),
            },
        )
        return 0
    if verb == "validate":
        _emit(value=manager.validate(uri=_s(opts=opts, name="uri")))
        return 0
    if verb == "timestamp":
        _emit(
            value={
                "timestamp": manager.timestamp(
                    raw=_json_map(raw=_o(opts=opts, name="raw")),
                    name=_s(opts=opts, name="name"),
                ),
            },
        )
        return 0
    return _fail(message=f"unknown elevation-uri verb: {verb}")


def _envelope(*, args: Namespace) -> int:
    """Handle ``bowman envelope`` subcommands.

    Args:
        args: Parsed arguments.

    Returns:
        Exit status.

    """
    opts: Options = _opts(args=args)
    verb: str = _s(opts=opts, name="verb")
    if verb == "digest":
        _emit(
            value={
                "digest": EnvelopeSigner.digest(
                    values=_json_map(raw=_o(opts=opts, name="values")),
                ),
            },
        )
        return 0
    ring: KeyRing = KeyRing.load(
        path=Path(_s(opts=opts, name="path")),
        environment={},
    )
    if verb == "sign":
        _emit(
            value=EnvelopeSigner().sign(
                keys=ring,
                values=_json_map(raw=_o(opts=opts, name="values")),
                version=_i(opts=opts, name="version", default=1),
            ),
        )
        return 0
    if verb == "verify":
        envelope: SignedEnvelope = _decode(
            cls=SignedEnvelope,
            raw=_o(opts=opts, name="envelope"),
        )
        _emit(value={"valid": envelope.verify(keys=ring)})
        return 0
    return _fail(message=f"unknown envelope verb: {verb}")


def _helper(*, args: Namespace) -> int:
    """Handle ``bowman helper`` subcommands.

    Args:
        args: Parsed arguments.

    Returns:
        Exit status.

    """
    opts: Options = _opts(args=args)
    signer: HelperGrantSigner = HelperGrantSigner(
        key=_s(opts=opts, name="key").encode(),
        issuer=_s(opts=opts, name="issuer"),
        nonces=_nonces(),
        ttl=_ttl(seconds=_fo(opts=opts, name="ttl")),
    )
    verb: str = _s(opts=opts, name="verb")
    operation: str = _s(opts=opts, name="operation")
    if verb == "issue":
        _emit(
            value={
                "token": signer.issue(
                    operation=operation,
                    subject=_s(opts=opts, name="subject"),
                ),
            },
        )
        return 0
    if verb == "consume":
        try:
            grant: HelperGrant = signer.consume(
                token=_s(opts=opts, name="token"),
                operation=operation,
            )
        except (BowmanError, TypeError, ValueError, KeyError) as error:
            return _fail(message=str(object=error))
        _emit(value=grant)
        return 0
    return _fail(message=f"unknown helper verb: {verb}")


def _identity(*, args: Namespace) -> int:
    """Handle ``bowman identity`` subcommands.

    Args:
        args: Parsed arguments.

    Returns:
        Exit status.

    """
    opts: Options = _opts(args=args)
    verb: str = _s(opts=opts, name="verb")
    if verb == "digest":
        _emit(
            value={
                "sha256": ExecutablePolicy.digest(
                    path=Path(_s(opts=opts, name="path")),
                ),
            },
        )
        return 0
    if verb == "authorize":
        sha: str | None = _o(opts=opts, name="sha256")
        policy: ExecutablePolicy = ExecutablePolicy(
            allowed_paths=frozenset(
                {Path(_s(opts=opts, name="path")).resolve()},
            ),
            allowed_sha256=frozenset({sha}) if sha else frozenset(),
        )
        try:
            policy.authorize(caller=_caller())
        except (BowmanError, TypeError, ValueError, PermissionError) as error:
            return _fail(message=str(object=error))
        _emit(value={"authorized": True})
        return 0
    return _fail(message=f"unknown identity verb: {verb}")


def _keys(*, args: Namespace) -> int:
    """Handle ``bowman keys`` subcommands.

    Args:
        args: Parsed arguments.

    Returns:
        Exit status.

    """
    opts: Options = _opts(args=args)
    ring: KeyRing = KeyRing.load(
        path=Path(_s(opts=opts, name="path")),
        environment={},
    )
    verb: str = _s(opts=opts, name="verb")
    key_id: str | None = _o(opts=opts, name="key_id")
    if verb == "rotate":
        _emit(value=ring.rotate(key_id=key_id or ""))
        return 0
    if verb == "get":
        _emit(value=ring.get(key_id=key_id))
        return 0
    if verb == "revoke":
        ring.revoke(key_id=key_id or "")
        _emit(value={"revoked": key_id})
        return 0
    if verb == "sign":
        signed: tuple[str, str] = ring.sign(
            payload=_s(opts=opts, name="payload").encode(),
        )
        _emit(value={"key_id": signed[0], "signature": signed[1]})
        return 0
    if verb == "verify":
        _emit(
            value={
                "valid": ring.verify(
                    key_id=key_id or "",
                    payload=_s(opts=opts, name="payload").encode(),
                    signature=_s(opts=opts, name="signature"),
                ),
            },
        )
        return 0
    return _fail(message=f"unknown keys verb: {verb}")


def _link(*, args: Namespace) -> int:
    """Handle ``bowman link`` subcommands.

    Args:
        args: Parsed arguments.

    Returns:
        Exit status.

    """
    opts: Options = _opts(args=args)
    verb: str = _s(opts=opts, name="verb")
    if verb == "endpoint":
        _emit(
            value=LinkEndpoint(
                name=_s(opts=opts, name="name"),
                origin=_s(opts=opts, name="origin"),
                kind=LinkKind(_s(opts=opts, name="kind", default="local")),
            ),
        )
        return 0
    manager: SignedLinkManager = SignedLinkManager(
        uris=_uris(opts=opts),
        endpoints=(),
    )
    if verb == "create":
        values: dict[str, URIValue] = dict(
            _scalar_map(raw=_o(opts=opts, name="values"), allow_none=True),
        )
        _emit(
            value=manager.create(
                operation=_s(opts=opts, name="operation", default="open"),
                values=values,
                subject=_s(opts=opts, name="subject"),
                ttl=_ttl(seconds=_fo(opts=opts, name="ttl")),
                short=_b(opts=opts, name="short"),
            ),
        )
        return 0
    if verb == "validate":
        try:
            _emit(
                value=manager.validate(
                    value=_s(opts=opts, name="uri"),
                    consume=False,
                ),
            )
        except (BowmanError, TypeError, ValueError, KeyError) as error:
            return _fail(message=str(object=error))
        return 0
    return _fail(message=f"unknown link verb: {verb}")


def _models(*, args: Namespace) -> int:
    """Handle ``bowman models`` subcommands.

    Args:
        args: Parsed arguments.

    Returns:
        Exit status.

    """
    opts: Options = _opts(args=args)
    raw_data: str | None = _o(opts=opts, name="data")
    _emit(
        value=URIResponse(
            status=URIStatus(_s(opts=opts, name="status", default="ok")),
            data=loads(s=raw_data) if raw_data else None,
            error=_o(opts=opts, name="error"),
            request_id=_o(opts=opts, name="request_id"),
            trace_id=_o(opts=opts, name="trace_id"),
        ),
    )
    return 0


def _oauth(*, args: Namespace) -> int:
    """Handle ``bowman oauth`` subcommands.

    Args:
        args: Parsed arguments.

    Returns:
        Exit status.

    """
    opts: Options = _opts(args=args)
    verb: str = _s(opts=opts, name="verb")
    if verb == "pkce":
        _emit(value=PKCEPair.create())
        return 0
    if verb == "request":
        client_id: str = _s(opts=opts, name="client_id", default="bowman-cli")
        client: OAuthClient = OAuthClient(
            client_id=client_id,
            token_endpoint=_s(opts=opts, name="token_endpoint"),
            transport=_NoTransport(),
        )
        scopes: str | None = _o(opts=opts, name="scopes")
        _emit(
            value={
                "url": client.authorization_request(
                    authorization_endpoint=_s(opts=opts, name="endpoint"),
                    client_id=client_id,
                    redirect_uri=_s(opts=opts, name="redirect_uri"),
                    scopes=frozenset(scopes.split(sep=","))
                    if scopes
                    else frozenset(),
                    audience=_o(opts=opts, name="audience"),
                ).url(),
            },
        )
        return 0
    return _fail(message=f"unknown oauth verb: {verb}")


def _protection(*, args: Namespace) -> int:
    """Handle ``bowman protection`` subcommands.

    Args:
        args: Parsed arguments.

    Returns:
        Exit status.

    """
    opts: Options = _opts(args=args)
    verb: str = _s(opts=opts, name="verb")
    key: str = _s(opts=opts, name="key")
    if verb == "allow":
        limiter: RateLimiter = RateLimiter(
            limit=_i(opts=opts, name="limit", default=5),
            window=timedelta(
                seconds=_f(opts=opts, name="window", default=60.0),
            ),
        )
        allowed: list[JSONValue] = [
            limiter.allow(key=key)
            for _ in range(_i(opts=opts, name="times", default=1))
        ]
        _emit(value={"allowed": allowed})
        return 0
    if verb == "idempotency":
        data: dict[str, str] = _store_load(opts=opts)
        store: IdempotencyStore = IdempotencyStore()
        for stored_key, stored_value in data.items():
            store.put(key=stored_key, value=stored_value)
        if _s(opts=opts, name="action", default="put") == "get":
            _emit(value={"value": store.get(key=key)})
        else:
            value: str = _s(opts=opts, name="value")
            store.put(key=key, value=value)
            data[key] = value
            _store_save(opts=opts, data=data)
            _emit(value={"stored": key})
        return 0
    if verb == "redact":
        values: dict[str, str] = {
            key: value
            for key, value in _json_map(
                raw=_o(opts=opts, name="values"),
            ).items()
            if isinstance(value, str)
        }
        _emit(
            value=Redactor(
                sensitive_names=_caps(opts=opts, name="names"),
            ).mapping(
                values=values,
            ),
        )
        return 0
    return _fail(message=f"unknown protection verb: {verb}")


def _revocation(*, args: Namespace) -> int:
    """Handle ``bowman revocation`` subcommands.

    Args:
        args: Parsed arguments.

    Returns:
        Exit status.

    """
    opts: Options = _opts(args=args)
    data: dict[str, str] = _store_load(opts=opts)
    registry: RevocationRegistry = RevocationRegistry()
    for identifier, reason in data.items():
        registry.revoke(identifier=identifier, reason=reason)
    verb: str = _s(opts=opts, name="verb")
    identifier: str = _s(opts=opts, name="identifier")
    if verb == "revoke":
        reason: str = _s(opts=opts, name="reason")
        registry.revoke(identifier=identifier, reason=reason)
        data[identifier] = reason
        _store_save(opts=opts, data=data)
        _emit(value={"revoked": identifier})
        return 0
    if verb == "check":
        _emit(value={"revoked": registry.is_revoked(identifier=identifier)})
        return 0
    if verb == "reason":
        _emit(value={"reason": registry.reason(identifier=identifier)})
        return 0
    return _fail(message=f"unknown revocation verb: {verb}")


def _secrets(*, args: Namespace) -> int:
    """Handle ``bowman secrets`` subcommands.

    Args:
        args: Parsed arguments.

    Returns:
        Exit status.

    """
    opts: Options = _opts(args=args)
    data: dict[str, str] = _store_load(opts=opts)
    store: MemorySecretStore = MemorySecretStore()
    for subject, token in data.items():
        store.store(subject=subject, token=token)
    verb: str = _s(opts=opts, name="verb")
    subject: str = _s(opts=opts, name="subject")
    if verb == "set":
        token: str = _s(opts=opts, name="token")
        store.store(subject=subject, token=token)
        data[subject] = token
        _store_save(opts=opts, data=data)
        _emit(value={"stored": subject})
        return 0
    if verb == "get":
        _emit(value={"token": store.get(subject=subject)})
        return 0
    if verb == "delete":
        store.delete(subject=subject)
        data.pop(subject, None)
        _store_save(opts=opts, data=data)
        _emit(value={"deleted": subject})
        return 0
    return _fail(message=f"unknown secrets verb: {verb}")


def _security_validate(*, opts: Options) -> int:
    """Run ``bowman security validate``.

    Args:
        opts: Parsed options.

    Returns:
        Exit status.

    """
    raw: JSONValue = loads(
        s=Path(_s(opts=opts, name="tokens")).read_text(encoding="utf-8"),
    )
    entries: dict[str, JSONValue] = raw if isinstance(raw, dict) else {}
    tokens: dict[str, OAuthToken] = {
        key: _decode(cls=OAuthToken, raw=dumps(obj=item))
        for key, item in entries.items()
    }
    try:
        _emit(
            value=StaticOAuthValidator(tokens=tokens).validate(
                token=_s(opts=opts, name="token"),
                required_scopes=_caps(opts=opts, name="scopes"),
            ),
        )
    except (BowmanError, TypeError, ValueError, KeyError) as error:
        return _fail(message=str(object=error))
    return 0


def _security_policy(*, opts: Options) -> int:
    """Run ``bowman security policy``.

    Args:
        opts: Parsed options.

    Returns:
        Exit status.

    """
    policy: AuthorizationPolicy = AuthorizationPolicy(
        capabilities=_caps(opts=opts, name="caps"),
        scopes=_caps(opts=opts, name="scopes"),
        require_authentication=_b(opts=opts, name="require_auth"),
        require_elevation=_b(opts=opts, name="require_elevation"),
    )
    context: SecurityContext = _decode(
        cls=SecurityContext,
        raw=_o(opts=opts, name="context"),
    )
    try:
        policy.authorize(security=context)
    except (BowmanError, TypeError, ValueError, PermissionError) as error:
        return _fail(message=str(object=error))
    _emit(value={"authorized": True})
    return 0


def _security_session(*, opts: Options) -> int:
    """Run ``bowman security session``.

    Args:
        opts: Parsed options.

    Returns:
        Exit status.

    """
    manager: SignedSessionManager = SignedSessionManager(
        key=_s(opts=opts, name="key").encode(),
        issuer=_s(opts=opts, name="issuer"),
        default_ttl=_ttl(seconds=_fo(opts=opts, name="ttl")),
        nonces=_nonces(),
    )
    if _s(opts=opts, name="action", default="issue") == "issue":
        _emit(
            value={
                "token": manager.issue(
                    subject=_s(opts=opts, name="subject"),
                    scopes=_caps(opts=opts, name="scopes"),
                    capabilities=_caps(opts=opts, name="caps"),
                    ttl=_ttl(seconds=_fo(opts=opts, name="ttl")),
                ),
            },
        )
        return 0
    try:
        _emit(
            value=manager.validate(
                token=_s(opts=opts, name="token"),
                consume_once=False,
            ),
        )
    except (BowmanError, TypeError, ValueError, KeyError) as error:
        return _fail(message=str(object=error))
    return 0


def _security(*, args: Namespace) -> int:
    """Handle ``bowman security`` subcommands.

    Args:
        args: Parsed arguments.

    Returns:
        Exit status.

    """
    opts: Options = _opts(args=args)
    verb: str = _s(opts=opts, name="verb")
    if verb == "validate":
        return _security_validate(opts=opts)
    if verb == "policy":
        return _security_policy(opts=opts)
    if verb == "session":
        return _security_session(opts=opts)
    return _fail(message=f"unknown security verb: {verb}")


def _shortener(*, args: Namespace) -> int:
    """Handle ``bowman shortener`` subcommands.

    Args:
        args: Parsed arguments.

    Returns:
        Exit status.

    """
    opts: Options = _opts(args=args)
    data: dict[str, str] = _store_load(opts=opts)
    shortener: UriShortener = UriShortener()
    for code, uri in data.items():
        _ = shortener.create(uri=uri, alias=code)
    verb: str = _s(opts=opts, name="verb")
    if verb == "create":
        uri: str = _s(opts=opts, name="uri")
        code: str = shortener.create(
            uri=uri,
            alias=_o(opts=opts, name="alias"),
        )
        data[code] = uri
        _store_save(opts=opts, data=data)
        _emit(value={"code": code})
        return 0
    if verb == "resolve":
        _emit(
            value={
                "uri": shortener.unshorten(code=_s(opts=opts, name="code")),
            },
        )
        return 0
    if verb == "delete":
        code = _s(opts=opts, name="code")
        shortener.delete(code=code)
        data.pop(code, None)
        _store_save(opts=opts, data=data)
        _emit(value={"deleted": code})
        return 0
    if verb == "list":
        _emit(value=dict(shortener.items()))
        return 0
    return _fail(message=f"unknown shortener verb: {verb}")


def _tmux(*, args: Namespace) -> int:
    """Handle ``bowman tmux`` subcommands.

    Args:
        args: Parsed arguments.

    Returns:
        Exit status.

    """
    opts: Options = _opts(args=args)
    verb: str = _s(opts=opts, name="verb")
    if verb == "format-literal":
        _emit(
            value={
                "format": TmuxFormat.literal(
                    value=_s(opts=opts, name="value"),
                ).text,
            },
        )
        return 0
    if verb == "format-variable":
        _emit(
            value={
                "format": TmuxFormat.variable(
                    name=_s(opts=opts, name="name"),
                ).text,
            },
        )
        return 0
    if verb == "commands":
        config: TmuxStatusConfig = _decode(
            cls=TmuxStatusConfig,
            raw=Path(_s(opts=opts, name="config")).read_text(encoding="utf-8"),
        )
        _emit(
            value=TmuxStatusManager(executable="tmux").config_commands(
                config=config,
            ),
        )
        return 0
    return _fail(message=f"unknown tmux verb: {verb}")


def _trace(*, args: Namespace) -> int:
    """Handle ``bowman trace`` subcommands.

    Args:
        args: Parsed arguments.

    Returns:
        Exit status.

    """
    opts: Options = _opts(args=args)
    verb: str = _s(opts=opts, name="verb")
    if verb == "finish":
        started: datetime = _dt(text=_o(opts=opts, name="started")) or _now()
        _emit(
            value=Trace(
                trace_id=_s(opts=opts, name="trace_id"),
                spans=[],
            ).finish(
                name=_s(opts=opts, name="name"),
                started_at=started,
                parent_span_id=_o(opts=opts, name="parent"),
                status=SpanStatus(_s(opts=opts, name="status", default="ok")),
                attributes={
                    key: str(object=value)
                    for key, value in _json_map(
                        raw=_o(opts=opts, name="values"),
                    ).items()
                },
            ),
        )
        return 0
    return _fail(message=f"unknown trace verb: {verb}")


def _trust(*, args: Namespace) -> int:
    """Handle ``bowman trust`` subcommands.

    Args:
        args: Parsed arguments.

    Returns:
        Exit status.

    """
    opts: Options = _opts(args=args)
    verb: str = _s(opts=opts, name="verb")
    if verb != "check":
        return _fail(message=f"unknown trust verb: {verb}")
    evidence_kind: str | None = _o(opts=opts, name="evidence_kind")
    evidence: tuple[Evidence, ...] = (
        (
            Evidence(
                kind=EvidenceKind(evidence_kind),
                name=_s(opts=opts, name="evidence_name", default="cli"),
                value=_s(opts=opts, name="evidence_value"),
                trust=TrustLevel[
                    _s(opts=opts, name="evidence_trust", default="asserted")
                ],
                issuer=_o(opts=opts, name="issuer"),
            ),
        )
        if evidence_kind
        else ()
    )
    principal: Principal = Principal(
        subject=_o(opts=opts, name="subject"),
        strength=AuthenticationStrength[
            _s(opts=opts, name="strength", default="process")
        ],
        scopes=_caps(opts=opts, name="scopes"),
        capabilities=_caps(opts=opts, name="caps"),
        evidence=evidence,
        attributes={},
    )
    try:
        principal.require_strength(
            minimum=AuthenticationStrength[
                _s(opts=opts, name="minimum", default="anonymous")
            ],
        )
    except (BowmanError, TypeError, ValueError) as error:
        return _fail(message=str(object=error))
    _emit(value={"satisfied": True})
    return 0


def _uri(*, args: Namespace) -> int:
    """Handle ``bowman uri`` subcommands.

    Args:
        args: Parsed arguments.

    Returns:
        Exit status.

    """
    opts: Options = _opts(args=args)
    manager: SignedURIManager = _uris(opts=opts)
    verb: str = _s(opts=opts, name="verb")
    if verb == "create":
        values: dict[str, URIValue] = dict(
            _scalar_map(raw=_o(opts=opts, name="values"), allow_none=True),
        )
        _emit(
            value=manager.create(
                operation=_s(opts=opts, name="operation"),
                values=values,
                subject=_s(opts=opts, name="subject"),
                trace_id=_o(opts=opts, name="trace_id"),
                ttl=_ttl(seconds=_fo(opts=opts, name="ttl")),
            ),
        )
        return 0
    if verb == "validate":
        try:
            _emit(
                value=manager.validate(
                    uri=_s(opts=opts, name="uri"),
                    consume=False,
                ),
            )
        except (BowmanError, TypeError, ValueError, KeyError) as error:
            return _fail(message=str(object=error))
        return 0
    return _fail(message=f"unknown uri verb: {verb}")


def _validity(*, args: Namespace) -> int:
    """Handle ``bowman validity`` subcommands.

    Args:
        args: Parsed arguments.

    Returns:
        Exit status.

    """
    opts: Options = _opts(args=args)
    verb: str = _s(opts=opts, name="verb")
    if verb != "evaluate":
        return _fail(message=f"unknown validity verb: {verb}")
    window: ValidityWindow = _decode(
        cls=ValidityWindow,
        raw=_o(opts=opts, name="window"),
    )
    _emit(
        value=ValidityPolicy(
            issuer=_s(opts=opts, name="issuer"),
            audience=_s(opts=opts, name="audience"),
            clock_skew=_ttl(seconds=_fo(opts=opts, name="skew"), default=30.0),
        ).evaluate(
            window=window,
            machine_id=_o(opts=opts, name="machine_id"),
            session_id=_o(opts=opts, name="session_id"),
            now=_dt(text=_o(opts=opts, name="now")),
        ),
    )
    return 0


# -------------------------------------------------------------------
# Parser construction — one builder per domain keeps each under 50 stmts
# -------------------------------------------------------------------
def _verbs(
    *,
    sub: Callable[..., ArgumentParser],
    name: str,
    choices: tuple[str, ...],
) -> ArgumentParser:
    """Register a domain subparser with common flags.

    Args:
        sub: Subparser factory from ``add_subparsers``.
        name: Domain name.
        choices: Allowed verbs.

    Returns:
        The domain's parser.

    """
    domain: ArgumentParser = sub(name)
    domain.add_argument("verb", choices=choices)
    domain.add_argument("--key", default="bowman-cli-key")
    domain.add_argument("--issuer", default="bowman-cli")
    domain.add_argument("--audience", default="bowman-cli")
    domain.add_argument("--subject", default=None)
    domain.add_argument("--ttl", type=float, default=None)
    domain.add_argument("--values", default=None)
    domain.add_argument("--caps", default=None)
    domain.add_argument("--scopes", default=None)
    domain.add_argument("--store", default=None)
    return domain


def _parser_audit(*, sub: Callable[..., ArgumentParser]) -> None:
    """Register the ``audit`` subparser.

    Args:
        sub: Subparser factory.

    """
    p: ArgumentParser = _verbs(
        sub=sub,
        name="audit",
        choices=("append", "list"),
    )
    p.add_argument("--file", required=True)
    p.add_argument("--action", default="operation")
    p.add_argument("--outcome", default="ok")
    p.add_argument("--request-id", default="cli-request")
    p.add_argument("--trace-id", default="cli-trace")
    p.add_argument("--principal", default=None)


def _parser_context(*, sub: Callable[..., ArgumentParser]) -> None:
    """Register the ``context`` subparser.

    Args:
        sub: Subparser factory.

    """
    p: ArgumentParser = _verbs(sub=sub, name="context", choices=("create",))
    p.add_argument("--operation", required=True)
    p.add_argument("--uri", required=True)
    p.add_argument("--request-id", default="cli-request")
    p.add_argument("--trace-id", default="cli-trace")
    p.add_argument("--span-id", default="cli-span")
    p.add_argument("--strength", default="process")


def _parser_delegation(*, sub: Callable[..., ArgumentParser]) -> None:
    """Register the ``delegation`` subparser.

    Args:
        sub: Subparser factory.

    """
    p: ArgumentParser = _verbs(
        sub=sub,
        name="delegation",
        choices=("issue", "validate"),
    )
    p.add_argument("--issuer-caps", default=None)
    p.add_argument("--depth", type=int, default=0)
    p.add_argument("--max-depth", type=int, default=3)
    p.add_argument("--json", default=None)


def _parser_elevation(*, sub: Callable[..., ArgumentParser]) -> None:
    """Register the ``elevation`` subparser.

    Args:
        sub: Subparser factory.

    """
    p: ArgumentParser = _verbs(
        sub=sub,
        name="elevation",
        choices=("grant", "valid", "shell"),
    )
    p.add_argument("--reason", default="cli")
    p.add_argument("--executable", default=None)
    p.add_argument("--json", default=None)
    p.add_argument("arguments", nargs="*", default=[])


def _parser_elevation_uri(*, sub: Callable[..., ArgumentParser]) -> None:
    """Register the ``elevation-uri`` subparser.

    Args:
        sub: Subparser factory.

    """
    p: ArgumentParser = _verbs(
        sub=sub,
        name="elevation-uri",
        choices=("create", "validate", "timestamp"),
    )
    p.add_argument("--scheme", default="elev")
    p.add_argument("--operation", default="run")
    p.add_argument("--executable", default=None)
    p.add_argument("--capability", default=None)
    p.add_argument("--reason", default="cli")
    p.add_argument("--uri", default=None)
    p.add_argument("--raw", default=None)
    p.add_argument("--name", default=None)


def _parser_envelope(*, sub: Callable[..., ArgumentParser]) -> None:
    """Register the ``envelope`` subparser.

    Args:
        sub: Subparser factory.

    """
    p: ArgumentParser = _verbs(
        sub=sub,
        name="envelope",
        choices=("sign", "verify", "digest"),
    )
    p.add_argument("--path", default=None)
    p.add_argument("--version", type=int, default=1)
    p.add_argument("--envelope", default=None)


def _parser_helper(*, sub: Callable[..., ArgumentParser]) -> None:
    """Register the ``helper`` subparser.

    Args:
        sub: Subparser factory.

    """
    p: ArgumentParser = _verbs(
        sub=sub,
        name="helper",
        choices=("issue", "consume"),
    )
    p.add_argument("--operation", required=True)
    p.add_argument("--token", default=None)


def _parser_identity(*, sub: Callable[..., ArgumentParser]) -> None:
    """Register the ``identity`` subparser.

    Args:
        sub: Subparser factory.

    """
    p: ArgumentParser = _verbs(
        sub=sub,
        name="identity",
        choices=("digest", "authorize"),
    )
    p.add_argument("--path", required=True)
    p.add_argument("--sha256", default=None)


def _parser_keys(*, sub: Callable[..., ArgumentParser]) -> None:
    """Register the ``keys`` subparser.

    Args:
        sub: Subparser factory.

    """
    p: ArgumentParser = _verbs(
        sub=sub,
        name="keys",
        choices=("rotate", "get", "revoke", "sign", "verify"),
    )
    p.add_argument("--path", required=True)
    p.add_argument("--key-id", default=None)
    p.add_argument("--payload", default="")
    p.add_argument("--signature", default="")


def _parser_link(*, sub: Callable[..., ArgumentParser]) -> None:
    """Register the ``link`` subparser.

    Args:
        sub: Subparser factory.

    """
    p: ArgumentParser = _verbs(
        sub=sub,
        name="link",
        choices=("create", "validate", "endpoint"),
    )
    p.add_argument("--scheme", default="link")
    p.add_argument("--operation", default="open")
    p.add_argument("--uri", default=None)
    p.add_argument("--name", default=None)
    p.add_argument("--origin", default=None)
    p.add_argument("--kind", default="local")
    p.add_argument("--short", action="store_true")


def _parser_models(*, sub: Callable[..., ArgumentParser]) -> None:
    """Register the ``models`` subparser.

    Args:
        sub: Subparser factory.

    """
    p: ArgumentParser = _verbs(sub=sub, name="models", choices=("response",))
    p.add_argument("--status", default="ok")
    p.add_argument("--data", default=None)
    p.add_argument("--error", default=None)
    p.add_argument("--request-id", default=None)
    p.add_argument("--trace-id", default=None)


def _parser_oauth(*, sub: Callable[..., ArgumentParser]) -> None:
    """Register the ``oauth`` subparser.

    Args:
        sub: Subparser factory.

    """
    p: ArgumentParser = _verbs(
        sub=sub,
        name="oauth",
        choices=("pkce", "request"),
    )
    p.add_argument("--endpoint", default=None)
    p.add_argument("--client-id", default="bowman-cli")
    p.add_argument("--redirect-uri", default="http://localhost/callback")
    p.add_argument("--token-endpoint", default=None)


def _parser_protection(*, sub: Callable[..., ArgumentParser]) -> None:
    """Register the ``protection`` subparser.

    Args:
        sub: Subparser factory.

    """
    p: ArgumentParser = _verbs(
        sub=sub,
        name="protection",
        choices=("allow", "idempotency", "redact"),
    )
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("--window", type=float, default=60.0)
    p.add_argument("--times", type=int, default=1)
    p.add_argument("--action", choices=("get", "put"), default="put")
    p.add_argument("--value", default=None)
    p.add_argument("--names", default=None)


def _parser_revocation(*, sub: Callable[..., ArgumentParser]) -> None:
    """Register the ``revocation`` subparser.

    Args:
        sub: Subparser factory.

    """
    p: ArgumentParser = _verbs(
        sub=sub,
        name="revocation",
        choices=("revoke", "check", "reason"),
    )
    p.add_argument("--identifier", required=True)
    p.add_argument("--reason", default="cli")


def _parser_secrets(*, sub: Callable[..., ArgumentParser]) -> None:
    """Register the ``secrets`` subparser.

    Args:
        sub: Subparser factory.

    """
    p: ArgumentParser = _verbs(
        sub=sub,
        name="secrets",
        choices=("set", "get", "delete"),
    )
    p.add_argument("--token", default=None)


def _parser_security(*, sub: Callable[..., ArgumentParser]) -> None:
    """Register the ``security`` subparser.

    Args:
        sub: Subparser factory.

    """
    p: ArgumentParser = _verbs(
        sub=sub,
        name="security",
        choices=("validate", "policy", "session"),
    )
    p.add_argument("--tokens", default=None)
    p.add_argument("--token", default=None)
    p.add_argument("--context", default=None)
    p.add_argument("--require-auth", action="store_true")
    p.add_argument("--require-elevation", action="store_true")
    p.add_argument("--action", choices=("issue", "validate"), default="issue")


def _parser_shortener(*, sub: Callable[..., ArgumentParser]) -> None:
    """Register the ``shortener`` subparser.

    Args:
        sub: Subparser factory.

    """
    p: ArgumentParser = _verbs(
        sub=sub,
        name="shortener",
        choices=("create", "resolve", "delete", "list"),
    )
    p.add_argument("--uri", default=None)
    p.add_argument("--code", default=None)
    p.add_argument("--alias", default=None)


def _parser_tmux(*, sub: Callable[..., ArgumentParser]) -> None:
    """Register the ``tmux`` subparser.

    Args:
        sub: Subparser factory.

    """
    p: ArgumentParser = _verbs(
        sub=sub,
        name="tmux",
        choices=("format-literal", "format-variable", "commands"),
    )
    p.add_argument("--value", default="")
    p.add_argument("--name", default="")
    p.add_argument("--config", default=None)


def _parser_trace(*, sub: Callable[..., ArgumentParser]) -> None:
    """Register the ``trace`` subparser.

    Args:
        sub: Subparser factory.

    """
    p: ArgumentParser = _verbs(sub=sub, name="trace", choices=("finish",))
    p.add_argument("--name", required=True)
    p.add_argument("--trace-id", default="cli-trace")
    p.add_argument("--started", default=None)
    p.add_argument("--parent", default=None)
    p.add_argument("--status", default="ok")


def _parser_trust(*, sub: Callable[..., ArgumentParser]) -> None:
    """Register the ``trust`` subparser.

    Args:
        sub: Subparser factory.

    """
    p: ArgumentParser = _verbs(sub=sub, name="trust", choices=("check",))
    p.add_argument("--strength", default="process")
    p.add_argument("--minimum", default="anonymous")
    p.add_argument("--evidence-kind", default=None)
    p.add_argument("--evidence-name", default=None)
    p.add_argument("--evidence-value", default=None)
    p.add_argument("--evidence-trust", default=None)


def _parser_uri(*, sub: Callable[..., ArgumentParser]) -> None:
    """Register the ``uri`` subparser.

    Args:
        sub: Subparser factory.

    """
    p: ArgumentParser = _verbs(
        sub=sub,
        name="uri",
        choices=("create", "validate"),
    )
    p.add_argument("--scheme", default="sign")
    p.add_argument("--operation", default="open")
    p.add_argument("--uri", default=None)
    p.add_argument("--trace-id", default=None)


def _parser_validity(*, sub: Callable[..., ArgumentParser]) -> None:
    """Register the ``validity`` subparser.

    Args:
        sub: Subparser factory.

    """
    p: ArgumentParser = _verbs(sub=sub, name="validity", choices=("evaluate",))
    p.add_argument("--window", required=True)
    p.add_argument("--machine-id", default=None)
    p.add_argument("--session-id", default=None)
    p.add_argument("--now", default=None)
    p.add_argument("--skew", type=float, default=None)


def _build_parser() -> ArgumentParser:
    """Construct the full ``bowman`` argument parser.

    Returns:
        Configured top-level parser.

    """
    parser: ArgumentParser = ArgumentParser(
        prog="bowman",
        description="CLI over the Bowman security API.",
    )
    sub: Callable[..., ArgumentParser] = parser.add_subparsers(
        dest="domain",
        required=True,
    ).add_parser
    _parser_audit(sub=sub)
    _parser_context(sub=sub)
    _parser_delegation(sub=sub)
    _parser_elevation(sub=sub)
    _parser_elevation_uri(sub=sub)
    _parser_envelope(sub=sub)
    _parser_helper(sub=sub)
    _parser_identity(sub=sub)
    _parser_keys(sub=sub)
    _parser_link(sub=sub)
    _parser_models(sub=sub)
    _parser_oauth(sub=sub)
    _parser_protection(sub=sub)
    _parser_revocation(sub=sub)
    _parser_secrets(sub=sub)
    _parser_security(sub=sub)
    _parser_shortener(sub=sub)
    _parser_tmux(sub=sub)
    _parser_trace(sub=sub)
    _parser_trust(sub=sub)
    _parser_uri(sub=sub)
    _parser_validity(sub=sub)
    return parser


def _handlers() -> dict[str, Callable[..., int]]:
    """Return the domain→handler mapping.

    Returns:
        Mapping of domain name to handler function.

    """
    return {
        "audit": _audit,
        "context": _context,
        "delegation": _delegation,
        "elevation": _elevation,
        "elevation-uri": _elevation_uri,
        "envelope": _envelope,
        "helper": _helper,
        "identity": _identity,
        "keys": _keys,
        "link": _link,
        "models": _models,
        "oauth": _oauth,
        "protection": _protection,
        "revocation": _revocation,
        "secrets": _secrets,
        "security": _security,
        "shortener": _shortener,
        "tmux": _tmux,
        "trace": _trace,
        "trust": _trust,
        "uri": _uri,
        "validity": _validity,
    }


def main(*, arguments: Sequence[str] | None = None) -> int:
    """Run the Bowman CLI.

    Args:
        arguments: Command-line words; defaults to ``sys.argv[1:]``.

    Returns:
        Process exit status.

    """
    parser: ArgumentParser = _build_parser()
    words: Sequence[str] = arguments if arguments is not None else argv[1:]
    args: Namespace = parser.parse_args(args=list(words))
    handler: Callable[..., int] | None = _handlers().get(
        str(object=args.domain),
    )
    if handler is None:
        return _fail(message=f"unknown domain: {args.domain}")
    try:
        return handler(args=args)
    except (
        AttributeError,
        BowmanError,
        TypeError,
        ValueError,
        KeyError,
        OSError,
    ) as error:
        return _fail(message=str(object=error))
