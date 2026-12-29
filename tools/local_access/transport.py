# Copyright (c) 2026 Project contributors.
"""Listener isolation adapters with conservative transport classification.

The TCP adapter requires an explicit, externally enforced ingress boundary.
It cannot infer the pre-NAT destination or certify router and firewall rules.
"""

from __future__ import annotations

from ipaddress import IPv4Address, IPv6Address, ip_address
from os import getuid, stat_result
from typing import TYPE_CHECKING, Final, cast, final

from local_access.errors import LocalAccessError

if TYPE_CHECKING:
    from pathlib import Path

    from starlette.types import ASGIApp, Receive, Scope, Send
type Diagnostics = dict[str, str | bool]
type ExtensionData = (
    str | int | float | bool | bytes | None | list[str] | dict[str, str]
)


@final
class TransportConstants:
    """Group the fixed values of the transport adapters.

    Attributes:
        extension: ASGI ``extensions`` key carrying the vouched destination.
        socket_group_other_mask: Permission bits forbidden on the socket.
        parent_write_mask: Permission bits forbidden on its directory.

    """

    extension: Final[str] = "local_access.trusted_destination"
    socket_group_other_mask: Final[int] = 0o077
    parent_write_mask: Final[int] = 0o022


def _require_private(*, value: str, what: str) -> str:
    """Validate a private unicast address.

    Args:
        value: Textual address.
        what: Subject used in the error message.

    Returns:
        The normalised address.

    Raises:
        LocalAccessError: When the address is not private unicast.

    """
    address: IPv4Address | IPv6Address = ip_address(address=value)
    if (
        not address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_unspecified
        or address.is_multicast
        or address.is_reserved
    ):
        msg: str = f"{what} requires a private unicast IP"
        raise LocalAccessError(msg)
    return str(object=address)


def _extensions(*, scope: Scope) -> dict[str, ExtensionData]:
    """Copy a scope's extensions without any forged destination claim.

    Args:
        scope: ASGI connection scope.

    Returns:
        A mutable copy without the destination key.

    """
    current: dict[str, ExtensionData] | None = cast(
        typ="dict[str, ExtensionData] | None",
        val=scope.get("extensions"),
    )
    copied: dict[str, ExtensionData] = (
        dict(current) if isinstance(current, dict) else {}
    )
    _ = copied.pop(TransportConstants.extension, None)
    return copied


class ListenerProof:
    """Wrap a listener with a transport-origin assertion.

    Attributes:
        application: Wrapped ASGI application.
        private_ip: Address of the isolated private listener.
        trusted: Whether an independently enforced boundary was asserted.

    """

    def __init__(
        self,
        *,
        app: ASGIApp,
        private_ip: str,
        trusted: bool = False,
    ) -> None:
        """Validate a private bind address and the isolation assertion.

        Args:
            app: Wrapped ASGI application.
            private_ip: Non-loopback, non-link-local private bind address.
            trusted: Operator assertion of externally enforced isolation.

        """
        self.application: ASGIApp = app
        self.private_ip: str = _require_private(
            value=private_ip,
            what="Private listener",
        )
        self.trusted: bool = trusted

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        """Set proof only when the listener and server address agree.

        Args:
            scope: Connection scope supplied by the ASGI server.
            receive: Incoming ASGI messages.
            send: Outgoing ASGI messages.

        """
        updated: Scope = dict(scope)
        extensions: dict[str, ExtensionData] = _extensions(scope=scope)
        server: object = scope.get("server")
        if (
            scope["type"] == "http"
            and self.trusted
            and isinstance(server, tuple)
            and server
            and server[0] == self.private_ip
        ):
            extensions[TransportConstants.extension] = self.private_ip
        updated["extensions"] = extensions
        await self.application(updated, receive, send)


def private_listener(*, app: ASGIApp, address: str) -> ListenerProof:
    """Create a private TCP listener assertion; requires ingress isolation.

    Args:
        app: Wrapped ASGI application.
        address: Isolated private listener IP.

    Returns:
        TCP listener adapter.

    """
    return ListenerProof(app=app, private_ip=address, trusted=True)


def public_listener(*, app: ASGIApp, address: str) -> ListenerProof:
    """Create a public adapter that strips untrusted destination claims.

    Args:
        app: Wrapped ASGI application.
        address: Local address of the public listener.

    Returns:
        Public listener adapter.

    """
    return ListenerProof(app=app, private_ip=address, trusted=False)


class UnixSocketProof:
    """Mark requests arriving over a filesystem-protected Unix socket.

    A UDS peer's OS identity is not present in standard ASGI metadata. This
    adapter trusts socket permissions and exclusive binding; the deployment
    must not forward untrusted traffic into the socket.

    Attributes:
        application: Wrapped ASGI application.
        destination: Logical private destination for policy matching.
        socket_path: Filesystem path that must be a Unix socket.

    """

    def __init__(
        self,
        *,
        app: ASGIApp,
        socket_path: Path,
        destination: str,
    ) -> None:
        """Initialise a UDS adapter.

        Args:
            app: Wrapped ASGI application.
            socket_path: Protected Unix socket path.
            destination: Private destination configured in the policy.

        """
        self.application: ASGIApp = app
        self.destination: str = _require_private(
            value=destination,
            what="UDS destination",
        )
        self.socket_path: Path = socket_path

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        """Strip forged metadata and attest a protected socket.

        Args:
            scope: ASGI connection scope.
            receive: ASGI receive channel.
            send: ASGI send channel.

        """
        updated: Scope = dict(scope)
        extensions: dict[str, ExtensionData] = _extensions(scope=scope)
        if scope["type"] == "http" and self._secure():
            extensions[TransportConstants.extension] = self.destination
        updated["extensions"] = extensions
        await self.application(updated, receive, send)

    def _secure(self) -> bool:
        """Check ownership and permissions of the socket and its directory.

        Returns:
            ``True`` when only the current user can use the socket.

        """
        try:
            info: stat_result = self.socket_path.stat()
            parent: stat_result = self.socket_path.parent.stat()
            user: int = getuid()
            return (
                self.socket_path.is_socket()
                and info.st_uid == user
                and parent.st_uid == user
                and info.st_mode & TransportConstants.socket_group_other_mask
                == 0
                and parent.st_mode & TransportConstants.parent_write_mask == 0
            )
        except OSError:
            return False


def listener_diagnostics(*, adapter: ListenerProof) -> Diagnostics:
    """Describe the configured listener without claiming network isolation.

    Args:
        adapter: Listener adapter to inspect.

    Returns:
        Non-sensitive listener configuration and its unverified status.

    """
    return {
        "address": adapter.private_ip,
        "asserted_isolated": adapter.trusted,
        "network_isolation_verified": False,
    }
