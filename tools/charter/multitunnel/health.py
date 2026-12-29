# Copyright (c) 2026 MultiTunnel contributors.
"""Independent upstream, local gateway and public HTTPS probes."""

from __future__ import annotations

from dataclasses import dataclass
from time import monotonic, time
from typing import TYPE_CHECKING, Final, final

from httpx import AsyncClient, HTTPError, Response, Timeout

if TYPE_CHECKING:
    from tools.charter.multitunnel.config import Service


@final
class Constants:
    """HTTP status boundaries.

    Attributes:
        server_error_status: Lowest HTTP server error status.

    """

    server_error_status: Final[int] = 500


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Probe:
    """Measured service availability.

    Attributes:
        name: Probed endpoint classification.
        url: Requested URL.
        healthy: Whether HTTP or TCP returned a response.
        status: HTTP status or zero on connection failure.
        duration_ms: Request duration.
        timestamp: UTC Unix timestamp.

    """

    name: str
    url: str
    healthy: bool
    status: int
    duration_ms: float
    timestamp: float


async def probe(
    *,
    name: str,
    url: str,
    deadline_seconds: float = 3.0,
) -> Probe:
    """Probe one URL without redirects.

    Probe one URL without redirects, ambient proxies or disabled TLS
    verification.

    Args:
        name: Identifying label.
        url: Explicit full URL.
        deadline_seconds: Maximum connection and read duration.

    Returns:
        Measured endpoint status.

    """
    start: float = monotonic()
    status: int = 0
    try:
        async with AsyncClient(
            timeout=Timeout(timeout=deadline_seconds),
            follow_redirects=False,
            trust_env=False,
        ) as client:
            response: Response = await client.get(
                url=url,
                headers={"User-Agent": "MultiTunnel-health/1"},
            )
            status = response.status_code
    except (HTTPError, OSError, TimeoutError):
        pass
    return Probe(
        name=name,
        url=url,
        healthy=status != 0 and status < Constants.server_error_status,
        status=status,
        duration_ms=round(number=(monotonic() - start) * 1000, ndigits=2),
        timestamp=time(),
    )


async def probe_service(
    *,
    service: Service,
    public: bool = False,
) -> tuple[Probe, ...]:
    """Measure upstream and gateway, optionally also the public route.

    Args:
        service: Configured service.
        public: Whether to make an outbound public HTTPS request.

    Returns:
        Ordered endpoint measurements.

    """
    urls: list[tuple[str, str]] = [
        ("upstream", f"http://127.0.0.1:{service.upstream_port}/"),
        ("gateway", f"http://127.0.0.1:{service.gateway_port}/_auth/status"),
    ]
    if public:
        urls.append(("public", f"{service.public_url}/_auth/status"))
    return tuple([await probe(name=name, url=url) for name, url in urls])
