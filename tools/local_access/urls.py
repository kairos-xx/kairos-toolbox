# Copyright (c) 2026 Project contributors.
"""Pick the direct LAN address a client should use instead of a tunnel."""

from __future__ import annotations

from ipaddress import IPv6Address
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from local_access.policy import Address, LanPolicy


def format_host(*, address: Address) -> str:
    """Render an address for use in a URL authority.

    Args:
        address: IPv4 or IPv6 address.

    Returns:
        The address, bracketed when IPv6.

    """
    return (
        f"[{address}]"
        if isinstance(address, IPv6Address)
        else str(object=address)
    )


def lan_urls(
    *,
    policy: LanPolicy,
    port: int,
    scheme: str = "http",
) -> tuple[str, ...]:
    """List the direct URLs of a listener, IPv4 first.

    Args:
        policy: Policy whose destinations are the listener's addresses.
        port: TCP port the listener serves.
        scheme: URL scheme, ``http`` or ``https``.

    Returns:
        One URL per destination, IPv4 before IPv6, each sorted.

    """
    ordered: list[Address] = sorted(
        policy.destinations,
        key=lambda address: (address.version, address),
    )
    return tuple(
        f"{scheme}://{format_host(address=address)}:{port}"
        for address in ordered
    )
