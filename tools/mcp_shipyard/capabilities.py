"""Issue bounded, revocable worker capabilities without retaining secrets."""

from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
from json import JSONDecodeError, dumps, loads
from math import isfinite
from re import Pattern, fullmatch
from re import compile as compile_pattern
from secrets import token_urlsafe
from sqlite3 import Connection, Row, connect
from threading import RLock
from time import time
from typing import TYPE_CHECKING, Final, cast, final

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path
    from sqlite3 import Cursor

    from .models import JsonValue


class CapabilityError(PermissionError):
    """Reject access without revealing whether a capability exists."""


@final
class Constants:
    """Bound issued bearer credentials and their persistent registry.

    Attributes:
        lifetime: Longest independently permitted credential lifetime.
        capacity: Maximum retained live capability rows.
        per_owner: Maximum live capabilities per authenticated tenant.
        token_bytes: Entropy used for a new bearer credential.
        encoding: Accepted fixed-version credential encoding.
        owner_length: Longest accepted authenticated tenant identifier.
        scope_count: Maximum distinct operation scopes in one credential.
        maximum_port: Largest accepted TCP resource port.

    """

    lifetime: Final[int] = 3600
    capacity: Final[int] = 1024
    per_owner: Final[int] = 16
    token_bytes: Final[int] = 32
    encoding: Final[Pattern[str]] = compile_pattern(
        pattern=r"shc1_[A-Za-z0-9_-]{43}",
    )
    owner_length: Final[int] = 256
    scope_count: Final[int] = 16
    maximum_port: Final[int] = 65535


@dataclass(frozen=True, slots=True, kw_only=True)
class Capability:
    """Describe exact authorization without holding its bearer secret.

    Attributes:
        owner: Transport-authenticated issuing subject.
        worker: Single disposable worker identifier.
        scopes: Explicit permitted worker operations.
        expires: Absolute host-clock deadline.

    """

    owner: str
    worker: str
    scopes: frozenset[str]
    expires: float


@dataclass(frozen=True, slots=True, kw_only=True)
class IssuedCapability:
    """Return a bearer secret once, excluding it from diagnostic repr.

    Attributes:
        grant: Public worker authorization metadata.
        token: Sensitive random bearer credential, never persisted as text.

    """

    grant: Capability
    token: str = field(repr=False)


class CapabilityStore:
    """Own a private digest-only capability ledger and its connection."""

    def __init__(
        self,
        *,
        path: Path,
        clock: Callable[[], float] = time,
    ) -> None:
        """Open a supported private ledger without following a symlink.

        Args:
            path: Operator-selected persistent ledger path.
            clock: Injected host clock for deterministic expiry validation.

        Raises:
            ValueError: When a path or schema is unsupported.

        """
        if path.is_symlink():
            msg: str = "Capability ledger must not be a symlink"
            raise ValueError(msg)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.touch(mode=0o600, exist_ok=True)
        path.chmod(mode=0o600)
        self._lock: RLock = RLock()
        self._clock: Callable[[], float] = clock
        self._connection: Connection = connect(
            database=path,
            check_same_thread=False,
        )
        self._connection.row_factory = Row
        self._closed: bool = False
        try:
            with self._connection:
                version: int = self._connection.execute(
                    "PRAGMA user_version",
                ).fetchone()[0]
                _schema(version=version)
                self._connection.execute(
                    "CREATE TABLE IF NOT EXISTS capabilities "
                    "(digest TEXT PRIMARY KEY, "
                    "owner TEXT NOT NULL, worker TEXT NOT NULL, "
                    "scopes TEXT NOT NULL, "
                    "expires REAL NOT NULL, "
                    "revoked INTEGER NOT NULL DEFAULT 0)",
                )
                self._connection.execute("PRAGMA user_version=1")
        except BaseException:
            self._connection.close()
            raise

    def issue(
        self,
        *,
        owner: str,
        worker: str,
        scopes: frozenset[str],
        expires: float,
    ) -> IssuedCapability:
        """Mint a bounded worker capability after external policy checks.

        Args:
            owner: Authenticated issuing tenant.
            worker: Authorized disposable worker identifier.
            scopes: Exact approved operation scopes, never a wildcard.
            expires: Deadline already clamped to the owning worker lease.

        Returns:
            New bearer secret and nonsecret authorization metadata.

        Raises:
            CapabilityError: When bounds, scopes or issuance quota are invalid.

        """
        now: float = self._clock()
        _validate(owner=owner, worker=worker, scopes=scopes)
        if (
            not isfinite(expires)
            or not now < expires <= now + Constants.lifetime
        ):
            msg: str = "Worker capability expiry must be finite and bounded"
            raise CapabilityError(msg)
        grant: Capability = Capability(
            owner=owner,
            worker=worker,
            scopes=scopes,
            expires=expires,
        )
        token: str = "shc1_" + token_urlsafe(nbytes=Constants.token_bytes)
        with self._lock, self._connection:
            self._connection.execute(
                "DELETE FROM capabilities WHERE expires<=?",
                (now,),
            )
            total: int = self._connection.execute(
                "SELECT count(*) FROM capabilities",
            ).fetchone()[0]
            owned: int = self._connection.execute(
                "SELECT count(*) FROM capabilities WHERE owner=?",
                (owner,),
            ).fetchone()[0]
            if total >= Constants.capacity or owned >= Constants.per_owner:
                msg = "Worker capability issuance quota is exhausted"
                raise CapabilityError(msg)
            self._connection.execute(
                "INSERT INTO capabilities "
                "(digest, owner, worker, scopes, expires) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    _digest(token=token),
                    owner,
                    worker,
                    dumps(obj=sorted(scopes)),
                    expires,
                ),
            )
        return IssuedCapability(grant=grant, token=token)

    def authorize(self, *, token: str, scope: str) -> Capability:
        """Authorize one exact scope against current expiry and revocation.

        Args:
            token: Untrusted bearer credential.
            scope: Fixed operation required by the receiving route.

        Returns:
            Verified tenant and worker binding; lease checks remain required.

        Raises:
            CapabilityError: When access is unavailable or scope is missing.

        """
        digest: str = _digest(token=token)
        with self._lock:
            row: Row | None = self._connection.execute(
                "SELECT * FROM capabilities WHERE digest=?",
                (digest,),
            ).fetchone()
        if (
            row is None
            or row["revoked"]
            or not isfinite(row["expires"])
            or row["expires"] <= self._clock()
        ):
            msg: str = "Worker capability is unavailable"
            raise CapabilityError(msg)
        scopes: frozenset[str] = _scopes(raw=row["scopes"])
        _validate(owner=row["owner"], worker=row["worker"], scopes=scopes)
        if scope not in scopes:
            msg = "Worker capability does not grant this operation"
            raise CapabilityError(msg)
        return Capability(
            owner=row["owner"],
            worker=row["worker"],
            scopes=scopes,
            expires=row["expires"],
        )

    def revoke(self, *, owner: str, token: str) -> bool:
        """Revoke only a credential issued by this authenticated tenant.

        Args:
            owner: Transport-authenticated revoking tenant.
            token: Sensitive credential selected for revocation.

        Returns:
            Whether an owned credential was revoked, including repeat calls.

        """
        digest: str = _digest(token=token)
        with self._lock, self._connection:
            cursor: Cursor = self._connection.execute(
                "UPDATE capabilities SET revoked=1 WHERE digest=? AND owner=?",
                (digest, owner),
            )
            return cursor.rowcount == 1

    def close(self) -> None:
        """Close the ledger idempotently after its owning service stops."""
        with self._lock:
            if not self._closed:
                self._connection.close()
                self._closed = True


def _digest(*, token: str) -> str:
    """Validate a bounded versioned credential before indexing its digest.

    Args:
        token: Untrusted capability bearer value.

    Returns:
        Stable digest; never the original bearer secret.

    Raises:
        CapabilityError: When the credential encoding is unsupported.

    """
    if Constants.encoding.fullmatch(string=token) is None:
        msg: str = "Worker capability is unavailable"
        raise CapabilityError(msg)
    return sha256(data=token.encode(encoding="ascii")).hexdigest()


def _validate(*, owner: str, worker: str, scopes: frozenset[str]) -> None:
    """Reject wildcard, malformed or oversized worker authorizations.

    Args:
        owner: Authenticated tenant identifier.
        worker: Stable disposable worker identifier.
        scopes: Explicit operation scope set.

    Raises:
        CapabilityError: When authorization fields do not meet fixed bounds.

    """
    if (
        not owner
        or len(owner) > Constants.owner_length
        or any(character in owner for character in "\r\n\x00")
        or fullmatch(pattern=r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", string=worker)
        is None
        or not scopes
        or len(scopes) > Constants.scope_count
        or any(not _scope_valid(scope=scope) for scope in scopes)
    ):
        msg: str = "Invalid worker capability authorization"
        raise CapabilityError(msg)


def _scope_valid(*, scope: str) -> bool:
    """Recognize exact shell or bounded TCP resource authorizations.

    Args:
        scope: Explicit scope selected by the trusted issuing service.

    Returns:
        Whether the scope is a supported non-wildcard operation.

    """
    if scope == "shell":
        return True
    if fullmatch(pattern=r"resource:[1-9][0-9]{0,4}", string=scope) is None:
        return False
    return int(scope.removeprefix("resource:")) <= Constants.maximum_port


def _scopes(*, raw: str) -> frozenset[str]:
    """Decode stored authorization data without adopting malformed scopes.

    Args:
        raw: Private persisted scope list.

    Returns:
        Explicit stored operation scopes.

    Raises:
        CapabilityError: When the stored scope encoding is malformed.

    """
    try:
        value: JsonValue = cast(typ="JsonValue", val=loads(s=raw))
    except JSONDecodeError:
        msg: str = "Invalid worker capability authorization"
        raise CapabilityError(msg) from None
    if not isinstance(value, list) or any(
        not isinstance(item, str) for item in value
    ):
        msg = "Invalid worker capability authorization"
        raise CapabilityError(msg)
    return frozenset(item for item in value if isinstance(item, str))


def _schema(*, version: int) -> None:
    """Reject unsupported ledger versions before altering stored records.

    Args:
        version: Existing SQLite schema version.

    Raises:
        ValueError: When a newer or foreign schema is encountered.

    """
    if version not in (0, 1):
        msg: str = "Unsupported worker capability schema"
        raise ValueError(msg)
