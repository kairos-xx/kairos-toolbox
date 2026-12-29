# Copyright (c) 2026 MultiTunnel contributors.
"""Health-hysteresis Cloudflare CNAME failover.

Health-hysteresis Cloudflare CNAME failover for user-controlled DNS
names.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, final
from urllib.parse import urlsplit

from tools.charter.multitunnel.registry import (
    DnsZone,
    Endpoint,
    Registry,
    update_cloudflare_cname,
)

if TYPE_CHECKING:
    from httpx import AsyncClient


@final
class Constants:
    """DNS failover safeguards.

    Attributes:
        minimum_cooldown: Shortest permitted interval between DNS
            mutations.
        minimum_observations: Required consecutive observations before
            switching.

    """

    minimum_cooldown: Final[float] = 180.0
    minimum_observations: Final[int] = 3


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class FailoverPolicy:
    """Declarative DNS failover intent and credential reference.

    Attributes:
        service: Logical service identifier.
        hostname: Owned frontend DNS hostname.
        zone_id: User-owned Cloudflare zone ID.
        cooldown_seconds: Minimum seconds between switches.
        required_observations: Consecutive preferred target observations.

    """

    service: str
    hostname: str
    zone_id: str
    cooldown_seconds: float = 300.0
    required_observations: int = 3

    def __post_init__(self) -> None:
        """Reject DNS thrashing configuration.

        Raises:
            ValueError: Failover thresholds are unsafe.

        """
        if (
            not self.service
            or not self.hostname
            or not self.zone_id
            or self.cooldown_seconds < Constants.minimum_cooldown
            or self.required_observations < Constants.minimum_observations
        ):
            msg: str = "Invalid failover policy"
            raise ValueError(msg)


@final
class Failover:
    """Apply stable healthy endpoint selection.

    Apply stable healthy endpoint selection with operator-enabled DNS
    updates.
    """

    def __init__(self, *, registry: Registry, policy: FailoverPolicy) -> None:
        """Initialize per-service cooldown and observation counters.

        Args:
            registry: Trusted logical service inventory.
            policy: Immutable failover controls.

        """
        self.registry: Registry = registry
        self.policy: FailoverPolicy = policy
        self.last_switch: float = float("-inf")
        self.last_target: str = ""
        self.candidate: str = ""
        self.observations: int = 0

    def observe(self, *, now: float) -> str | None:
        """Choose a stable healthy hostname after sufficient observations.

        Args:
            now: Injected monotonic timestamp.

        Returns:
            Target DNS hostname to switch, or none.

        """
        candidates: tuple[Endpoint, ...] = self.registry.routes(
            service=self.policy.service,
            healthy_only=True,
        )
        if not candidates:
            self.observations = 0
            return None
        preferred: str = urlsplit(url=candidates[0].url).hostname or ""
        if preferred in {self.last_target, self.policy.hostname}:
            self.observations = 0
            return None
        if preferred != self.candidate:
            self.candidate = preferred
            self.observations = 0
        self.observations += 1
        return (
            preferred
            if self.observations >= self.policy.required_observations
            and now - self.last_switch >= self.policy.cooldown_seconds
            else None
        )

    async def reconcile(
        self,
        *,
        client: AsyncClient,
        token: str,
        now: float,
        apply: bool = False,
    ) -> dict[str, str] | None:
        """Dry-run or apply a stable verified DNS failover decision.

        Args:
            client: Trusted HTTPS Cloudflare API connection.
            token: Cloudflare DNS write credential.
            now: Injected monotonic timestamp.
            apply: Explicit permission to change remote DNS.

        Returns:
            Planned or applied update, or none if no switch is due.

        """
        target: str | None = self.observe(now=now)
        if target is None:
            return None
        outcome: dict[str, str] = await update_cloudflare_cname(
            client=client,
            api_token=token,
            zone=DnsZone(
                zone_id=self.policy.zone_id,
                hostname=self.policy.hostname,
            ),
            target=target,
            dry_run=not apply,
        )
        if apply:
            self.last_switch = now
            self.last_target = target
            self.observations = 0
        return outcome
