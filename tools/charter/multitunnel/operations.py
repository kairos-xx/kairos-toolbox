# Copyright (c) 2026 MultiTunnel contributors.
"""Persistent audit events, bounded metrics, redaction and rate limiting."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from re import compile as re_compile
from sqlite3 import connect
from textwrap import dedent
from time import time
from typing import TYPE_CHECKING, Final, cast, final

if TYPE_CHECKING:
    from pathlib import Path


@final
class Constants:
    """Security defaults for locally stored operations records.

    Attributes:
        redaction: Matches likely credentials in command output.
        max_event_bytes: Maximum persisted event payload size.

    """

    redaction: Final = re_compile(
        pattern=(
            r"(?i)((?:authorization|token|secret|password|"
            r"api[_-]?key|cookie|authtoken)\s*[=:]\s*)([^\s,;]+)"
        ),
    )
    max_event_bytes: Final[int] = 4096


def redact(*, value: str, secrets: tuple[str, ...] = ()) -> str:
    """Remove credentials before saving or displaying external process output.

    Args:
        value: Untrusted log text.
        secrets: Exact configured credential values to hide.

    Returns:
        Log text with possible credentials masked.

    """
    sanitized: str = Constants.redaction.sub(
        repl=r"\1[REDACTED]",
        string=value,
    )
    for secret in secrets:
        if secret:
            sanitized = sanitized.replace(secret, "[REDACTED]")
    return sanitized[: Constants.max_event_bytes]


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class AuditEvent:
    """Structured immutable security event.

    Attributes:
        timestamp: UTC Unix timestamp.
        action: Controlled operation name.
        service: Service or machine identifier.
        actor: Subject or machine identity, never a session token.
        outcome: Success or failure category.

    """

    timestamp: float
    action: str
    service: str
    actor: str
    outcome: str


@final
class OperationsStore:
    """Private SQLite persistence for audit.

    Private SQLite persistence for audit, counters and bounded rate
    limits.
    """

    def __init__(self, *, path: Path) -> None:
        """Create the durable record store in a restricted directory.

        Args:
            path: Persistent SQLite database location.

        """
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.parent.chmod(mode=0o700)
        self.path: Path = path
        with connect(database=path, timeout=10.0) as db:
            _ = db.execute("PRAGMA busy_timeout=10000")
            _ = db.execute(
                dedent(
                    text=(
                        "    CREATE TABLE IF NOT EXISTS audit (\n"
                        "                        ts REAL, action TEXT,"
                        " service TEXT, actor TEXT, outcome TEXT)"
                    ),
                ),
            )
            _ = db.execute("CREATE INDEX IF NOT EXISTS audit_ts ON audit(ts)")
            _ = db.execute(
                """CREATE TABLE IF NOT EXISTS audit_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL, action TEXT NOT NULL,
                    service TEXT NOT NULL,
                    actor TEXT NOT NULL, outcome TEXT NOT NULL)""",
            )
            _ = db.execute(
                "CREATE INDEX IF NOT EXISTS event_time ON audit_events(ts)",
            )
            _ = db.execute(
                """CREATE TABLE IF NOT EXISTS counters (
                    name TEXT PRIMARY KEY, value INTEGER NOT NULL)""",
            )
            _ = db.execute(
                """CREATE TABLE IF NOT EXISTS limits (
                    key TEXT PRIMARY KEY, start REAL, uses INTEGER)""",
            )
        path.chmod(mode=0o600)

    def audit(
        self,
        *,
        action: str,
        service: str,
        actor: str,
        outcome: str,
    ) -> None:
        """Append a sanitized security event.

        Args:
            action: Event category.
            service: Local service identifier.
            actor: Verified identity or remote address.
            outcome: Recorded decision.

        """
        with connect(database=self.path, timeout=10.0) as db:
            _ = db.execute(
                "INSERT INTO audit VALUES(?, ?, ?, ?, ?)",
                (
                    time(),
                    redact(value=action),
                    redact(value=service),
                    redact(value=actor),
                    redact(value=outcome),
                ),
            )
            _ = db.execute(
                (
                    "INSERT INTO audit_events("
                    "ts, action, service, actor, outcome) "
                    "VALUES(?, ?, ?, ?, ?)"
                ),
                (
                    time(),
                    redact(value=action),
                    redact(value=service),
                    redact(value=actor),
                    redact(value=outcome),
                ),
            )
            _ = db.execute(
                "DELETE FROM audit_events WHERE ts < ?",
                (time() - 90 * 86400,),
            )
            _ = db.execute(
                "DELETE FROM audit WHERE ts < ?",
                (time() - 90 * 86400,),
            )

    def recent(self, *, limit: int = 100) -> list[AuditEvent]:
        """Read recent audited events in descending order.

        Args:
            limit: Maximum result records.

        Returns:
            Sanitized audit event records.

        """
        with connect(database=self.path, timeout=10.0) as db:
            rows: list[tuple[float, str, str, str, str]] = cast(
                typ="list[tuple[float, str, str, str, str]]",
                val=db.execute(
                    """SELECT ts, action, service, actor, outcome FROM audit
                    ORDER BY ts DESC LIMIT ?""",
                    (max(1, min(limit, 1000)),),
                ).fetchall(),
            )
        return [
            AuditEvent(
                timestamp=ts,
                action=action,
                service=service,
                actor=actor,
                outcome=outcome,
            )
            for ts, action, service, actor, outcome in rows
        ]

    def increment(self, *, name: str, count: int = 1) -> None:
        """Increment a durable nonnegative metric.

        Args:
            name: Metric identifier.
            count: Positive increment.

        Raises:
            ValueError: The requested increment is invalid.

        """
        if count < 0:
            msg: str = "Metric increment must be nonnegative"
            raise ValueError(msg)
        with connect(database=self.path, timeout=10.0) as db:
            _ = db.execute(
                """INSERT INTO counters VALUES (?, ?) ON CONFLICT(name)
                    DO UPDATE SET value=value+excluded.value""",
                (name, count),
            )

    def metrics(self) -> dict[str, int]:
        """Return cumulative local service metrics.

        Returns:
            Counter names mapped to integer values.

        """
        with connect(database=self.path, timeout=10.0) as db:
            rows: list[tuple[str, int]] = cast(
                typ="list[tuple[str, int]]",
                val=db.execute("SELECT name, value FROM counters").fetchall(),
            )
        return dict(rows)

    def allow(
        self,
        *,
        category: str,
        identity: str,
        limit: int,
        window: float = 60.0,
    ) -> bool:
        """Atomically enforce a bounded fixed-window per-identity rate limit.

        Args:
            category: Distinct operation scope.
            identity: Client IP or provider user identifier.
            limit: Maximum attempts in the window.
            window: Window size in seconds.

        Returns:
            Whether the request is within the configured rate limit.

        """
        key: str = sha256(data=f"{category}\0{identity}".encode()).hexdigest()
        now: float = time()
        with connect(database=self.path, timeout=10.0) as db:
            _ = db.execute("BEGIN IMMEDIATE")
            row: tuple[float, int] | None = cast(
                typ="tuple[float, int] | None",
                val=db.execute(
                    "SELECT start, uses FROM limits WHERE key=?",
                    (key,),
                ).fetchone(),
            )
            uses: int = (
                row[1] if row is not None and now - row[0] < window else 0
            )
            _ = db.execute(
                """INSERT INTO limits VALUES(?, ?, ?) ON CONFLICT(key)
                    DO UPDATE SET start=excluded.start, uses=excluded.uses""",
                (key, row[0] if row is not None and uses else now, uses + 1),
            )
            _ = db.execute(
                "DELETE FROM limits WHERE start < ?",
                (now - max(window, 3600),),
            )
        return uses < limit
