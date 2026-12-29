# Copyright (c) 2026 Project contributors.
"""Timestamp, redact, and chunk shell output for District Activity."""

from __future__ import annotations

from base64 import b64encode
from datetime import datetime
from typing import TYPE_CHECKING, Final

from .privacy import Redactor

if TYPE_CHECKING:
    from sqlite3 import Connection


class ActivityIoRecorder:
    """Persist bounded redacted command output as timestamped chunks.

    Attributes:
        chunk_bytes: Maximum payload size per stored row.
        maximum_rows: Maximum retained rows before pruning.

    """

    chunk_bytes: Final[int] = 4_096
    maximum_rows: Final[int] = 20_000

    @classmethod
    def record(
        cls,
        *,
        database: Connection,
        command_id: str,
        finished_at: str,
        output: str,
    ) -> None:
        """Persist redacted output for its canonical command session.

        Args:
            database: Open SQLite connection to write through.
            command_id: Command whose output is being recorded.
            finished_at: ISO timestamp when the command finished.
            output: Raw command output to redact and chunk.

        """
        row: tuple[str] | None = database.execute(
            "SELECT session_id FROM commands WHERE command_id=?",
            (command_id,),
        ).fetchone()
        if row is None or not output:
            return
        try:
            t_ms: int = round(
                number=datetime.fromisoformat(finished_at).timestamp() * 1_000,
            )
        except ValueError:
            return
        payload: bytes = Redactor.redact(value=output).encode()
        _ = database.executemany(
            "INSERT INTO activity_io("
            "session_id,command_id,t_ms,pid,stream,data) "
            "VALUES(?,?,?,?,?,?)",
            (
                (
                    row[0],
                    command_id,
                    t_ms,
                    0,
                    "stdout",
                    b64encode(
                        s=payload[index : index + cls.chunk_bytes],
                    ).decode(),
                )
                for index in range(0, len(payload), cls.chunk_bytes)
            ),
        )
        _ = database.execute(
            "DELETE FROM activity_io WHERE seq NOT IN ("
            "SELECT seq FROM activity_io ORDER BY seq DESC LIMIT ?)",
            (cls.maximum_rows,),
        )

    @staticmethod
    def ensure_schema(*, database: Connection) -> None:
        """Create the idempotent timestamped shell-I/O table.

        Args:
            database: Open SQLite connection to migrate.

        """
        _ = database.execute(
            "CREATE TABLE IF NOT EXISTS activity_io("
            "seq INTEGER PRIMARY KEY AUTOINCREMENT,session_id TEXT NOT NULL,"
            "command_id TEXT NOT NULL,t_ms INTEGER NOT NULL,"
            "pid INTEGER NOT NULL,stream TEXT NOT NULL,data TEXT NOT NULL)",
        )
        _ = database.execute(
            "CREATE INDEX IF NOT EXISTS activity_io_session_time_idx "
            "ON activity_io(session_id,t_ms,seq)",
        )
