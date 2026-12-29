# Copyright (c) 2026 MultiTunnel contributors.
"""Declarative logical-service endpoints.

Declarative logical-service endpoints and explicit Cloudflare DNS
failover.
"""

from __future__ import annotations

from dataclasses import dataclass
from re import fullmatch
from sqlite3 import connect
from typing import TYPE_CHECKING, Final, cast, final
from urllib.parse import SplitResult, urlsplit

if TYPE_CHECKING:
    from pathlib import Path

    from httpx import AsyncClient, Response


@final
class Constants:
    """Failover safety limits.

    Attributes:
        max_priority: Highest numerical endpoint priority.
        min_dns_ttl: Minimum controlled DNS cache lifetime.

    """

    max_priority: Final[int] = 1000
    min_dns_ttl: Final[int] = 120


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Endpoint:
    """One health-ranked public endpoint for a logical service.

    Attributes:
        service: Stable logical service identifier.
        machine: Hosting machine identifier.
        url: HTTPS public origin.
        priority: Lower values are preferred.
        healthy: Last reported health.

    """

    service: str
    machine: str
    url: str
    priority: int = 100
    healthy: bool = False

    def __post_init__(self) -> None:
        """Reject invalid or credential-bearing public URLs.

        Raises:
            ValueError: Invalid URL or priority.

        """
        parts: SplitResult = urlsplit(url=self.url)
        if (
            not self.service
            or not self.machine
            or not 0 <= self.priority <= Constants.max_priority
            or parts.scheme != "https"
            or not parts.hostname
            or parts.username
            or parts.password
            or parts.path not in {"", "/"}
            or parts.query
            or parts.fragment
        ):
            msg: str = "Invalid logical service endpoint"
            raise ValueError(msg)


@final
class Registry:
    """Persist stable logical identities across tunnel changes.

    Persist idempotent logical identities independently of tunnel
    provider.
    """

    def __init__(self, *, path: Path) -> None:
        """Initialize the persistent service index.

        Args:
            path: Protected SQLite registry location.

        """
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path: Path = path
        with connect(database=path, timeout=10) as db:
            _ = db.execute("""CREATE TABLE IF NOT EXISTS endpoints (
                service TEXT NOT NULL, machine TEXT NOT NULL,
                url TEXT NOT NULL,
                priority INTEGER NOT NULL, healthy INTEGER NOT NULL,
                PRIMARY KEY(service, machine, url))""")
        path.chmod(mode=0o600)

    def reconcile(
        self,
        *,
        service: str,
        endpoints: tuple[Endpoint, ...],
    ) -> None:
        """Atomically replace a logical service's endpoint set.

        Args:
            service: Stable logical service ID.
            endpoints: Complete desired endpoint set.

        Raises:
            ValueError: Supplied endpoints do not share logical identity.

        """
        if not service or any(entry.service != service for entry in endpoints):
            msg: str = (
                "Endpoint reconciliation requires matching service identities"
            )
            raise ValueError(msg)
        with connect(database=self.path, timeout=10) as db:
            _ = db.execute("BEGIN IMMEDIATE")
            _ = db.execute("DELETE FROM endpoints WHERE service=?", (service,))
            _ = db.executemany(
                "INSERT INTO endpoints VALUES (?, ?, ?, ?, ?)",
                [
                    (
                        item.service,
                        item.machine,
                        item.url,
                        item.priority,
                        int(item.healthy),
                    )
                    for item in endpoints
                ],
            )

    def routes(
        self,
        *,
        service: str,
        healthy_only: bool = False,
    ) -> tuple[Endpoint, ...]:
        """Return ordered routes with a deterministic stable tie break.

        Args:
            service: Logical service identifier.
            healthy_only: Exclude endpoints without a positive health report.

        Returns:
            Ordered endpoint list.

        """
        with connect(database=self.path, timeout=10) as db:
            rows: list[tuple[str, str, str, int, int]] = db.execute(
                """SELECT service, machine, url, priority, healthy
                    FROM endpoints
                    WHERE service=? AND (?=0 OR healthy=1)
                    ORDER BY healthy DESC, priority ASC,
                    machine ASC, url ASC""",
                (service, int(healthy_only)),
            ).fetchall()
        return tuple(
            Endpoint(
                service=name,
                machine=machine,
                url=url,
                priority=priority,
                healthy=bool(healthy),
            )
            for name, machine, url, priority, healthy in rows
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class DnsZone:
    """User-controlled Cloudflare DNS hostname and zone identity.

    Attributes:
        zone_id: Cloudflare DNS zone ID.
        hostname: Fully qualified owned hostname.

    """

    zone_id: str
    hostname: str


async def update_cloudflare_cname(
    *,
    client: AsyncClient,
    api_token: str,
    zone: DnsZone,
    target: str,
    dry_run: bool = True,
) -> dict[str, str]:
    """Switch a user-controlled DNS CNAME with explicit ownership validation.

    Args:
        client: TLS-verifying authenticated outbound HTTP transport.
        api_token: API token with permission to manage the specified zone.
        zone: User-owned Cloudflare DNS zone and hostname.
        target: Target hostname, not a URL.
        dry_run: Report the change without modifying DNS by default.

    Returns:
        Planned or applied DNS modification.

    Raises:
        ValueError: Invalid DNS names or DNS ownership mismatch.
        RuntimeError: Cloudflare rejected the operation.

    """
    zone_id: str = zone.zone_id
    hostname: str = zone.hostname
    valid_name: str = r"(?=.{1,253}$)[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+"
    if (
        fullmatch(pattern=r"[a-z0-9]{32}", string=zone_id) is None
        or fullmatch(pattern=valid_name, string=hostname) is None
        or fullmatch(pattern=valid_name, string=target) is None
        or hostname == target
        or not api_token
    ):
        msg: str = "Invalid zone, hostname, target, or credential"
        raise ValueError(msg)
    headers: dict[str, str] = {"Authorization": f"Bearer {api_token}"}
    base: str = f"https://api.cloudflare.com/client/v4/zones/{zone_id}"
    zone_response: Response = await client.get(url=base, headers=headers)
    _ = zone_response.raise_for_status()
    zone_data: dict[str, dict[str, str]] = cast(
        typ="dict[str, dict[str, str]]",
        val=zone_response.json(),
    )
    zone_name: str = zone_data["result"]["name"]
    if hostname != zone_name and not hostname.endswith(f".{zone_name}"):
        msg = "Hostname does not belong to the selected Cloudflare zone"
        raise ValueError(msg)
    listing: Response = await client.get(
        url=f"{base}/dns_records",
        params={"type": "CNAME", "name": hostname},
        headers=headers,
    )
    _ = listing.raise_for_status()
    response_data: dict[str, list[dict[str, str]]] = cast(
        typ="dict[str, list[dict[str, str]]]",
        val=listing.json(),
    )
    records: list[dict[str, str]] = response_data["result"]
    if (
        len(records) != 1
        or records[0]["type"] != "CNAME"
        or records[0]["name"] != hostname
    ):
        msg = "Failover requires exactly one preexisting owned CNAME record"
        raise ValueError(msg)
    outcome: dict[str, str] = {
        "hostname": hostname,
        "previous": str(object=records[0]["content"]),
        "target": target,
    }
    if dry_run:
        return outcome
    result: Response = await client.patch(
        url=f"{base}/dns_records/{records[0]['id']}",
        headers=headers,
        json={
            "type": "CNAME",
            "name": hostname,
            "content": target,
            "ttl": Constants.min_dns_ttl,
            "proxied": False,
        },
    )
    _ = result.raise_for_status()
    result_data: dict[str, bool] = cast(
        typ="dict[str, bool]",
        val=result.json(),
    )
    if result_data.get("success") is not True:
        msg = "DNS provider rejected the update"
        raise RuntimeError(msg)
    return outcome
