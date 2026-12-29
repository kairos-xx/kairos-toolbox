# Copyright (c) 2026 Project contributors.
"""LAN policy and fail-closed classification of transport metadata.

A ``Host`` header is untrusted. Strict classification needs the peer address
of the accepted socket and a destination address vouched for by a vetted
listener adapter (see :mod:`local_access.transport`).
"""

from __future__ import annotations

from dataclasses import dataclass
from ipaddress import (
    IPv4Address,
    IPv4Network,
    IPv6Address,
    IPv6Network,
    ip_address,
    ip_network,
)
from socket import (
    AF_INET,
    AF_INET6,
    SOCK_STREAM,
    AddressFamily,
    SocketKind,
    getaddrinfo,
    gethostname,
)
from tomllib import load
from typing import TYPE_CHECKING, Final, cast, final

from local_access.errors import LocalAccessError

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path
type Address = IPv4Address | IPv6Address
type Network = IPv4Network | IPv6Network


@final
class PolicyConstants:
    """Group the fixed values of policy handling.

    Attributes:
        table: ``pyproject.toml`` table that configures the policy.
        direct_lan: Reason reported for an accepted request.
        missing_peer: Reason reported when no peer address exists.
        invalid_peer: Reason reported for an unparsable peer address.
        peer_not_allowed: Reason reported for a peer outside the policy.
        destination_unverified: Reason reported without destination proof.
        invalid_destination: Reason reported for a malformed destination.
        destination_not_allowed: Reason reported for a foreign destination.

    """

    table: Final[str] = "local_access"
    direct_lan: Final[str] = "direct_lan"
    missing_peer: Final[str] = "missing_peer"
    invalid_peer: Final[str] = "invalid_peer"
    peer_not_allowed: Final[str] = "peer_not_allowed"
    destination_unverified: Final[str] = "destination_unverified"
    invalid_destination: Final[str] = "invalid_destination"
    destination_not_allowed: Final[str] = "destination_not_allowed"


@dataclass(frozen=True, slots=True, kw_only=True)
class LanDecision:
    """Non-sensitive diagnostic classification result.

    Attributes:
        local_accessed: Whether the request is a verified LAN request.
        reason: Short machine-readable explanation.

    """

    local_accessed: bool
    reason: str


def parse_address(*, value: str) -> Address:
    """Parse an IP address, dropping any IPv6 zone suffix.

    Args:
        value: Textual address such as ``192.168.1.5`` or ``fe80::1%en0``.

    Returns:
        The parsed address.

    """
    return ip_address(address=value.split(sep="%", maxsplit=1)[0])


@dataclass(frozen=True, slots=True, kw_only=True)
class LanPolicy:
    """Immutable policy; destination proof is required for privileged access.

    Attributes:
        networks: Networks the peer must belong to.
        destinations: Local addresses the listener may be reached through.
        excluded_peers: Peers never treated as LAN clients (for example the
            router or this host itself, which front public tunnels).

    """

    networks: tuple[Network, ...]
    destinations: frozenset[Address]
    excluded_peers: frozenset[Address] = frozenset()

    @classmethod
    def from_values(
        cls,
        *,
        networks: Iterable[str],
        destinations: Iterable[str],
        excluded_peers: Iterable[str] = (),
    ) -> LanPolicy:
        """Parse textual networks and addresses, rejecting invalid input.

        Args:
            networks: CIDR networks such as ``192.168.1.0/24``.
            destinations: Local listener addresses.
            excluded_peers: Peers that are never LAN clients.

        Returns:
            The validated policy.

        """
        return cls(
            networks=tuple(
                ip_network(address=value, strict=False) for value in networks
            ),
            destinations=frozenset(
                parse_address(value=value) for value in destinations
            ),
            excluded_peers=frozenset(
                parse_address(value=value) for value in excluded_peers
            ),
        )

    @classmethod
    def discover(cls, *, addresses: Iterable[str] | None = None) -> LanPolicy:
        """Build a policy from this host's private interface addresses.

        Host name resolution does not reveal netmasks, so each address
        becomes a single-host network and the host itself is excluded as a
        peer. Loopback and link-local addresses are ignored.

        Args:
            addresses: Candidate addresses; resolved from the host name when
                omitted.

        Returns:
            The discovered policy.

        Raises:
            LocalAccessError: When no private interface address exists.

        """
        candidates: Iterable[str] = (
            interface_addresses() if addresses is None else addresses
        )
        found: frozenset[Address] = frozenset(
            address
            for address in (parse_address(value=value) for value in candidates)
            if address.is_private
            and not address.is_loopback
            and not address.is_link_local
        )
        if not found:
            msg: str = "No private interface addresses discovered"
            raise LocalAccessError(msg)
        return cls(
            networks=tuple(
                ip_network(address=f"{address}/{address.max_prefixlen}")
                for address in sorted(found)
            ),
            destinations=found,
            excluded_peers=found,
        )

    @classmethod
    def from_pyproject(cls, *, path: Path) -> LanPolicy:
        """Load ``[tool.local_access]`` without executing project code.

        Args:
            path: ``pyproject.toml`` to read.

        Returns:
            The configured policy.

        """
        with path.open(mode="rb") as stream:
            document: dict[str, object] = load(stream)
        tool: object | dict[str, object] = document.get("tool", {})
        if isinstance(tool, dict):
            table: object = cast(typ="dict[str, object]", val=tool).get(
                PolicyConstants.table,
                {},
            )
        else:
            table = {}
        typed_table: dict[str, str | int | list[str | int]] = cast(
            typ="dict[str, str | int | list[str | int]]",
            val=table,
        )
        return cls.from_values(
            networks=_strings(table=typed_table, key="networks"),
            destinations=_strings(table=typed_table, key="destinations"),
            excluded_peers=_strings(table=typed_table, key="excluded_peers"),
        )

    def __post_init__(self) -> None:
        """Reject policies that would silently weaken verification.

        Raises:
            LocalAccessError: When networks or destinations are empty.

        """
        if not self.networks or not self.destinations:
            msg: str = "Networks and destinations must be nonempty"
            raise LocalAccessError(msg)


def _strings(
    *,
    table: dict[str, str | int | list[str | int]],
    key: str,
) -> list[str]:
    """Read a list of strings from a configuration table.

    Args:
        table: Decoded TOML table, or anything else.
        key: Entry to read.

    Returns:
        The string items; empty when the entry is absent or malformed.

    """
    entry: str | int | list[str | int] | None = table.get(key)
    return (
        [item for item in entry if isinstance(item, str)]
        if isinstance(entry, list)
        else []
    )


def interface_addresses() -> list[str]:
    """Resolve this host's addresses from its name.

    Returns:
        Textual IPv4 and IPv6 addresses; empty when resolution fails.

    """
    try:
        records: list[
            tuple[
                AddressFamily,
                SocketKind,
                int,
                str,
                tuple[str, int]
                | tuple[str, int, int, int]
                | tuple[int, bytes],
            ]
        ] = getaddrinfo(host=gethostname(), port=None, type=SOCK_STREAM)
    except OSError:
        return []
    return [
        sockaddr[0]
        for family, _kind, _proto, _name, sockaddr in records
        if family in {AF_INET, AF_INET6} and isinstance(sockaddr[0], str)
    ]


def classify(
    *,
    peer: str | None,
    destination: str | None,
    policy: LanPolicy,
) -> LanDecision:
    """Classify transport metadata without trusting forwarding headers.

    Args:
        peer: Address of the connected client, if any.
        destination: Local address vouched for by a listener adapter.
        policy: Policy to enforce.

    Returns:
        The decision with a short reason.

    """
    if peer is None:
        return LanDecision(
            local_accessed=False,
            reason=PolicyConstants.missing_peer,
        )
    try:
        address: Address = parse_address(value=peer)
    except ValueError:
        return LanDecision(
            local_accessed=False,
            reason=PolicyConstants.invalid_peer,
        )
    if address in policy.excluded_peers or not any(
        address in network for network in policy.networks
    ):
        return LanDecision(
            local_accessed=False,
            reason=PolicyConstants.peer_not_allowed,
        )
    if destination is None:
        return LanDecision(
            local_accessed=False,
            reason=PolicyConstants.destination_unverified,
        )
    try:
        target: Address = parse_address(value=destination)
    except ValueError:
        return LanDecision(
            local_accessed=False,
            reason=PolicyConstants.invalid_destination,
        )
    return (
        LanDecision(
            local_accessed=False,
            reason=PolicyConstants.destination_not_allowed,
        )
        if target not in policy.destinations
        else LanDecision(
            local_accessed=True,
            reason=PolicyConstants.direct_lan,
        )
    )
