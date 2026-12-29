# Copyright (c) 2026 Project contributors.
"""Persistent, bounded storage for District Activity sensor samples."""

from __future__ import annotations

from contextlib import closing
from json import dumps, loads
from sqlite3 import Connection, connect
from time import time_ns
from typing import TYPE_CHECKING, Final, cast, final

from .activity_model import ActivityMetric, ActivityQuery, ProcessSample

if TYPE_CHECKING:
    from pathlib import Path
type ActivityRow = tuple[
    str,
    str,
    int,
    str,
    int,
    str,
    str,
    int,
    int,
    int,
    int,
    int,
    int,
    str,
    str,
    str,
]
type SeriesRow = tuple[int, int]
type IoRow = tuple[int, int, int, str, str]


class ActivityRetention:
    """Activity retention and query bounds.

    Attributes:
        sample_ms: How long one sample tier covers in milliseconds.
        history_ms: Total retained history in milliseconds.
        max_points: Maximum data points returned per query.

    """

    sample_ms: Final[int] = 3600000
    history_ms: Final[int] = 604800000
    max_points: Final[int] = 2000


@final
class Constants:
    """Group module-level constants.

    Attributes:
        series_queries: Grouped module constant.

    """

    series_queries: Final[dict[ActivityMetric, str]] = {
        ActivityMetric.cpu: (
            "SELECT (t_ms / ?) * ?,MAX(cpu_milli) FROM "
            "activity_sample WHERE process_key=? AND t_ms "
            "BETWEEN ? AND ? GROUP BY t_ms / ? ORDER BY t"
            "_ms"
        ),
        ActivityMetric.memory: (
            "SELECT (t_ms / ?) * ?,MAX(rss_bytes) FROM "
            "activity_sample WHERE process_key=? AND t"
            "_ms BETWEEN ? AND ? GROUP BY t_ms / ? "
            "ORDER BY t_ms"
        ),
        ActivityMetric.disk: (
            "SELECT (t_ms / ?) * ?,MAX(read_bytes + write"
            "_bytes) FROM activity_sample WHERE process"
            "_key=? AND t_ms BETWEEN ? AND ? GROUP BY t"
            "_ms / ? ORDER BY t_ms"
        ),
        ActivityMetric.network: (
            "SELECT (t_ms / ?) * ?,0 FROM activity"
            "_sample WHERE process_key=? AND t_ms "
            "BETWEEN ? AND ? GROUP BY t_ms / ? ORDER "
            "BY t_ms"
        ),
    }


class ActivityStore:
    """Store process samples in the canonical District SQLite database."""

    def __init__(self, *, path: Path) -> None:
        """Initialize Activity tables in an existing District database.

        Args:
            path: Path to the canonical District SQLite database.

        """
        self._path: Path = path
        self._create_schema()

    @staticmethod
    def now_ms() -> int:
        """Return UTC epoch milliseconds.

        Returns:
            Current Unix epoch time in milliseconds.

        """
        return time_ns() // 1000000

    def write(self, *, samples: tuple[ProcessSample, ...]) -> None:
        """Persist one non-overlapping sample batch transactionally.

        Args:
            samples: Batch of process samples to insert.

        """
        if not samples:
            return
        with closing(thing=self._connection()) as database, database:
            _ = database.executemany(
                (
                    "INSERT OR REPLACE INTO activity_sample(process"
                    "_key,session_uuid,session_id,pid,started_token,parent"
                    "_pid,name,command,t_ms,cpu_milli,rss_bytes,vms_bytes,read"
                    "_bytes,write_bytes,connections,ports,state) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
                ),
                (
                    (
                        sample.key.value,
                        sample.key.session_uuid,
                        sample.session_id,
                        sample.key.pid,
                        sample.key.started_token,
                        sample.parent_pid,
                        sample.name,
                        sample.command,
                        sample.t_ms,
                        sample.cpu_milli,
                        sample.rss_bytes,
                        sample.vms_bytes,
                        sample.read_bytes,
                        sample.write_bytes,
                        dumps(obj=sample.connections, separators=(",", ":")),
                        dumps(
                            obj=sample.listening_ports,
                            separators=(",", ":"),
                        ),
                        sample.state.value,
                    )
                    for sample in samples
                ),
            )
            cutoff: int = samples[0].t_ms - ActivityRetention.history_ms
            _ = database.execute(
                "DELETE FROM activity_sample WHERE t_ms < ?",
                (cutoff,),
            )

    def tree(
        self,
        *,
        query: ActivityQuery,
        text: str = "",
    ) -> tuple[dict[str, str | int | list[str] | list[int]], ...]:
        """Return the newest observation for every process in a window.

        Args:
            query: Bounded history window to inspect.
            text: Optional case-insensitive name/command filter.

        Returns:
            Serialized rows, one per process, newest first per key.

        """
        pattern: str = f"%{text.strip()}%"
        with closing(thing=self._connection()) as database, database:
            rows: list[ActivityRow] = cast(
                typ="list[ActivityRow]",
                val=database.execute(
                    (
                        "SELECT a.process_key,a.session_id,a.pid,a.started"
                        "_token,a.parent_pid,a.name,a.command,a.t_ms,a.cpu"
                        "_milli,a.rss_bytes,a.vms_bytes,a.read_bytes,a.write"
                        "_bytes,a.connections,a.ports,a.state FROM activity"
                        "_sample a JOIN (SELECT process_key,MAX(t_ms) newest "
                        "FROM activity_sample WHERE t_ms BETWEEN ? AND ? "
                        "GROUP "
                        "BY process_key) n ON a.process_key=n.process_key AND "
                        "a.t_ms=n.newest WHERE (?='' OR a.name LIKE ? OR "
                        "a.command LIKE ?) ORDER BY a.session_id,a.parent"
                        "_pid,a.pid"
                    ),
                    (
                        query.from_ms,
                        query.to_ms,
                        text.strip(),
                        pattern,
                        pattern,
                    ),
                ).fetchall(),
            )
        return tuple(self._tree_row(row=row) for row in rows)

    def series(
        self,
        *,
        key: str,
        metric: ActivityMetric,
        query: ActivityQuery,
    ) -> tuple[dict[str, int], ...]:
        """Return bounded min/max buckets for one process metric.

        Args:
            key: Process key whose series is requested.
            metric: Metric to aggregate per bucket.
            query: Bounded history window and point budget.

        Returns:
            Time-bucketed min/max points for the metric.

        """
        width: int = max(
            1,
            (query.to_ms - query.from_ms) // max(1, query.max_points),
        )
        with closing(thing=self._connection()) as database, database:
            rows: list[SeriesRow] = cast(
                typ="list[SeriesRow]",
                val=database.execute(
                    Constants.series_queries[metric],
                    (width, width, key, query.from_ms, query.to_ms, width),
                ).fetchall(),
            )
        return tuple(
            {"t": row[0], "min": row[1], "max": row[1]} for row in rows
        )

    def io(
        self,
        *,
        session_id: str,
        query: ActivityQuery,
        after: int,
        limit: int,
    ) -> tuple[dict[str, str | int], ...]:
        """Return bounded timestamped shell-I/O chunks.

        Args:
            session_id: Owning session whose output is requested.
            query: Bounded history window to inspect.
            after: Sequence cursor; only later rows are returned.
            limit: Maximum number of rows to return.

        Returns:
            Timestamped output rows ordered by sequence.

        """
        with closing(thing=self._connection()) as database, database:
            rows: list[IoRow] = cast(
                typ="list[IoRow]",
                val=database.execute(
                    "SELECT seq,t_ms,pid,stream,data FROM activity_io "
                    "WHERE session_id=? AND t_ms BETWEEN ? AND ? AND seq>? "
                    "ORDER BY seq LIMIT ?",
                    (session_id, query.from_ms, query.to_ms, after, limit),
                ).fetchall(),
            )
        return tuple(
            {
                "seq": row[0],
                "t": row[1],
                "pid": row[2],
                "stream": row[3],
                "data": row[4],
            }
            for row in rows
        )

    @staticmethod
    def _tree_row(
        *,
        row: ActivityRow,
    ) -> dict[str, str | int | list[str] | list[int]]:
        """Serialize one trusted database row.

        Args:
            row: Raw ``activity_sample`` row to serialize.

        Returns:
            JSON-ready process observation mapping.

        """
        return {
            "key": row[0],
            "sessionId": row[1],
            "pid": row[2],
            "startedToken": row[3],
            "parentPid": row[4],
            "name": row[5],
            "command": row[6],
            "t": row[7],
            "cpuMilli": row[8],
            "rssBytes": row[9],
            "vmsBytes": row[10],
            "readBytes": row[11],
            "writeBytes": row[12],
            "connections": cast(typ="list[str]", val=loads(s=row[13])),
            "ports": cast(typ="list[int]", val=loads(s=row[14])),
            "state": row[15],
        }

    def _connection(self) -> Connection:
        """Open one short-lived WAL connection.

        Returns:
            Fresh SQLite connection with WAL and busy timeout enabled.

        """
        database: Connection = connect(database=self._path, timeout=10.0)
        _ = database.execute("PRAGMA journal_mode=WAL")
        _ = database.execute("PRAGMA busy_timeout=10000")
        return database

    def _create_schema(self) -> None:
        """Create idempotent Activity tables and indexes."""
        with closing(thing=self._connection()) as database, database:
            _ = database.execute(
                "CREATE TABLE IF NOT EXISTS activity_sample("
                "process_key TEXT NOT NULL,session_uuid TEXT NOT NULL,"
                "session_id TEXT NOT NULL,pid INTEGER NOT NULL,"
                "started_token TEXT NOT NULL,parent_pid INTEGER NOT NULL,"
                "name TEXT NOT NULL,command TEXT NOT NULL,"
                "t_ms INTEGER NOT NULL,cpu_milli INTEGER NOT NULL,"
                "rss_bytes INTEGER NOT NULL,vms_bytes INTEGER NOT NULL,"
                "read_bytes INTEGER NOT NULL,write_bytes INTEGER NOT NULL,"
                "connections TEXT NOT NULL,ports TEXT NOT NULL,"
                "state TEXT NOT NULL,PRIMARY KEY(process_key,t_ms))",
            )
            _ = database.execute(
                "CREATE INDEX IF NOT EXISTS activity_sample_time_idx "
                "ON activity_sample(t_ms)",
            )
            _ = database.execute(
                "CREATE INDEX IF NOT EXISTS activity_sample_session_idx "
                "ON activity_sample(session_id,t_ms)",
            )
