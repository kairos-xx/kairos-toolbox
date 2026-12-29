"""Persist disposable-environment ownership independently of applications."""

from __future__ import annotations

from dataclasses import dataclass
from sqlite3 import Connection, Cursor, Row, connect
from threading import RLock
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


@dataclass(frozen=True, slots=True, kw_only=True)
class Lease:
    """Describe an expiring worker without storing any access credential.

    Attributes:
        id: Host-generated worker identifier.
        owner: Authenticated subject that created the worker.
        profile: Operator-approved execution profile.
        provider: Driver retained for cleanup after profile removal.
        fingerprint: Frozen profile contract used for restart recovery.
        expires: Absolute wall-clock expiry.
        state: creating, standby, active, revoked, destroyed, or failed.

    """

    id: str
    owner: str
    profile: str
    provider: str
    fingerprint: str
    expires: float
    state: str


class LeaseStore:
    """Own a versioned SQLite registry with transactional state changes."""

    def __init__(self, *, path: Path) -> None:
        """Open a private registry, refusing unknown schema versions.

        Args:
            path: Operator-selected persistent state file.

        Raises:
            ValueError: When the registry schema is newer than supported.

        """
        if path.is_symlink():
            msg: str = "Lease registry must not be a symlink"
            raise ValueError(msg)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.touch(mode=0o600, exist_ok=True)
        path.chmod(mode=0o600)
        self._lock: RLock = RLock()
        self._connection: Connection = connect(
            database=path,
            check_same_thread=False,
        )
        self._connection.row_factory = Row
        try:
            with self._connection:
                version: int = self._connection.execute(
                    "PRAGMA user_version",
                ).fetchone()[0]
                _schema(version=version)
                self._connection.execute(
                    "CREATE TABLE IF NOT EXISTS leases (id TEXT PRIMARY KEY, "
                    "owner TEXT NOT NULL, profile TEXT NOT NULL, fingerprint "
                    "TEXT NOT NULL, provider TEXT NOT NULL, "
                    "expires REAL NOT NULL, state "
                    "TEXT NOT NULL)",
                )
                self._connection.execute("PRAGMA user_version=2")
            path.chmod(mode=0o600)
        except BaseException:
            self._connection.close()
            raise

    def save(self, *, lease: Lease) -> None:
        """Commit one complete lease state atomically.

        Args:
            lease: Current worker ownership and lifecycle state.

        """
        with self._lock, self._connection:
            self._connection.execute(
                "INSERT INTO leases VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(id) "
                "DO UPDATE SET state=excluded.state, expires=excluded.expires",
                (
                    lease.id,
                    lease.owner,
                    lease.profile,
                    lease.fingerprint,
                    lease.provider,
                    lease.expires,
                    lease.state,
                ),
            )

    def claim(self, *, previous: Lease, claimed: Lease) -> bool:
        """Atomically transfer one unused standby to its first tenant.

        Args:
            previous: Exact standby record observed by the manager.
            claimed: Same worker bound to its first tenant and new deadline.

        Returns:
            Whether this caller won the unchanged standby reservation.

        Raises:
            ValueError: When a transfer changes worker identity or policy.

        """
        if (
            previous.state != "standby"
            or claimed.state != "creating"
            or (
                previous.id,
                previous.profile,
                previous.provider,
                previous.fingerprint,
            )
            != (
                claimed.id,
                claimed.profile,
                claimed.provider,
                claimed.fingerprint,
            )
        ):
            msg: str = "Only an unchanged standby worker can be claimed"
            raise ValueError(msg)
        with self._lock, self._connection:
            cursor: Cursor = self._connection.execute(
                "UPDATE leases SET owner=?, expires=?, state='creating' "
                "WHERE id=? AND owner=? AND state='standby' AND expires=? "
                "AND fingerprint=?",
                (
                    claimed.owner,
                    claimed.expires,
                    previous.id,
                    previous.owner,
                    previous.expires,
                    previous.fingerprint,
                ),
            )
            return cursor.rowcount == 1

    def get(self, *, identifier: str) -> Lease | None:
        """Read one lease by its generated identifier.

        Args:
            identifier: Worker identifier.

        Returns:
            Persisted lease, or None when absent.

        """
        with self._lock:
            row: Row | None = self._connection.execute(
                "SELECT * FROM leases WHERE id=?",
                (identifier,),
            ).fetchone()
        return _decode(row=row) if row is not None else None

    def all(self) -> tuple[Lease, ...]:
        """Read lifecycle records for restart recovery and expiration.

        Returns:
            All retained lease records.

        """
        with self._lock:
            return tuple(
                _decode(row=row)
                for row in self._connection.execute(
                    "SELECT * FROM leases",
                ).fetchall()
            )

    def close(self) -> None:
        """Close the owned database connection."""
        with self._lock:
            self._connection.close()


def _decode(*, row: Row) -> Lease:
    """Decode the registry's fixed schema.

    Args:
        row: SQLite row from the versioned lease table.

    Returns:
        Durable lease metadata.

    """
    return Lease(
        id=str(object=row["id"]),
        owner=str(object=row["owner"]),
        profile=str(object=row["profile"]),
        provider=str(object=row["provider"]),
        fingerprint=str(object=row["fingerprint"]),
        expires=float(row["expires"]),
        state=str(object=row["state"]),
    )


def _schema(*, version: int) -> None:
    """Refuse unsupported registry formats before modifying the database.

    Args:
        version: Existing SQLite user_version.

    Raises:
        ValueError: When this implementation cannot read the registry.

    """
    if version not in (0, 1, 2):
        msg: str = "Unsupported environment lease schema"
        raise ValueError(msg)
