# Copyright (c) 2026 Project contributors.
"""Issue, track and redeem signed URIs that each run one district command."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from hashlib import sha256
from tomllib import load as _toml_load
from typing import TYPE_CHECKING, Final, cast, final

from bowman.errors import AuthorizationError
from bowman.security import NonceStore
from bowman.uri import SignedURIManager, SignedURIRequest

from .bowman_store import BowmanRecord, BowmanStore
from .district_commands import (
    CommandConstants,
    CommandError,
    CommandSpec,
    Danger,
    DistrictCommands,
)
from .exposure import discover_pyproject
from .identity import IdentityStore
from .ipc import IpcEndpoint
from .product import Product

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import datetime
    from pathlib import Path

    from .json_config import JsonValue
    from .widgets import CommandResult


class UriState(StrEnum):
    """Say whether a URI can still be used.

    Attributes:
        active: It can be run.
        used: It was run and is spent.
        expired: Its lifetime ended.
        revoked: Its owner cancelled it.

    """

    active = "active"
    used = "used"
    expired = "expired"
    revoked = "revoked"


@final
class UriConstants:
    """Group URI-registry constants.

    Attributes:
        prefix: Operation-name prefix of district-command URIs.
        subject: Subject recorded in each signature.
        domain: Label that separates this signing key from every other.
        minimum_ttl: Shortest lifetime, in seconds.
        maximum_ttl: Longest lifetime, in seconds.
        retained: Most tickets kept in memory.
        archived: Older rolled-over terminal records retained for audit.

    """

    prefix: Final[str] = "district."
    subject: Final[str] = "web-console"
    domain: Final[bytes] = b"\0district-web-uri-v1"
    minimum_ttl: Final[int] = 30
    maximum_ttl: Final[int] = 604_800
    retained: Final[int] = 100
    archived: Final[int] = 1000


@dataclass(frozen=True, slots=True, kw_only=True)
class IssuedUri:
    """A ticket as it is shown to the person who issued it.

    Attributes:
        id: Stable identifier of the ticket.
        uri: The signed URI itself.
        command: Name of the command the ticket runs.
        title: Name of that command shown to people.
        values: The fixed input the command runs with.
        destructive: Whether the command removes something.
        created_at: When the ticket was issued.
        expires_at: When the ticket stops working.
        state: Whether it can still be used.
        policies: Executable limits and authorization choices.
        properties: Caller-defined metadata carried beside the capability.
        use_count: Successful atomic claims recorded for this capability.

    """

    id: str
    uri: str
    command: str
    title: str
    values: dict[str, str]
    destructive: bool
    created_at: datetime
    expires_at: datetime
    state: UriState
    policies: dict[str, JsonValue]
    properties: dict[str, JsonValue]
    use_count: int

    def as_json(self) -> dict[str, JsonValue]:
        """Render the ticket.

        Returns:
            A JSON-compatible mapping.

        """
        values: dict[str, JsonValue] = {**self.values}
        return {
            "id": self.id,
            "uri": self.uri,
            "command": self.command,
            "title": self.title,
            "values": values,
            "destructive": self.destructive,
            "createdAt": self.created_at.isoformat(),
            "expiresAt": self.expires_at.isoformat(),
            "state": self.state.value,
            "policies": dict(self.policies),
            "properties": dict(self.properties),
            "useCount": self.use_count,
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class UriCreation:
    """Policy and metadata choices for one newly issued capability.

    Attributes:
        confirmed: Whether issuance was explicitly confirmed.
        single_use: Whether first successful redemption spends the URI.
        short: Optional short-form preference for the issued URI.
        policies: Optional capability policies carried by the URI.
        properties: Optional presentation properties carried by the URI.

    """

    confirmed: bool
    single_use: bool = True
    short: bool | None = None
    policies: dict[str, JsonValue] | None = None
    properties: dict[str, JsonValue] | None = None


@final
class UriRegistry:
    """Issue single-use, expiring URIs that each run one district command.

    Tickets, policies, properties, state changes and short-code mappings live
    in District's private SQLite database. Atomic claims prevent two dashboard
    processes from consuming the same capability.
    """

    def __init__(
        self,
        *,
        commands: DistrictCommands,
        home: Path,
        clock: Callable[[], datetime],
    ) -> None:
        """Create the registry.

        Args:
            commands: The command layer tickets run through.
            home: Home directory holding the district state.
            clock: Source of the current time, injected so expiry is
                reproducible.

        """
        self._commands: DistrictCommands = commands
        self._clock: Callable[[], datetime] = clock
        self._store: BowmanStore = BowmanStore(home=home)
        self._short: bool = self._bowman_default(home=home)
        self._manager: SignedURIManager = SignedURIManager(
            scheme=Product.url_scheme,
            issuer="district",
            audience=IdentityStore(home=home).host_id(),
            key=sha256(
                data=IpcEndpoint.for_home(home=home).authkey
                + UriConstants.domain,
            ).digest(),
            nonces=NonceStore(),
            shortener=self._store.shortener(),
        )

    def create(
        self,
        *,
        command: str,
        values: dict[str, str],
        ttl_seconds: int,
        creation: UriCreation,
    ) -> IssuedUri:
        """Issue a ticket that runs ``command`` once with fixed input.

        Args:
            command: Name of the district command.
            values: Input the command will run with.
            ttl_seconds: Requested lifetime; kept within the allowed range.
            creation: Confirmation, link format, policy and property choices.

        Returns:
            The issued ticket.

        Raises:
            CommandError: When the command is unknown, its input is invalid,
                or it is destructive and was not confirmed.

        """
        spec: CommandSpec
        clean: dict[str, str]
        spec, clean = self._commands.prepare(name=command, values=values)
        destructive: bool = spec.danger is Danger.destructive
        if destructive and not creation.confirmed:
            raise CommandError(
                message=f"{spec.title} needs your confirmation.",
                status=CommandConstants.conflict,
            )
        lifetime: int = max(
            UriConstants.minimum_ttl,
            min(UriConstants.maximum_ttl, ttl_seconds),
        )
        full_uri: str = self._manager.create(
            operation=UriConstants.prefix + command,
            values=dict(clean),
            subject=UriConstants.subject,
            ttl=timedelta(seconds=lifetime),
        )
        uri: str = full_uri
        shortened: bool = (
            self._short if creation.short is None else creation.short
        )
        if shortened:
            uri = self._manager.shorten(uri=full_uri)
        request: SignedURIRequest = self._manager.validate(
            uri=uri,
            consume=False,
        )
        policy: dict[str, JsonValue] = {
            "ttlSeconds": lifetime,
            "singleUse": creation.single_use,
            "confirmed": creation.confirmed,
            "destructive": destructive,
            "short": shortened,
            **(creation.policies or {}),
        }
        now: datetime = self._clock()
        self._store.insert(
            record=BowmanRecord(
                request_id=request.request_id,
                uri=uri,
                operation=request.operation,
                command=command,
                title=spec.title,
                subject=request.subject,
                trace_id=request.trace_id,
                values=clean,
                policies=policy,
                properties=dict(creation.properties or {}),
                destructive=destructive,
                created_at=now,
                expires_at=now + timedelta(seconds=lifetime),
                state=UriState.active.value,
            ),
            visible=UriConstants.retained,
            retained=UriConstants.archived,
        )
        return self.get(uri_id=request.request_id)

    def items(self) -> tuple[IssuedUri, ...]:
        """List every ticket, newest first.

        Returns:
            The tickets with their current state.

        """
        return tuple(
            self._view(record=record)
            for record in self._store.items(now=self._clock())
        )

    def get(self, *, uri_id: str) -> IssuedUri:
        """Look up one ticket.

        Args:
            uri_id: Ticket identifier.

        Returns:
            The ticket with its current state.

        Raises:
            CommandError: When there is no such ticket.

        """
        return self._view(record=self._record(uri_id=uri_id))

    def revoke(self, *, uri_id: str) -> IssuedUri:
        """Cancel a ticket so it can no longer run.

        Args:
            uri_id: Ticket identifier.

        Returns:
            The ticket, now revoked unless it was already spent.

        Raises:
            CommandError: When there is no such ticket.
            _missing: When there is no such ticket.

        """
        record: BowmanRecord | None = self._store.revoke(
            request_id=uri_id,
            now=self._clock(),
        )
        if record is None:
            raise self._missing()
        return self._view(record=record)

    def run(self, *, uri_id: str) -> CommandResult:
        """Run a ticket's command; the ticket is spent whatever the outcome.

        Args:
            uri_id: Ticket identifier.

        Returns:
            What the command produced.

        Raises:
            CommandError: When the ticket cannot run, its signature does not
                verify, or the command fails.

        """
        record: BowmanRecord = self._record(uri_id=uri_id)
        view: IssuedUri = self._view(record=record)
        if view.state is not UriState.active:
            raise CommandError(
                message=f"This URI is {view.state.value} and cannot run.",
                status=CommandConstants.conflict,
            )
        _ = self._verify(uri=record.uri, consume=False)
        single_use: bool = record.policies.get("singleUse") is not False
        claimed: bool
        state: str | None
        if single_use:
            claimed, state = self._store.claim(
                request_id=uri_id,
                now=self._clock(),
            )
        else:
            claimed, _, state = self._store.use(
                request_id=uri_id,
                now=self._clock(),
            )
        if not claimed:
            raise CommandError(
                message=f"This URI is {state or 'missing'} and cannot run.",
                status=CommandConstants.conflict,
            )
        _ = self._verify(uri=record.uri, consume=single_use)
        return self._commands.run(
            name=record.command,
            values=record.values,
            confirmed=True,
        )

    def redeem(self, *, uri: str) -> CommandResult:
        """Verify and run a URI that was pasted in.

        Args:
            uri: The signed URI.

        Returns:
            What the command produced.

        Raises:
            CommandError: When the URI is forged, spent, expired or is not a
                district URI, or the command fails.

        """
        request: SignedURIRequest = self._verify(uri=uri, consume=False)
        if not request.operation.startswith(UriConstants.prefix):
            raise CommandError(
                message="That URI does not run a district command.",
                status=CommandConstants.bad_request,
            )
        if (
            self._store.get(request_id=request.request_id, now=self._clock())
            is not None
        ):
            return self.run(uri_id=request.request_id)
        command: str = request.operation[len(UriConstants.prefix) :]
        values: dict[str, str] = {
            name: str(object=value) for name, value in request.values.items()
        }
        spec: CommandSpec
        clean: dict[str, str]
        spec, clean = self._commands.prepare(name=command, values=values)
        self._store.insert(
            record=BowmanRecord(
                request_id=request.request_id,
                uri=uri,
                operation=request.operation,
                command=command,
                title=spec.title,
                subject=request.subject,
                trace_id=request.trace_id,
                values=clean,
                policies={
                    "singleUse": True,
                    "imported": True,
                    "destructive": spec.danger is Danger.destructive,
                },
                properties={},
                destructive=spec.danger is Danger.destructive,
                created_at=request.issued_at,
                expires_at=request.expires_at,
                state=UriState.active.value,
            ),
            visible=UriConstants.retained,
            retained=UriConstants.archived,
        )
        return self.run(uri_id=request.request_id)

    @staticmethod
    def _missing() -> CommandError:
        """Build the canonical missing-Arrow error.

        Returns:
            The not-found error.

        """
        return CommandError(
            message="There is no such URI.",
            status=CommandConstants.not_found,
        )

    @staticmethod
    def _bowman_default(*, home: Path) -> bool:
        """Read ``[tool.bowman] short`` from the nearest pyproject.

        Args:
            home: Directory to start the search above.

        Returns:
            Whether newly issued URIs default to their short form.

        """
        pyproject: Path | None = discover_pyproject(start=home)
        if pyproject is None:
            return False
        try:
            data: dict[str, object] = cast(
                typ="dict[str, object]",
                val=_toml_load(pyproject.open(mode="rb")),
            )
        except OSError:
            return False
        tool: object = data.get("tool", {})
        if not isinstance(tool, dict):
            return False
        typed_tool: dict[str, object] = cast(typ="dict[str, object]", val=tool)
        bowman: object = typed_tool.get("bowman", {})
        if not isinstance(bowman, dict):
            return False
        typed_bowman: dict[str, object] = cast(
            typ="dict[str, object]",
            val=bowman,
        )
        return typed_bowman.get("short") is True

    @staticmethod
    def _view(*, record: BowmanRecord) -> IssuedUri:
        """Describe a record, working out its current state.

        Args:
            record: The record.

        Returns:
            The ticket as shown to the person.

        """
        state: UriState = UriState(record.state)
        return IssuedUri(
            id=record.request_id,
            uri=record.uri,
            command=record.command,
            title=record.title,
            values=dict(record.values),
            destructive=record.destructive,
            created_at=record.created_at,
            expires_at=record.expires_at,
            state=state,
            policies=dict(record.policies),
            properties=dict(record.properties),
            use_count=record.use_count,
        )

    def _verify(self, *, uri: str, consume: bool) -> SignedURIRequest:
        """Check a URI's signature, lifetime and replay state.

        Args:
            uri: The signed URI.
            consume: Whether to spend it.

        Returns:
            The verified request.

        Raises:
            CommandError: When the URI does not verify; a replay is a 409 and
                anything else a 400.

        """
        try:
            return self._manager.validate(uri=uri, consume=consume)
        except AuthorizationError as error:
            replay: bool = "replay" in str(object=error).lower()
            raise CommandError(
                message=(
                    "This URI was already used."
                    if replay
                    else "That URI is not valid."
                ),
                status=(
                    CommandConstants.conflict
                    if replay
                    else CommandConstants.bad_request
                ),
            ) from error

    def _record(self, *, uri_id: str) -> BowmanRecord:
        """Find a ticket's record.

        Args:
            uri_id: Ticket identifier.

        Returns:
            The record.

        Raises:
            CommandError: When there is no such ticket.
            _missing: When there is no such ticket.

        """
        record: BowmanRecord | None = self._store.get(
            request_id=uri_id,
            now=self._clock(),
        )
        if record is None:
            raise self._missing()
        return record
