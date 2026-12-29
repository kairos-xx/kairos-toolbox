# Copyright (c) 2026 Project contributors.
"""Durable global monitor: every service access and machine telemetry.

Two tables back the monitor surface: ``accesses`` records each request,
tool call, socket session, webhook delivery and system event in arrival
order, and ``telemetry`` stores periodic host samples. Monotonic sequence
numbers double as cursors, so live tails and history reads never skip or
repeat rows. Secrets never reach this store: details are redacted by the
callers and credentials are never recorded.
"""

from __future__ import annotations

from json import JSONDecodeError, dumps, loads
from sqlite3 import Connection, Cursor, Row, connect
from threading import Lock
from time import time
from typing import TYPE_CHECKING, Final, cast, final

if TYPE_CHECKING:
    from mcp_shipyard.hosting.models import AccessEvent, JsonObject, JsonValue


@final
class Constants:
    """Fixed values of the monitor store.

    Attributes:
        schema: Tables and indexes created on first use.
        transports: Recorded transport labels.
        summary_window_ms: Telemetry window summarized by ``summary``.

    """

    schema: Final[str] = """
        CREATE TABLE IF NOT EXISTS accesses (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            t_ms INTEGER NOT NULL,
            principal TEXT NOT NULL,
            transport TEXT NOT NULL,
            action TEXT NOT NULL,
            run_id TEXT,
            detail TEXT NOT NULL,
            status TEXT NOT NULL,
            http_status INTEGER,
            latency_ms REAL NOT NULL,
            client TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS accesses_by_time ON accesses (t_ms);
        CREATE INDEX IF NOT EXISTS accesses_by_run ON accesses (run_id);
        CREATE TABLE IF NOT EXISTS telemetry (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            t_ms INTEGER NOT NULL,
            payload TEXT NOT NULL
        );
    """
    transports: Final[frozenset[str]] = frozenset(
        {"rest", "mcp", "ws", "hooks", "system"},
    )
    summary_window_ms: Final[int] = 3600000


@final
class MonitorStore:
    """Append-and-cursor store for accesses and telemetry samples."""

    def __init__(self, *, database: str) -> None:
        """Open the store, creating the schema on first use.

        Args:
            database: SQLite path, or ``:memory:``.

        """
        self._lock: Lock = Lock()
        self._db: Connection = connect(
            database=database,
            check_same_thread=False,
        )
        self._db.row_factory = Row
        with self._lock, self._db:
            for statement in Constants.schema.split(sep=";"):
                if statement.strip():
                    _ = self._db.execute(statement)

    def close(self: MonitorStore) -> None:
        """Close the database connection."""
        with self._lock:
            self._db.close()

    def record_access(self: MonitorStore, *, event: AccessEvent) -> int:
        """Append one access event.

        Args:
            event: What happened; fields must already be redacted.

        Returns:
            The row's sequence number, usable as a live-tail cursor.

        """
        with self._lock, self._db:
            cursor: Cursor = self._db.execute(
                "INSERT INTO accesses (t_ms, principal, transport, action,"
                " run_id, detail, status, http_status, latency_ms, client)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    int(time() * 1000),
                    event.principal,
                    event.transport,
                    event.action,
                    event.run_id,
                    dumps(obj=event.detail),
                    event.status,
                    event.http_status,
                    event.latency_ms,
                    event.client,
                ),
            )
            return cursor.lastrowid or 0

    def record_telemetry(self: MonitorStore, *, payload: JsonObject) -> int:
        """Append one telemetry sample.

        Args:
            payload: Serializd measurement from the sampler.

        Returns:
            The row's sequence number.

        """
        with self._lock, self._db:
            cursor: Cursor = self._db.execute(
                "INSERT INTO telemetry (t_ms, payload) VALUES (?,?)",
                (int(time() * 1000), dumps(obj=payload)),
            )
            return cursor.lastrowid or 0

    def accesses(
        self: MonitorStore,
        *,
        after: int = 0,
        limit: int = 200,
        transport: str | None = None,
        run_id: str | None = None,
    ) -> tuple[list[JsonObject], int]:
        """Read access rows after a cursor, newest last.

        Args:
            after: Last sequence number already seen.
            limit: Most rows returned.
            transport: Filter to one transport, if any.
            run_id: Filter to one run, if any.

        Returns:
            The rows and the cursor to pass next time.

        """
        params: list[JsonValue] = [after]
        if transport:
            params.append(transport)
        if run_id:
            params.append(run_id)
        if transport and run_id:
            query: str = (
                "SELECT * FROM accesses WHERE seq>? "
                "AND transport=? AND run_id=? "
                "ORDER BY seq LIMIT ?"
            )
        elif transport:
            query = (
                "SELECT * FROM accesses WHERE seq>? "
                "AND transport=? ORDER BY seq LIMIT ?"
            )
        elif run_id:
            query = (
                "SELECT * FROM accesses WHERE seq>? "
                "AND run_id=? ORDER BY seq LIMIT ?"
            )
        else:
            query = "SELECT * FROM accesses WHERE seq>? ORDER BY seq LIMIT ?"
        with self._lock, self._db:
            rows: list[Row] = self._db.execute(
                query,
                (*params, limit),
            ).fetchall()
        return [self._access(row=row) for row in rows], (
            int(rows[-1]["seq"]) if rows else after
        )

    def telemetry(
        self: MonitorStore,
        *,
        since_ms: int = 0,
        after: int = 0,
        limit: int = 200,
    ) -> tuple[list[JsonObject], int]:
        """Read telemetry rows newer than a timestamp or cursor.

        Args:
            since_ms: Earliest row timestamp, in epoch milliseconds.
            after: Last sequence number already seen.
            limit: Most rows returned.

        Returns:
            The rows and the cursor to pass next time.

        """
        with self._lock, self._db:
            rows: list[Row] = self._db.execute(
                "SELECT * FROM telemetry WHERE t_ms>=? AND seq>?"
                " ORDER BY seq LIMIT ?",
                (since_ms, after, limit),
            ).fetchall()
        result: list[JsonObject] = []
        for row in rows:
            payload: JsonObject = {"seq": row["seq"], "t_ms": row["t_ms"]}
            decoded: JsonValue = _load(text=str(object=row["payload"]))
            if isinstance(decoded, dict):
                payload.update(decoded)
            result.append(payload)
        return result, (int(rows[-1]["seq"]) if rows else after)

    def access_cursor(self: MonitorStore) -> int:
        """Return the newest access sequence number.

        Returns:
            The largest ``seq`` in ``accesses``, ``0`` when empty.

        """
        with self._lock, self._db:
            row: Row | None = self._db.execute(
                "SELECT COALESCE(MAX(seq),0) AS top FROM accesses",
            ).fetchone()
        return int(row["top"]) if row is not None else 0

    def telemetry_cursor(self: MonitorStore) -> int:
        """Return the newest telemetry sequence number.

        Returns:
            The largest ``seq`` in ``telemetry``, ``0`` when empty.

        """
        with self._lock, self._db:
            row: Row | None = self._db.execute(
                "SELECT COALESCE(MAX(seq),0) AS top FROM telemetry",
            ).fetchone()
        return int(row["top"]) if row is not None else 0

    def trim(
        self: MonitorStore,
        *,
        max_accesses: int,
        max_telemetry: int,
    ) -> None:
        """Delete the oldest rows beyond the retention ceilings.

        Args:
            max_accesses: Access rows kept.
            max_telemetry: Telemetry rows kept.

        """
        with self._lock, self._db:
            _ = self._db.execute(
                "DELETE FROM accesses WHERE seq<"
                "(SELECT MIN(seq) FROM (SELECT seq FROM accesses"
                " ORDER BY seq DESC LIMIT ?))",
                (max_accesses,),
            )
            _ = self._db.execute(
                "DELETE FROM telemetry WHERE seq<"
                "(SELECT MIN(seq) FROM (SELECT seq FROM telemetry"
                " ORDER BY seq DESC LIMIT ?))",
                (max_telemetry,),
            )

    def summary(self: MonitorStore) -> JsonObject:
        """Aggregate a monitor overview.

        Returns:
            Totals, per-transport/per-status counts, the latest
            telemetry sample and a one-hour access breakdown.

        """
        with self._lock, self._db:
            totals: list[Row] = self._db.execute(
                "SELECT transport, status, COUNT(*) AS n FROM accesses"
                " GROUP BY transport, status",
            ).fetchall()
            recent: Row | None = self._db.execute(
                "SELECT payload FROM telemetry ORDER BY seq DESC LIMIT 1",
            ).fetchone()
            by_transport: list[Row] = self._db.execute(
                "SELECT transport, COUNT(*) AS n FROM accesses"
                " GROUP BY transport",
            ).fetchall()
        transports: JsonObject = {
            str(object=row["transport"]): int(row["n"]) for row in by_transport
        }
        statuses: dict[str, int] = {}
        for row in totals:
            key: str = str(object=row["status"])
            statuses[key] = statuses.get(key, 0) + int(row["n"])
        latest: JsonValue = (
            _load(text=str(object=recent["payload"]))
            if recent is not None
            else {}
        )
        total: int = sum(
            value for value in transports.values() if isinstance(value, int)
        )
        return {
            "accesses_total": total,
            "by_transport": transports,
            "by_status": cast(typ="JsonObject", val=statuses),
            "latest_telemetry": (latest if isinstance(latest, dict) else {}),
            "access_cursor": self.access_cursor(),
            "telemetry_cursor": self.telemetry_cursor(),
        }

    @staticmethod
    def _access(*, row: Row) -> JsonObject:
        """Serialize one access row.

        Args:
            row: Row from the accesses table.

        Returns:
            The JSON-compatible event.

        """
        detail: JsonValue = _load(text=str(object=row["detail"]))
        return {
            "seq": int(row["seq"]),
            "t_ms": int(row["t_ms"]),
            "principal": str(object=row["principal"]),
            "transport": str(object=row["transport"]),
            "action": str(object=row["action"]),
            "run_id": (
                str(object=row["run_id"])
                if row["run_id"] is not None
                else None
            ),
            "detail": detail if isinstance(detail, dict) else {},
            "status": str(object=row["status"]),
            "http_status": (
                int(row["http_status"])
                if row["http_status"] is not None
                else None
            ),
            "latency_ms": float(row["latency_ms"]),
            "client": str(object=row["client"]),
        }


def _load(*, text: str) -> JsonValue:
    """Decode stored JSON, tolerating corrupt rows.

    Args:
        text: JSON text.

    Returns:
        The decoded value, or an empty object when undecodable.

    """
    try:
        decoded: JsonValue = loads(s=text)
    except JSONDecodeError:
        return {}
    return decoded
