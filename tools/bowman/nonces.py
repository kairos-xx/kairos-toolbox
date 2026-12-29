"""Persist replay protection independently of the signed-URI consumer."""

from __future__ import annotations

from dataclasses import dataclass
from sqlite3 import Connection, IntegrityError, connect
from time import time
from typing import TYPE_CHECKING, Final, final, override

from .errors import SessionError
from .security import NonceStore

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import timedelta
    from pathlib import Path


@final
class Constants:
    """Define the durable nonce-store format.

    Attributes:
        schema_version: Current replay-ledger schema version.

    """

    schema_version: Final[int] = 1


@dataclass(slots=True, kw_only=True, init=False)
class SqliteNonceStore(NonceStore):
    """Consume nonces transactionally across processes and restarts."""

    _clock: Callable[[], float]
    _path: Path

    def __init__(
        self,
        *,
        path: Path,
        retention: timedelta,
        clock: Callable[[], float] = time,
    ) -> None:
        """Open or initialize an additive replay ledger.

        Args:
            path: Private operator-owned database path.
            retention: Duration to retain consumed identifiers.
            clock: Injected wall clock for deterministic pruning tests.

        Raises:
            ValueError: When retention or the stored schema is unsupported.

        """
        if retention.total_seconds() <= 0:
            msg: str = "Nonce retention must be positive"
            raise ValueError(msg)
        super(SqliteNonceStore, self).__init__(retention=retention)
        self._path = path
        self._clock = clock
        connection: Connection = connect(database=path)
        try:
            with connection:
                version: int = connection.execute(
                    "PRAGMA user_version",
                ).fetchone()[0]
                if version not in (0, Constants.schema_version):
                    msg = "Unsupported nonce replay schema"
                    raise ValueError(msg)
                connection.execute(
                    "CREATE TABLE IF NOT EXISTS invitation_nonces "
                    "(nonce TEXT PRIMARY KEY, consumed REAL NOT NULL)",
                )
                connection.execute("PRAGMA user_version = 1")
        finally:
            connection.close()

    @override
    def consume(self, *, nonce: str) -> None:
        """Reject reuse while retaining no credential or payload data.

        Args:
            nonce: Verified signed-envelope request identifier.

        Raises:
            SessionError: When the identifier has already been consumed.

        """
        now: float = self._clock()
        connection: Connection = connect(database=self._path)
        try:
            with connection:
                connection.execute(
                    "DELETE FROM invitation_nonces WHERE consumed < ?",
                    (now - self.retention.total_seconds(),),
                )
                connection.execute(
                    "INSERT INTO invitation_nonces VALUES (?, ?)",
                    (nonce, now),
                )
        except IntegrityError as error:
            msg: str = "Signed URI replay detected"
            raise SessionError(msg) from error
        finally:
            connection.close()
