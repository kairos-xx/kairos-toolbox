# Copyright (c) 2026 Project contributors.
"""Verify that a LAN pairing request reached the dedicated LAN listener.

District binds one socket on the host's private address. Wrapping the
application with :func:`vouched` lets ``local_access`` vouch for that
destination, so a request is a LAN request only when its peer is on the same
network *and* it arrived on that listener.
"""

from __future__ import annotations

from ipaddress import IPv4Address
from typing import TYPE_CHECKING

from local_access import LanPolicy, decide, private_listener

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fastapi import Request
    from starlette.types import ASGIApp

    from .pairing import LanAddress


def lan_policy(*, addresses: Iterable[LanAddress]) -> LanPolicy:
    """Describe the host's private networks and listener addresses.

    Args:
        addresses: The host's private IPv4 addresses and their networks.

    Returns:
        A policy accepting peers on those networks that reached the host
        through one of those addresses.

    """
    found: tuple[LanAddress, ...] = tuple(addresses)
    return LanPolicy(
        networks=tuple(item.network for item in found),
        destinations=frozenset(IPv4Address(address=i.address) for i in found),
    )


def verified_lan_request(*, request: Request, policy: LanPolicy) -> bool:
    """Tell whether a request is a verified LAN request.

    Args:
        request: Incoming request.
        policy: Policy built by :func:`lan_policy`.

    Returns:
        ``True`` only for an on-network peer on the LAN listener.

    """
    return decide(request=request, policy=policy).local_accessed


def vouched(*, app: ASGIApp, address: LanAddress) -> ASGIApp:
    """Vouch for requests that arrive on the LAN listener.

    Args:
        app: Application served on the LAN and loopback sockets.
        address: The host's LAN address that the listener is bound to.

    Returns:
        The application wrapped with the destination proof.

    """
    return private_listener(app=app, address=address.address)
