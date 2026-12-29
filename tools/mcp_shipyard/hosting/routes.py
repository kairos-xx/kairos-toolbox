# Copyright (c) 2026 Project contributors.
"""Where an agent can reach the broker, and signed invitations to do so.

The broker is the handshaker of the control plane: it tells an agent which
endpoints serve its environment and picks their order by where the caller
is. A caller on the host gets loopback first, one on the same network gets
the LAN address first, and a remote caller only ever sees the public URL, so
LAN addresses are not disclosed and traffic is not tunnelled needlessly.

The route choice is guidance, never a security boundary: every endpoint
still requires an API key. An invitation is a Bowman-signed, short-lived,
single-use URI bound to one tenant that carries the environment and its
routes. Consumed nonces survive broker restarts in a transactional ledger.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from ipaddress import (
    IPv4Address,
    IPv4Interface,
    IPv4Network,
    IPv6Address,
    ip_address,
)
from json import JSONDecodeError, dumps, loads
from os import O_CREAT, O_EXCL, O_WRONLY, close
from os import open as open_descriptor
from os import write as write_descriptor
from secrets import token_bytes
from socket import AF_INET
from time import time
from typing import TYPE_CHECKING, Final, cast, final

from psutil import net_if_addrs

from mcp_shipyard.hosting.errors import (
    ForbiddenError,
    InvalidRequestError,
    UnauthorizedError,
)
from tools.bowman.errors import AuthorizationError, BowmanError
from tools.bowman.nonces import SqliteNonceStore
from tools.bowman.uri import SignedURIManager

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from mcp_shipyard.hosting.models import JsonObject, JsonValue
    from mcp_shipyard.hosting.settings import HostingSettings
    from tools.bowman.uri import SignedURIRequest
    from tools.conjure.job_security import Principal


@final
class Constants:
    """Fixed values of routing and invitations.

    Attributes:
        scheme: URI scheme of invitations.
        issuer: Issuer stamped on invitations.
        audience: Audience invitations are valid for.
        operation: Operation name an invitation carries.
        key_name: File holding the signing key below the data root.
        key_bytes: Length of the signing key.
        key_mode: Permission bits of the key file.
        loopback_names: Bind addresses that only loopback callers reach.
        wildcards: Bind addresses that listen on every interface.
        loopback: Address advertised on the host itself.
        no_container_endpoint: Why no container endpoint is offered.
        access_operation: Operation name an access link carries.
        access_max_seconds: Longest lifetime an access link may be given.
        nonce_schema: Current replay-ledger schema version.

    """

    scheme: Final[str] = "shipyard"
    issuer: Final[str] = "mcp-shipyard"
    audience: Final[str] = "mcp-agent"
    operation: Final[str] = "environment.invite"
    key_name: Final[str] = "invitation.key"
    key_bytes: Final[int] = 32
    key_mode: Final[int] = 0o600
    loopback_names: Final[frozenset[str]] = frozenset(
        {"127.0.0.1", "::1", "localhost"},
    )
    wildcards: Final[frozenset[str]] = frozenset(
        {str(object=IPv4Address(address=0)), "", "::"},
    )
    loopback: Final[str] = "127.0.0.1"
    no_container_endpoint: Final[str] = (
        "container port publishing is not implemented; "
        "use the relay routes through the broker"
    )
    access_operation: Final[str] = "environment.access"
    access_max_seconds: Final[float] = 86400.0
    nonce_schema: Final[int] = 1


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Route:
    """One endpoint that reaches the broker.

    Attributes:
        kind: ``loopback``, ``lan`` or ``public``.
        url: Base URL of the broker at that endpoint.

    """

    kind: str
    url: str

    def payload(self: Route) -> JsonObject:
        """Serialize the route.

        Returns:
            The JSON form.

        """
        return {"kind": self.kind, "url": self.url}


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Invitation:
    """A redeemed invitation.

    Attributes:
        env_id: Environment it grants a route to.
        subject: Tenant it was issued to.
        shell_owner: Who owns the District session for the environment.
        routes: Endpoints the issuer offered, in preference order.
        expires_at: Epoch seconds after which it is void.

    """

    env_id: str
    subject: str
    shell_owner: str
    routes: tuple[Route, ...]
    expires_at: float


def host_interfaces() -> tuple[IPv4Interface, ...]:
    """List this machine's non-loopback IPv4 interfaces.

    Returns:
        Each address with its network mask.

    """
    found: list[IPv4Interface] = []
    for addresses in net_if_addrs().values():
        for address in addresses:
            if address.family != AF_INET or not address.netmask:
                continue
            interface: IPv4Interface = IPv4Interface(
                address=f"{address.address}/{address.netmask}",
            )
            if not interface.ip.is_loopback:
                found.append(interface)
    return tuple(found)


@final
class RouteAdvisor:
    """Choose and order the endpoints offered for an environment."""

    def __init__(
        self,
        *,
        settings: HostingSettings,
        interfaces: Callable[[], tuple[IPv4Interface, ...]] = host_interfaces,
    ) -> None:
        """Wire the advisor.

        Args:
            settings: Resolved configuration naming the bind address,
                port and optional public URL.
            interfaces: Source of the host's network interfaces.

        """
        self._settings: HostingSettings = settings
        self._interfaces: Callable[[], tuple[IPv4Interface, ...]] = interfaces

    def routes(
        self: RouteAdvisor,
        *,
        client: str | None,
        access: str,
    ) -> tuple[Route, ...]:
        """Order the endpoints for one caller.

        Args:
            client: The caller's address, or ``None`` when unknown (the
                caller is then offered every non-loopback endpoint).
            access: The environment's access policy; ``direct`` never
                offers the public endpoint.

        Returns:
            Endpoints most direct first. A remote caller sees only the
            public endpoint, and nothing when there is none or the
            environment is ``direct`` only.

        """
        loopback: tuple[Route, ...] = self._loopback()
        lan: tuple[Route, ...] = self._lan()
        public: tuple[Route, ...] = (
            () if access == "direct" else self._public()
        )
        where: str = self._where(client=client)
        if where == "loopback":
            return (*loopback, *lan, *public)
        if where == "lan":
            return (*lan, *public)
        if where == "remote":
            return public
        return (*lan, *public) or loopback

    def invitation_routes(
        self: RouteAdvisor,
        *,
        access: str,
    ) -> tuple[Route, ...]:
        """List the endpoints an invitation offers any redeemer.

        Args:
            access: The environment's access policy.

        Returns:
            Network endpoints first, the public one last; the host's
            loopback address only when nothing else exists.

        """
        return self.routes(client=None, access=access)

    def classify(self: RouteAdvisor, *, client: str | None) -> str:
        """Say where a caller is relative to the host.

        Args:
            client: The caller's address.

        Returns:
            ``loopback``, ``lan``, ``remote`` or ``unknown``.

        """
        return self._where(client=client)

    def _where(self: RouteAdvisor, *, client: str | None) -> str:
        """Place a caller on the host, its networks, or elsewhere.

        Args:
            client: The caller's address.

        Returns:
            ``loopback``, ``lan``, ``remote`` or ``unknown``.

        """
        if not client:
            return "unknown"
        try:
            address: IPv4Address | IPv6Address = ip_address(address=client)
        except ValueError:
            return "unknown"
        if address.is_loopback:
            return "loopback"
        networks: tuple[IPv4Network, ...] = tuple(
            interface.network for interface in self._interfaces()
        )
        if any(address in network for network in networks):
            return "lan"
        return "remote"

    def _loopback(self: RouteAdvisor) -> tuple[Route, ...]:
        """Offer the loopback endpoint when the broker listens there.

        Returns:
            The route, or nothing when bound to a specific LAN address.

        """
        host: str = self._settings.host
        if host in Constants.loopback_names or host in Constants.wildcards:
            return (
                Route(
                    kind="loopback",
                    url=f"http://{Constants.loopback}:{self._settings.port}",
                ),
            )
        return ()

    def _lan(self: RouteAdvisor) -> tuple[Route, ...]:
        """Offer an endpoint per reachable LAN address.

        Returns:
            Routes for the bound address, or every interface address
            when listening on all of them; none when loopback-only.

        """
        host: str = self._settings.host
        port: int = self._settings.port
        if host in Constants.loopback_names:
            return ()
        if host in Constants.wildcards:
            return tuple(
                Route(kind="lan", url=f"http://{interface.ip}:{port}")
                for interface in self._interfaces()
            )
        return (Route(kind="lan", url=f"http://{host}:{port}"),)

    def _public(self: RouteAdvisor) -> tuple[Route, ...]:
        """Offer the configured public endpoint.

        Returns:
            The route, or nothing when no public URL is configured.

        """
        url: str = self._settings.public_url.rstrip("/")
        return (Route(kind="public", url=url),) if url else ()


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class AccessGrant:
    """What a verified access link carries.

    Attributes:
        subject: Tenant the link was issued to.
        env_id: Environment it opens.
        expires_at: Epoch second it stops working.

    """

    subject: str
    env_id: str
    expires_at: float


class InvitationNonces(SqliteNonceStore):
    """Preserve the application error contract over Bowman's nonce ledger."""

    def __init__(self, *, path: Path, retention: timedelta) -> None:
        """Adapt replay-store initialization failures for the application.

        Args:
            path: Private replay-ledger database.
            retention: Minimum duration consumed nonces must remain stored.

        Raises:
            InvalidRequestError: When the ledger format is unsupported.

        """
        try:
            super().__init__(path=path, retention=retention)
        except ValueError as error:
            msg: str = "Unsupported invitation replay schema"
            raise InvalidRequestError(msg) from error


class InvitationDesk:
    """Issue and redeem Bowman-signed environment invitations."""

    def __init__(self, *, settings: HostingSettings) -> None:
        """Load or create the signing key and the replay memory.

        Args:
            settings: Resolved configuration; the key is kept under the
                data root with owner-only permissions.

        """
        self._ttl: float = settings.invitation_seconds
        settings.root.mkdir(parents=True, exist_ok=True)
        self._manager: SignedURIManager = SignedURIManager(
            scheme=settings.uri_scheme,
            issuer=settings.uri_issuer,
            audience=settings.uri_audience,
            key=_signing_key(path=settings.root / Constants.key_name),
            nonces=InvitationNonces(
                path=settings.root / "invitation-nonces.sqlite3",
                retention=timedelta(
                    seconds=max(self._ttl, Constants.access_max_seconds),
                ),
            ),
            default_ttl=timedelta(seconds=self._ttl),
        )

    def issue(
        self: InvitationDesk,
        *,
        subject: str,
        env_id: str,
        shell_owner: str,
        routes: tuple[Route, ...],
    ) -> tuple[str, float]:
        """Sign an invitation for one tenant and environment.

        Args:
            subject: Tenant the invitation is bound to.
            env_id: Environment it concerns.
            shell_owner: Who owns the District session.
            routes: Endpoints offered, in preference order.

        Returns:
            The signed URI and the epoch second it expires at.

        """
        uri: str = self._manager.create(
            operation=Constants.operation,
            values={
                "env": env_id,
                "shell_owner": shell_owner,
                "routes": dumps(
                    obj=[route.payload() for route in routes],
                    separators=(",", ":"),
                ),
            },
            subject=subject,
        )
        return uri, time() + self._ttl

    def redeem(
        self: InvitationDesk,
        *,
        uri: str,
        principal: Principal,
    ) -> Invitation:
        """Verify an invitation and consume it.

        Args:
            uri: The signed URI.
            principal: The caller; it must be the tenant the invitation
                was issued to, or an administrator.

        Returns:
            What the invitation carries.

        Raises:
            InvalidRequestError: When it is malformed, forged, expired,
                already used, or not an environment invitation.
            ForbiddenError: When it belongs to another tenant. A refused
                redemption does not consume the invitation, so one
                tenant's failed attempt cannot burn another's.

        """
        try:
            preview: SignedURIRequest = self._manager.validate(
                uri=uri,
                consume=False,
            )
        except (AuthorizationError, BowmanError) as error:
            msg: str = f"Invitation rejected: {error}"
            raise InvalidRequestError(msg) from error
        if preview.operation != Constants.operation:
            msg = "Not an environment invitation"
            raise InvalidRequestError(msg)
        if preview.subject != principal.name and not principal.permits(
            scope="admin",
        ):
            msg = "The invitation belongs to another tenant"
            raise ForbiddenError(msg)
        env_id: object = preview.values.get("env")
        shell_owner: object = preview.values.get("shell_owner")
        if not isinstance(env_id, str) or not isinstance(shell_owner, str):
            msg = "The invitation is incomplete"
            raise InvalidRequestError(msg)
        try:
            request: SignedURIRequest = self._manager.validate(uri=uri)
        except (AuthorizationError, BowmanError) as error:
            msg = f"Invitation rejected: {error}"
            raise InvalidRequestError(msg) from error
        return Invitation(
            env_id=env_id,
            subject=request.subject,
            shell_owner=shell_owner,
            routes=_decode_routes(raw=request.values.get("routes")),
            expires_at=request.expires_at.timestamp(),
        )

    def revoke(self, *, uri: str, principal: Principal) -> None:
        """Revoke an invitation using the durable consumed-nonce ledger.

        Args:
            uri: Invitation to invalidate.
            principal: Its tenant or an administrator.

        """
        _ = self.redeem(uri=uri, principal=principal)

    def issue_access(
        self: InvitationDesk,
        *,
        subject: str,
        env_id: str,
        seconds: float | None = None,
    ) -> tuple[str, float]:
        """Sign a reusable access link for one tenant and environment.

        Unlike an invitation, an access link is not consumed: it works
        until it expires, so a downloaded client can call the broker
        repeatedly. It is a distinct operation, so it can never be
        redeemed as an invitation or the reverse.

        Args:
            subject: Tenant the link is bound to.
            env_id: Environment it opens.
            seconds: Lifetime; the invitation lifetime when omitted,
                never more than a day.

        Returns:
            The signed token and the epoch second it expires at.

        """
        lifetime: float = min(
            self._ttl if seconds is None else max(seconds, 1.0),
            Constants.access_max_seconds,
        )
        token: str = self._manager.create(
            operation=Constants.access_operation,
            values={"env": env_id},
            subject=subject,
            ttl=timedelta(seconds=lifetime),
        )
        return token, time() + lifetime

    def check_access(self: InvitationDesk, *, token: str) -> AccessGrant:
        """Verify an access link without consuming it.

        Args:
            token: The signed token.

        Returns:
            What the link opens and for whom.

        Raises:
            UnauthorizedError: When it is malformed, forged, expired, or
                not an access link.

        """
        try:
            request: SignedURIRequest = self._manager.validate(
                uri=token,
                consume=False,
            )
        except (AuthorizationError, BowmanError):
            msg: str = "Access link rejected"
            raise UnauthorizedError(msg) from None
        env_id: object = request.values.get("env")
        if request.operation != Constants.access_operation or not isinstance(
            env_id,
            str,
        ):
            msg = "Access link rejected"
            raise UnauthorizedError(msg)
        return AccessGrant(
            subject=request.subject,
            env_id=env_id,
            expires_at=request.expires_at.timestamp(),
        )


def _decode_routes(*, raw: JsonValue) -> tuple[Route, ...]:
    """Decode the routes an invitation carries.

    Args:
        raw: The signed ``routes`` value.

    Returns:
        The routes; none when the value is absent or malformed (it was
        signed by this broker, so malformed means a foreign issuer).

    """
    if not isinstance(raw, str):
        return ()
    try:
        decoded: JsonValue = cast(typ="JsonValue", val=loads(s=raw))
    except JSONDecodeError:
        return ()
    entries: list[JsonValue] = decoded if isinstance(decoded, list) else []
    return tuple(
        Route(
            kind=str(object=entry["kind"]),
            url=str(object=entry["url"]),
        )
        for entry in entries
        if isinstance(entry, dict)
        and isinstance(entry.get("kind"), str)
        and isinstance(entry.get("url"), str)
    )


def _signing_key(*, path: Path) -> bytes:
    """Load the invitation signing key, creating it on first use.

    Args:
        path: Key file.

    Returns:
        The key bytes.

    Raises:
        ValueError: When an existing key file has the wrong length.

    """
    if path.exists():
        key: bytes = path.read_bytes()
        if len(key) != Constants.key_bytes:
            msg: str = f"Invalid invitation key length in {path}"
            raise ValueError(msg)
        return key
    key = token_bytes(nbytes=Constants.key_bytes)
    descriptor: int = open_descriptor(
        path=path,
        flags=O_WRONLY | O_CREAT | O_EXCL,
        mode=Constants.key_mode,
    )
    try:
        _ = write_descriptor(descriptor, key)
    finally:
        close(fd=descriptor)
    return key
