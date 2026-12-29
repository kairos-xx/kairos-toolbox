# Copyright (c) 2026 MultiTunnel contributors.
"""SQLite online backup, schema migrations, recovery.

SQLite online backup, schema migrations, recovery and fenced leadership
leases.
"""

from __future__ import annotations

from dataclasses import dataclass
from sqlite3 import connect
from textwrap import dedent
from time import time
from typing import TYPE_CHECKING, Final, cast, final

if TYPE_CHECKING:
    from pathlib import Path


@final
class Constants:
    """Recovery policy.

    Attributes:
        schema_version: On-disk coordinator schema version.
        lease_max_seconds: Maximum leader lease duration.

    """

    schema_version: Final[int] = 1
    lease_max_seconds: Final[float] = 60.0


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Lease:
    """Monotonic fencing credential for one holder.

    Attributes:
        holder: Controller identity.
        fencing: Increasing acquisition sequence.
        expires: Unix expiration timestamp.

    """

    holder: str
    fencing: int
    expires: float


@final
class RecoveryStore:
    """Transactionally maintain schema and local shared-file lease state."""

    def __init__(self, *, path: Path) -> None:
        """Prepare a schema-versioned private database.

        Args:
            path: SQLite database file.

        Raises:
            ValueError: Schema is newer than this software.

        """
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path: Path = path
        with connect(database=path, timeout=10) as db:
            current: int = cast(
                typ="int",
                val=db.execute("PRAGMA user_version").fetchone()[0],
            )
            if current > Constants.schema_version:
                msg: str = "Database schema is newer than this application"
                raise ValueError(msg)
            if current < 1:
                _ = db.execute("""CREATE TABLE IF NOT EXISTS leadership (
                    resource TEXT PRIMARY KEY, holder TEXT NOT NULL,
                    fencing INTEGER NOT NULL, expires REAL NOT NULL)""")
                _ = db.execute("PRAGMA user_version=1")
        path.chmod(mode=0o600)

    @staticmethod
    def verify(*, database: Path) -> bool:
        """Validate a backup without replacing the active database.

        Args:
            database: Candidate database path.

        Returns:
            True when SQLite passes its integrity check.

        """
        with connect(
            database=f"file:{database.as_posix()}?mode=ro",
            uri=True,
            timeout=10,
        ) as db:
            return (
                cast(
                    typ="str",
                    val=db.execute("PRAGMA integrity_check").fetchone()[0],
                )
                == "ok"
            )

    def acquire(
        self,
        *,
        resource: str,
        holder: str,
        duration: float,
        now: float,
    ) -> Lease | None:
        """Acquire or renew a serialized lease with a fencing generation.

        Args:
            resource: Named coordination resource.
            holder: Unique controller identity.
            duration: Lease duration in seconds.
            now: Injected timestamp.

        Returns:
            Current lease, or none while another holder owns it.

        Raises:
            ValueError: Invalid resource or duration.

        """
        if (
            not resource
            or not holder
            or not 0 < duration <= Constants.lease_max_seconds
        ):
            msg: str = "Invalid lease request"
            raise ValueError(msg)
        with connect(database=self.path, timeout=10) as db:
            _ = db.execute("BEGIN IMMEDIATE")
            row: tuple[str, int, float] | None = cast(
                typ="tuple[str, int, float] | None",
                val=db.execute(
                    (
                        "SELECT holder, fencing, expires "
                        "FROM leadership WHERE "
                        "resource=?"
                    ),
                    (resource,),
                ).fetchone(),
            )
            if row is not None and row[2] > now and row[0] != holder:
                return None
            fencing: int = (
                row[1] + int(row[0] != holder) if row is not None else 1
            )
            _ = db.execute(
                (
                    dedent(
                        text=(
                            "    INSERT INTO leadership VALUES (?, ?, ?, ?) ON"
                            " CONFLICT(resource)\n"
                            "                    DO UPDATE SET"
                            " holder=excluded.holder,"
                            " fencing=excluded.fencing,\n"
                            "                    expires=excluded.expires"
                        ),
                    )
                ),
                (resource, holder, fencing, now + duration),
            )
        return Lease(holder=holder, fencing=fencing, expires=now + duration)

    def backup(self, *, destination: Path) -> Path:
        """Create a consistent online SQLite backup.

        Args:
            destination: New backup path, not the source.

        Returns:
            Protected backup file.

        Raises:
            ValueError: Source and destination are the same.

        """
        if destination.resolve() == self.path.resolve():
            msg: str = "Backup must not overwrite the live database"
            raise ValueError(msg)
        destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (
            connect(database=self.path, timeout=10) as source,
            connect(database=destination, timeout=10) as target,
        ):
            source.backup(target=target)
        destination.chmod(mode=0o600)
        return destination

    def restore(self, *, source: Path) -> None:
        """Restore a verified backup through SQLite's backup API.

        Args:
            source: Previously backed-up database.

        Raises:
            ValueError: Source integrity check failed.

        """
        if not self.verify(database=source):
            msg: str = "Backup failed integrity verification"
            raise ValueError(msg)
        with (
            connect(database=source, timeout=10) as backup,
            connect(database=self.path, timeout=10) as active,
        ):
            backup.backup(target=active)

    def current(
        self,
        *,
        resource: str,
        now: float | None = None,
    ) -> Lease | None:
        """Read active leadership without acquiring it.

        Args:
            resource: Lease resource name.
            now: Optional injected time for checking expiry.

        Returns:
            Unexpired lease or none.

        """
        check: float = time() if now is None else now
        with connect(database=self.path, timeout=10) as db:
            row: tuple[str, int, float] | None = cast(
                typ="tuple[str, int, float] | None",
                val=db.execute(
                    (
                        "SELECT holder, fencing, expires FROM leadership "
                        "WHERE resource=?"
                    ),
                    (resource,),
                ).fetchone(),
            )
        return (
            Lease(holder=row[0], fencing=row[1], expires=row[2])
            if row and row[2] > check
            else None
        )
