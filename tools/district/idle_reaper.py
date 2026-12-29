# Copyright (c) 2026 Project contributors.
"""Close District sessions only after verified unattended inactivity."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from .resources import ResourceCollector, ResourceSnapshot

if TYPE_CHECKING:
    from collections.abc import Callable

    from .core import District
    from .idle_policy import IdlePolicy
    from .models import SessionEntry
    from .monitoring import SessionSnapshot
    from .storage import DistrictDatabase


class IdleReaper:
    """Track process/output changes and close eligible idle sessions."""

    def __init__(
        self,
        *,
        service: District,
        database: DistrictDatabase,
        policy: IdlePolicy,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        """Initialize deterministic cleanup dependencies.

        Args:
            service: District service used to kill idle sessions.
            database: Storage holding observer leases.
            policy: Idle-cleanup policy to enforce.
            clock: Time source; defaults to UTC wall clock.

        """
        self._service: District = service
        self._database: DistrictDatabase = database
        self._policy: IdlePolicy = policy
        self._clock: Callable[[], datetime] = clock or (
            lambda: datetime.now(tz=UTC)
        )
        self._fingerprints: dict[str, tuple[tuple[int, int, str], ...]] = {}
        self._quiet_since: dict[str, datetime] = {}
        self._outputs: dict[str, str] = {}

    def configure(self, *, policy: IdlePolicy) -> None:
        """Replace the effective policy without restarting the daemon.

        Args:
            policy: New idle-cleanup policy to enforce.

        """
        self._policy = policy

    def inspect(
        self,
        *,
        entry: SessionEntry,
        snapshot: SessionSnapshot,
    ) -> bool:
        """Inspect one sample and kill it through District when eligible.

        Args:
            entry: Session being inspected.
            snapshot: Latest monitoring snapshot for the session.

        Returns:
            Whether the session was closed as idle.

        """
        if not self._policy.enabled or snapshot.state == "DEAD":
            return False
        now: datetime = self._clock()
        resources: ResourceSnapshot = ResourceCollector.collect(entry=entry)
        fingerprint: tuple[tuple[int, int, str], ...] = tuple(
            (process.pid, process.parent_pid, process.command)
            for process in resources.processes
        )
        if entry.uuid not in self._fingerprints:
            self._fingerprints[entry.uuid] = fingerprint
            self._outputs[entry.uuid] = snapshot.output
            self._quiet_since[entry.uuid] = now
            return False
        changed: bool = (
            self._fingerprints[entry.uuid] != fingerprint
            or self._outputs[entry.uuid] != snapshot.output
            or snapshot.state not in {"IDLE", "ACTIVE"}
            or bool(snapshot.current_command)
        )
        self._fingerprints[entry.uuid] = fingerprint
        self._outputs[entry.uuid] = snapshot.output
        quiet: datetime = self._quiet_since[entry.uuid]
        if changed:
            self._quiet_since[entry.uuid] = now
            return False
        observers: int = self._database.observer_count(
            session_id=entry.id,
            lease_seconds=self._policy.observer_lease_seconds,
            now=now,
        )
        if observers > 0:
            self._quiet_since[entry.uuid] = now
            return False
        if (now - quiet).total_seconds() < self._policy.timeout_seconds:
            return False
        self._service.kill(session_id=entry.id)
        self.forget(session_uuid=entry.uuid)
        return True

    def forget(self, *, session_uuid: str) -> None:
        """Forget ephemeral state after one session ends.

        Args:
            session_uuid: Session whose tracked state is dropped.

        """
        _ = self._fingerprints.pop(session_uuid, None)
        _ = self._outputs.pop(session_uuid, None)
        _ = self._quiet_since.pop(session_uuid, None)
