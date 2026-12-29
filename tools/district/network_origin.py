# Copyright (c) 2026 Project contributors.
"""Identify whether a public request comes from the host's own network.

A browser that reaches District through the public tunnel but shares the
host's public address is on the same local network, so it can be moved onto
the host's LAN address instead of staying on the tunnel. The comparison only
chooses that convenient redirect: the LAN listener still performs its own
private-network check and one-time token exchange, so a spoofed forwarded
header cannot grant access.
"""

from __future__ import annotations

from http.client import HTTPResponse, HTTPSConnection
from ipaddress import IPv4Address, IPv6Address, ip_address
from time import monotonic
from typing import TYPE_CHECKING, Final, final

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping


@final
class Constants:
    """Group public-address discovery settings.

    Attributes:
        discovery_hosts: HTTPS hosts that report the public address, one
            per IP family, so a dual-stack host learns both.
        discovery_path: Request path on the discovery host.
        timeout_seconds: Probe timeout in seconds.
        refresh_seconds: How long a discovered address set stays valid;
            internet providers rotate addresses, so it is re-learned.
        response_ok: HTTP status expected from the discovery probe.
        forwarded_header: Header carrying the original client address.
        real_ip_header: Fallback header carrying the client address.

    """

    discovery_hosts: Final[tuple[str, ...]] = (
        "api.ipify.org",
        "api6.ipify.org",
    )
    discovery_path: Final[str] = "/"
    timeout_seconds: Final[float] = 3.0
    refresh_seconds: Final[float] = 300.0
    response_ok: Final[int] = 200
    forwarded_header: Final[str] = "x-forwarded-for"
    real_ip_header: Final[str] = "x-real-ip"


def discover_public_addresses() -> frozenset[str]:
    """Return the host's public addresses through small HTTPS probes.

    Returns:
        Canonical public IPv4 and IPv6 addresses that could be learned;
        empty when the host is offline.

    """
    return frozenset(
        address
        for host in Constants.discovery_hosts
        if (address := _discover(host=host)) is not None
    )


def _discover(*, host: str) -> str | None:
    """Ask one discovery host which public address it sees.

    Args:
        host: HTTPS host that echoes the caller's address.

    Returns:
        Canonical public address, or ``None`` when the probe fails.

    """
    connection: HTTPSConnection = HTTPSConnection(
        host=host,
        timeout=Constants.timeout_seconds,
    )
    try:
        connection.request(method="GET", url=Constants.discovery_path)
        response: HTTPResponse = connection.getresponse()
        if response.status != Constants.response_ok:
            return None
        payload: str = response.read().decode(encoding="ascii").strip()
        return _canonical(value=payload)
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    finally:
        connection.close()


@final
class PublicAddresses:
    """Remember the host's public addresses and re-learn them over time."""

    def __init__(
        self,
        *,
        probe: Callable[[], frozenset[str]] = discover_public_addresses,
        clock: Callable[[], float] = monotonic,
        refresh_seconds: float = Constants.refresh_seconds,
    ) -> None:
        """Create an empty cache; nothing is probed until first use.

        Args:
            probe: Learns the current public addresses.
            clock: Monotonic time source in seconds.
            refresh_seconds: How long a probe result is reused.

        """
        self._probe: Callable[[], frozenset[str]] = probe
        self._clock: Callable[[], float] = clock
        self._refresh_seconds: float = refresh_seconds
        self._known: frozenset[str] = frozenset()
        self._checked: float | None = None

    def current(self) -> frozenset[str]:
        """Return the public addresses, probing again when they are stale.

        This performs blocking network I/O when it probes, so async callers
        run it in a worker thread. A failed probe keeps the last known set
        and is not retried until the interval passes.

        Returns:
            The most recently learned public addresses.

        """
        now: float = self._clock()
        if self._checked is None or now - self._checked >= (
            self._refresh_seconds
        ):
            self._checked = now
            self._known = self._probe() or self._known
        return self._known


def request_public_address(
    *,
    headers: Mapping[str, str],
    direct_address: str,
) -> str | None:
    """Read the original client address supplied by the HTTPS tunnel.

    Args:
        headers: Incoming HTTP headers.
        direct_address: Immediate TCP peer, used without proxy headers.

    Returns:
        Canonical globally routable client address when available.

    """
    forwarded: str = headers.get(Constants.forwarded_header, "")
    candidate: str = (
        forwarded.split(sep=",", maxsplit=1)[0].strip()
        or headers.get(Constants.real_ip_header, "").strip()
        or direct_address
    )
    return _canonical(value=candidate)


def _canonical(*, value: str) -> str | None:
    """Validate and normalize one globally routable address.

    Args:
        value: Candidate IP address text.

    Returns:
        Canonical address text when globally routable, otherwise ``None``.

    """
    try:
        address: IPv4Address | IPv6Address = ip_address(address=value)
    except ValueError:
        return None
    return str(object=address) if address.is_global else None
