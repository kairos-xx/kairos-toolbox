# Copyright (c) 2026 Project contributors.
"""Single-owner process sensor sampler for District Activity."""

from __future__ import annotations

from dataclasses import dataclass, field
from threading import Lock
from typing import TYPE_CHECKING, Final, Protocol, final

from .activity_model import ProcessKey, ProcessSample
from .identity import ProcessIdentity
from .resources import ResourceCollector

if TYPE_CHECKING:
    from .activity_store import ActivityStore
    from .models import SessionEntry
    from .resources import ResourceSnapshot


@final
class Constants:
    """Group module-level constants.

    Attributes:
        sample_interval_ms: Grouped module constant.

    """

    sample_interval_ms: Final[int] = 2000


class SessionSource(Protocol):
    """Provide current District sessions to the sampler."""

    def list_entries(self) -> tuple[SessionEntry, ...]:
        """Return current sessions.

        Returns:
            Session entries currently known to the source.

        """
        ...


@dataclass(slots=True, kw_only=True)
class ActivitySampler:
    """Collect all District process sensors once per server tick.

    Attributes:
        source: Provider of current District sessions.
        store: Durable store receiving sample batches.

    """

    source: SessionSource
    store: ActivityStore
    _lock: Lock = field(default_factory=Lock)
    _last_ms: int = 0

    def sample(self) -> int:
        """Collect and persist one batch, skipping overlapping calls.

        Returns:
            Number of process samples written.

        """
        if not self._lock.acquire(blocking=False):
            return 0
        try:
            now_ms: int = self.store.now_ms()
            if now_ms - self._last_ms < Constants.sample_interval_ms:
                return 0
            rows: list[ProcessSample] = []
            for entry in self.source.list_entries():
                snapshot: ResourceSnapshot = ResourceCollector.collect(
                    entry=entry,
                )
                for process in snapshot.processes:
                    try:
                        process_stamp: str = ProcessIdentity.capture(
                            pid=process.pid,
                        ).started_token
                    except OSError:
                        process_stamp = "unavailable"
                    rows.append(
                        ProcessSample(
                            key=ProcessKey(
                                session_uuid=entry.uuid or entry.id,
                                pid=process.pid,
                                started_token=process_stamp,
                            ),
                            session_id=entry.id,
                            parent_pid=process.parent_pid,
                            name=process.name,
                            command=process.command,
                            t_ms=now_ms,
                            cpu_milli=round(number=process.cpu_percent * 10),
                            rss_bytes=process.rss_bytes,
                            vms_bytes=process.vms_bytes,
                            read_bytes=process.read_bytes,
                            write_bytes=process.write_bytes,
                            connections=process.connections,
                            listening_ports=process.listening_ports,
                        ),
                    )
            self.store.write(samples=tuple(rows))
            self._last_ms = now_ms
            return len(rows)
        finally:
            self._lock.release()
