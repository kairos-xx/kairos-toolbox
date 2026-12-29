# Copyright (c) 2026 Project contributors.
"""Tests for durable District Activity sensor data."""

from __future__ import annotations

from base64 import b64decode
from sqlite3 import Connection, connect
from typing import TYPE_CHECKING, Final, final

from tools.district.activity_io import ActivityIoRecorder
from tools.district.activity_model import (
    ActivityMetric,
    ActivityQuery,
    ProcessKey,
    ProcessSample,
)
from tools.district.activity_store import ActivityStore

from .helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path
type TreeRows = tuple[dict[str, str | int | list[str] | list[int]], ...]
type SeriesPoints = tuple[dict[str, int], ...]
type IoRows = tuple[dict[str, str | int], ...]


@final
class Constants:
    """Group module-level constants.

    Attributes:
        max_points: Grouped module constant.
        rss_bytes: Grouped module constant.

    """

    max_points: Final[int] = 3
    rss_bytes: Final[int] = 4096


def sample(
    *,
    t_ms: int,
    pid: int = 42,
    process_stamp: str = "100",
) -> ProcessSample:
    """Build one representative process sample.

    Args:
        t_ms: Observation timestamp in milliseconds.
        pid: Process identifier for the sample key.
        process_stamp: Start-time token for the sample key.

    Returns:
        Populated process sample for storage tests.

    """
    return ProcessSample(
        key=ProcessKey(
            session_uuid="session-uuid",
            pid=pid,
            started_token=process_stamp,
        ),
        session_id="e53cf5",
        parent_pid=1,
        name="python",
        command="python worker.py",
        t_ms=t_ms,
        cpu_milli=125,
        rss_bytes=Constants.rss_bytes,
        vms_bytes=8192,
        read_bytes=10,
        write_bytes=20,
        connections=("127.0.0.1:9002",),
        listening_ports=(9002,),
    )


def test_activity_store_preserves_pid_reuse(tmp_path: Path) -> None:
    """A reused PID remains two independently addressable processes.

    Args:
        tmp_path: Isolated temporary directory for the store database.

    """
    store: ActivityStore = ActivityStore(path=tmp_path / "activity.db")
    store.write(
        samples=(
            sample(t_ms=1000, process_stamp="100"),
            sample(t_ms=2000, process_stamp="200"),
        ),
    )
    rows: TreeRows = store.tree(query=ActivityQuery(from_ms=0, to_ms=3000))
    expect(
        actual={str(object=row["key"]) for row in rows},
        expected={"session-uuid:42:100", "session-uuid:42:200"},
    )


def test_activity_store_returns_bounded_series(tmp_path: Path) -> None:
    """Series queries bucket samples without losing their peak.

    Args:
        tmp_path: Isolated temporary directory for the store database.

    """
    store: ActivityStore = ActivityStore(path=tmp_path / "activity.db")
    store.write(
        samples=tuple(sample(t_ms=t_ms) for t_ms in range(1000, 11000, 1000)),
    )
    points: SeriesPoints = store.series(
        key="session-uuid:42:100",
        metric=ActivityMetric.memory,
        query=ActivityQuery(
            from_ms=0,
            to_ms=12000,
            max_points=Constants.max_points,
        ),
    )
    check(
        condition=len(points) <= Constants.max_points,
        reason="series exceeds its requested bound",
    )
    expect(
        actual=max(point["max"] for point in points),
        expected=Constants.rss_bytes,
    )


def test_activity_io_preserves_ansi_and_redacts_secrets(
    tmp_path: Path,
) -> None:
    """Timestamped output keeps SGR styling without storing a token.

    Args:
        tmp_path: Isolated temporary directory for the store database.

    """
    path: Path = tmp_path / "activity.db"
    database: Connection = connect(database=path)
    _ = database.execute(
        "CREATE TABLE commands(command_id TEXT PRIMARY KEY,session_id TEXT)",
    )
    _ = database.execute(
        "INSERT INTO commands(command_id,session_id) VALUES(?,?)",
        ("command-1", "e53cf5"),
    )
    ActivityIoRecorder.ensure_schema(database=database)
    ActivityIoRecorder.record(
        database=database,
        command_id="command-1",
        finished_at="2026-10-26T09:00:00+00:00",
        output="\x1b[32mready\x1b[0m TOKEN=secret-value",
    )
    database.commit()
    database.close()
    rows: IoRows = ActivityStore(path=path).io(
        session_id="e53cf5",
        query=ActivityQuery(from_ms=0, to_ms=2000000000000),
        after=0,
        limit=10,
    )
    encoded: str = str(object=rows[0]["data"])
    decoded: str = b64decode(s=encoded).decode()
    check(condition="secret-value" not in decoded, reason="secret retained")
    check(condition="\x1b[32mready\x1b[0m" in decoded, reason="ANSI removed")
