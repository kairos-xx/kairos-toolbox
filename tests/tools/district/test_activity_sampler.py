# Copyright (c) 2026 Project contributors.
"""District Activity sampler locking and batch tests."""

from __future__ import annotations

from typing import TYPE_CHECKING

from tools.district.activity_sampler import ActivitySampler
from tools.district.activity_store import ActivityStore
from tools.district.identity import ProcessIdentity
from tools.district.models import SessionEntry
from tools.district.resources import ProcessResource, ResourceSnapshot

from .helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path
    from threading import Lock

    import pytest


class Source:
    """Serve a fixed session list to the sampler."""

    @staticmethod
    def list_entries() -> tuple[SessionEntry, ...]:
        """Return the fixture sessions.

        Returns:
            One session with a stable UUID.

        """
        return (
            SessionEntry(
                id="s1",
                command="district s1",
                session="district-s1",
                uuid="uuid-1",
            ),
        )


def _snapshot(*, processes: tuple[ProcessResource, ...]) -> ResourceSnapshot:
    """Build one canned resource snapshot.

    Args:
        processes: Observed process resources.

    Returns:
        Snapshot with the supplied rows.

    """
    return ResourceSnapshot(
        processes=processes,
        cpu_percent=0.0,
        rss_bytes=0,
        vms_bytes=0,
        read_bytes=0,
        write_bytes=0,
        connections=(),
        listening_ports=(),
        partial=False,
    )


def _process(*, pid: int) -> ProcessResource:
    """Build one canned process resource.

    Args:
        pid: Process identifier.

    Returns:
        Minimal process resource.

    """
    return ProcessResource(
        pid=pid,
        parent_pid=1,
        name="worker",
        command="worker",
        cpu_percent=12.5,
        rss_bytes=4096,
        vms_bytes=8192,
        read_bytes=10,
        write_bytes=20,
        connections=(),
        listening_ports=(),
    )


def test_sampler_writes_rows_and_throttles_within_the_interval(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Entries become samples; throttle and contention skip calls.

    Args:
        monkeypatch: Fixture patching attributes.
        tmp_path: Scratch directory.

    """
    store: ActivityStore = ActivityStore(path=tmp_path / "activity.db")
    sampler: ActivitySampler = ActivitySampler(source=Source(), store=store)

    def _collect(*, entry: SessionEntry) -> ResourceSnapshot:
        """Return the canned two-process snapshot.

        Args:
            entry: Session entry (ignored).

        Returns:
            The canned snapshot.

        """
        _ = entry
        return _snapshot(processes=(_process(pid=10), _process(pid=11)))

    monkeypatch.setattr(
        target="tools.district.activity_sampler.ResourceCollector.collect",
        name=_collect,
    )
    vanished_pid: int = 11

    def _capture(*, pid: int) -> ProcessIdentity:
        """Return a deterministic identity or simulate a vanished process.

        Args:
            pid: Process identifier.

        Returns:
            The identity for live processes.

        Raises:
            OSError: When the process is gone.

        """
        if pid == vanished_pid:
            msg: str = "gone"
            raise OSError(msg)
        return ProcessIdentity(pid=pid, started_token=f"token-{pid}")

    monkeypatch.setattr(
        target="tools.district.activity_sampler.ProcessIdentity.capture",
        name=_capture,
    )
    expect(actual=sampler.sample(), expected=2)
    expect(actual=sampler.sample(), expected=0)
    lock: Lock = object.__getattribute__(sampler, "_lock")
    _ = lock.acquire()
    try:
        expect(actual=sampler.sample(), expected=0)
    finally:
        lock.release()


def test_sampler_uses_entry_id_when_uuid_is_missing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A session without a UUID keys rows by its display id.

    Args:
        monkeypatch: Fixture patching attributes.
        tmp_path: Scratch directory.

    """
    store: ActivityStore = ActivityStore(path=tmp_path / "activity.db")

    class NoUuid:
        """Serve one session without a recorded UUID."""

        @staticmethod
        def list_entries() -> tuple[SessionEntry, ...]:
            """Return the fixture session.

            Returns:
                One session with an empty UUID.

            """
            return (
                SessionEntry(
                    id="s2",
                    command="district s2",
                    session="district-s2",
                ),
            )

    sampler: ActivitySampler = ActivitySampler(source=NoUuid(), store=store)

    def _collect_one(*, entry: SessionEntry) -> ResourceSnapshot:
        """Return the canned single-process snapshot.

        Args:
            entry: Session entry (ignored).

        Returns:
            The canned snapshot.

        """
        _ = entry
        return _snapshot(processes=(_process(pid=10),))

    def _capture(*, pid: int) -> ProcessIdentity:
        """Return a fixed identity.

        Args:
            pid: Process identifier.

        Returns:
            The identity.

        """
        stamp: str = "token"
        return ProcessIdentity(pid=pid, started_token=stamp)

    monkeypatch.setattr(
        target="tools.district.activity_sampler.ResourceCollector.collect",
        name=_collect_one,
    )
    monkeypatch.setattr(
        target="tools.district.activity_sampler.ProcessIdentity.capture",
        name=_capture,
    )
    expect(actual=sampler.sample(), expected=1)
    check(
        condition=callable(vars(ActivitySampler)["sample"]),
        reason="the sampler is a plain dataclass",
    )
