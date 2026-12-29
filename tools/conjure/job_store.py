"""Durable job queue with leases, fencing tokens and absolute log cursors.

The queue hands out the highest-priority job a worker has room for. A worker
holds a time-limited lease; every lease carries a fencing token that grows
each time the job is leased, so a worker whose lease expired and was
reassigned can no longer complete the job or write its log. Only
infrastructure failures are retried. Log lines get monotonically increasing
sequence numbers that stay valid after old lines are trimmed.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from sqlite3 import Connection as SQLiteConnection
from sqlite3 import Row, connect
from threading import Lock
from typing import TYPE_CHECKING, Final, Protocol, cast, final
from uuid import uuid4

if TYPE_CHECKING:
    from collections.abc import Callable, Generator
type SqlValue = str | int | float | bytes | None


@final
class Constants:
    """Fixed values of the job queue.

    Attributes:
        queued: Status of a job waiting for a worker.
        running: Status of a leased job.
        succeeded: Status of a job that exited with zero.
        failed: Status of a job that failed for good.
        cancelled: Status of a job stopped on request.
        schema: Tables and indexes created on first use.

    """

    queued: Final[str] = "queued"
    running: Final[str] = "running"
    succeeded: Final[str] = "succeeded"
    failed: Final[str] = "failed"
    cancelled: Final[str] = "cancelled"
    schema: Final[str] = """
        CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, owner TEXT NOT NULL,
            priority INTEGER NOT NULL, status TEXT NOT NULL,
            idempotency_key TEXT, attempts INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL, cpus REAL NOT NULL,
            memory_mb INTEGER NOT NULL, arch TEXT NOT NULL,
            payload TEXT NOT NULL, worker TEXT,
            lease_expires REAL, fence INTEGER NOT NULL DEFAULT 0,
            exit_code INTEGER, created REAL NOT NULL,
            UNIQUE (owner, idempotency_key)
        );
        CREATE INDEX IF NOT EXISTS jobs_queue
            ON jobs (status, priority DESC, created);
        CREATE TABLE IF NOT EXISTS logs (
            job_id TEXT NOT NULL, seq INTEGER NOT NULL, text TEXT NOT NULL,
            PRIMARY KEY (job_id, seq)
        );
    """


class RowLike(Protocol):
    """A result row whose columns are read by name."""

    def __getitem__(self, key: str, /) -> SqlValue:
        """Read a column.

        Args:
            key: Column name.

        Returns:
            The column value.

        """
        ...


class Cursor(Protocol):
    """The slice of a DB-API cursor the store uses."""

    @property
    def rowcount(self) -> int:
        """Rows changed by the last statement.

        Returns:
            The affected-row count.

        """
        ...

    def fetchone(self) -> RowLike | None:
        """Return the next row, if any.

        Returns:
            The row, or ``None`` when exhausted.

        """
        ...

    def fetchall(self) -> list[RowLike]:
        """Return every remaining row.

        Returns:
            The rows.

        """
        ...


class Connection(Protocol):
    """The slice of a DB-API connection the store uses."""

    def execute(
        self,
        sql: str,
        params: tuple[SqlValue, ...] = (),
        /,
    ) -> Cursor:
        """Run one statement; DB-API drivers take both positionally.

        Args:
            sql: Statement text.
            params: Values bound to the placeholders.

        Returns:
            The result cursor.

        """
        ...

    def commit(self) -> None:
        """Commit the open transaction."""
        ...

    def rollback(self) -> None:
        """Abandon the open transaction."""
        ...

    def close(self) -> None:
        """Close the connection."""
        ...


@dataclass(frozen=True, slots=True, kw_only=True)
class Dialect:
    """Differences between the supported SQL databases.

    Attributes:
        marker: Parameter placeholder the driver expects.
        queue_sql: Lease-selection statement, ending in a lock clause
            when the dialect supports one.

    """

    marker: str
    queue_sql: str


@final
class Dialects:
    """The supported dialects.

    Attributes:
        sqlite: SQLite, a single-writer local database.
        postgres: PostgreSQL, shared by several hosts.

    """

    sqlite: Final[Dialect] = Dialect(
        marker="?",
        queue_sql="SELECT id FROM jobs WHERE status=? AND cpus<=?"
        " AND memory_mb<=? AND arch=?"
        " ORDER BY priority DESC, created, id LIMIT 1",
    )
    postgres: Final[Dialect] = Dialect(
        marker="%s",
        queue_sql="SELECT id FROM jobs WHERE status=? AND cpus<=?"
        " AND memory_mb<=? AND arch=?"
        " ORDER BY priority DESC, created, id LIMIT 1"
        " FOR UPDATE SKIP LOCKED",
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class Capacity:
    """Describe what a worker can host.

    Attributes:
        cpus: CPUs free on the worker.
        memory_mb: Memory in MiB free on the worker.
        arch: Machine architecture of the worker.

    """

    cpus: float
    memory_mb: int
    arch: str


@dataclass(frozen=True, slots=True, kw_only=True)
class JobRecord:
    """A job as stored.

    Attributes:
        id: Job identifier.
        owner: Tenant that owns the job.
        priority: Larger runs first.
        status: Current status.
        attempts: Times the job has been leased.
        max_attempts: Most leases allowed.
        payload: Opaque job description.
        worker: Worker holding the lease, if any.
        fence: Fencing token of the latest lease.
        exit_code: Final exit status, if finished.

    """

    id: str
    owner: str
    priority: int
    status: str
    attempts: int
    max_attempts: int
    payload: str
    worker: str | None
    fence: int
    exit_code: int | None


@dataclass(frozen=True, slots=True, kw_only=True)
class JobSpec:
    """One queued job's declaration.

    Attributes:
        owner: Tenant submitting the job.
        payload: Opaque job description.
        capacity: Resources the job needs.
        max_attempts: Most leases before the job fails.
        priority: Larger runs first.
        idempotency_key: Caller key making retries safe, if any.

    """

    owner: str
    payload: str
    capacity: Capacity
    max_attempts: int
    priority: int = 0
    idempotency_key: str | None = None


class JobStore(Protocol):
    """Storage operations the scheduler and workers rely on."""

    def submit(self, *, spec: JobSpec) -> JobRecord:
        """Queue a job, or return the existing one for a repeated key.

        Args:
            spec: Complete job submission.

        Returns:
            The new or already existing job.

        """
        ...

    def lease(
        self,
        *,
        worker: str,
        capacity: Capacity,
        ttl: float,
    ) -> JobRecord | None:
        """Hand the best fitting queued job to a worker.

        Args:
            worker: Requesting worker.
            capacity: What the worker has free.
            ttl: Lease length in seconds.

        Returns:
            The leased job, or ``None`` when nothing fits.

        """
        ...

    def heartbeat(
        self,
        *,
        job_id: str,
        worker: str,
        fence: int,
        ttl: float,
    ) -> bool:
        """Extend a lease if the caller still holds it.

        Args:
            job_id: Leased job.
            worker: Caller.
            fence: Fencing token the caller received.
            ttl: New lease length in seconds.

        Returns:
            ``True`` when the lease was extended.

        """
        ...

    def complete(
        self,
        *,
        job_id: str,
        worker: str,
        fence: int,
        exit_code: int,
        infrastructure_failure: bool,
    ) -> bool:
        """Finish a job if the caller still holds the lease.

        Args:
            job_id: Job to finish.
            worker: Caller.
            fence: Fencing token the caller received.
            exit_code: Process exit status.
            infrastructure_failure: Whether the platform, not the job, failed.

        Returns:
            ``True`` when the result was accepted.

        """
        ...

    def cancel(self, *, job_id: str) -> bool:
        """Cancel a job that has not finished.

        Args:
            job_id: Job to cancel.

        Returns:
            ``True`` when a job was cancelled.

        """
        ...

    def get(self, *, job_id: str) -> JobRecord | None:
        """Look a job up.

        Args:
            job_id: Job identifier.

        Returns:
            The job, or ``None``.

        """
        ...

    def append_log(
        self,
        *,
        job_id: str,
        worker: str,
        fence: int,
        text: str,
    ) -> int | None:
        """Add a log line if the caller still holds the lease.

        Args:
            job_id: Job being logged.
            worker: Caller.
            fence: Fencing token the caller received.
            text: Log line.

        Returns:
            The absolute sequence number, or ``None`` when fenced out.

        """
        ...

    def read_logs(
        self,
        *,
        job_id: str,
        after: int,
        limit: int,
    ) -> tuple[list[tuple[int, str]], int]:
        """Read log lines after an absolute cursor.

        Args:
            job_id: Job whose log to read.
            after: Last sequence number already seen.
            limit: Most lines to return.

        Returns:
            The ``(seq, text)`` lines and the cursor to pass next time.

        """
        ...

    def count_by_status(self) -> dict[str, int]:
        """Count jobs per status.

        Returns:
            Every status mapped to its job count.

        """
        ...

    def list_jobs(self, *, limit: int) -> list[JobRecord]:
        """List jobs, newest first.

        Args:
            limit: Most jobs returned.

        Returns:
            The newest job records.

        """
        ...


class SqlJobStore:
    """Job store over any DB-API connection and supported dialect."""

    def __init__(
        self,
        *,
        connection: Connection,
        dialect: Dialect,
        clock: Callable[[], float],
        retain_lines: int = 10000,
    ) -> None:
        """Adopt a connection and create the schema.

        Args:
            connection: Open DB-API connection the store now owns.
            dialect: SQL dialect the connection speaks.
            clock: Source of the current time in seconds.
            retain_lines: Most log lines kept per job.

        """
        self._clock: Callable[[], float] = clock
        self._retain: int = retain_lines
        self._dialect: Dialect = dialect
        self._lock: Lock = Lock()
        self._db: Connection = connection
        self._queue_sql: str = dialect.queue_sql
        with self._transaction():
            for statement in Constants.schema.split(sep=";"):
                if statement.strip():
                    _ = self._run(sql=statement)

    def close(self) -> None:
        """Close the database connection."""
        self._db.close()

    def submit(self, *, spec: JobSpec) -> JobRecord:
        """Queue a job, or return the existing one for a repeated key.

        Args:
            spec: Complete job submission.

        Returns:
            The new or already existing job.

        """
        with self._transaction():
            if spec.idempotency_key is not None:
                row: RowLike | None = self._run(
                    sql=(
                        "SELECT * FROM jobs WHERE owner=? AND idempotency"
                        "_key=?"
                    ),
                    params=(spec.owner, spec.idempotency_key),
                ).fetchone()
                if row is not None:
                    return self._record(row=row)
            job_id: str = uuid4().hex
            _ = self._run(
                sql="INSERT INTO jobs (id, owner, priority, status,"
                " idempotency_key, max_attempts, cpus, memory_mb, arch,"
                " payload, created) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                params=(
                    job_id,
                    spec.owner,
                    spec.priority,
                    Constants.queued,
                    spec.idempotency_key,
                    spec.max_attempts,
                    spec.capacity.cpus,
                    spec.capacity.memory_mb,
                    spec.capacity.arch,
                    spec.payload,
                    self._clock(),
                ),
            )
            return self._fetch(job_id=job_id)

    def lease(
        self,
        *,
        worker: str,
        capacity: Capacity,
        ttl: float,
    ) -> JobRecord | None:
        """Hand the best fitting queued job to a worker.

        Expired leases are reclaimed first. Among jobs that fit, the highest
        priority wins and ties go to the oldest.

        Args:
            worker: Requesting worker.
            capacity: What the worker has free.
            ttl: Lease length in seconds.

        Returns:
            The leased job, or ``None`` when nothing fits.

        """
        with self._transaction():
            self._reclaim()
            row: RowLike | None = self._run(
                sql=self._queue_sql,
                params=(
                    Constants.queued,
                    capacity.cpus,
                    capacity.memory_mb,
                    capacity.arch,
                ),
            ).fetchone()
            if row is None:
                return None
            _ = self._run(
                sql="UPDATE jobs SET status=?, worker=?, attempts=attempts+1,"
                " fence=fence+1, lease_expires=? WHERE id=?",
                params=(
                    Constants.running,
                    worker,
                    self._clock() + ttl,
                    row["id"],
                ),
            )
            return self._fetch(job_id=cast(typ="str", val=row["id"]))

    def heartbeat(
        self,
        *,
        job_id: str,
        worker: str,
        fence: int,
        ttl: float,
    ) -> bool:
        """Extend a lease if the caller still holds it.

        Args:
            job_id: Leased job.
            worker: Caller.
            fence: Fencing token the caller received.
            ttl: New lease length in seconds.

        Returns:
            ``True`` when the lease was extended.

        """
        with self._transaction():
            cursor: Cursor = self._run(
                sql="UPDATE jobs SET lease_expires=? WHERE id=? AND worker=?"
                " AND fence=? AND status=?",
                params=(
                    self._clock() + ttl,
                    job_id,
                    worker,
                    fence,
                    Constants.running,
                ),
            )
            return cursor.rowcount == 1

    def complete(
        self,
        *,
        job_id: str,
        worker: str,
        fence: int,
        exit_code: int,
        infrastructure_failure: bool,
    ) -> bool:
        """Finish a job if the caller still holds the lease.

        An infrastructure failure re-queues the job while attempts remain;
        any other non-zero exit is final.

        Args:
            job_id: Job to finish.
            worker: Caller.
            fence: Fencing token the caller received.
            exit_code: Process exit status.
            infrastructure_failure: Whether the platform, not the job, failed.

        Returns:
            ``True`` when the result was accepted.

        """
        with self._transaction():
            row: RowLike | None = self._run(
                sql="SELECT attempts, max_attempts FROM jobs WHERE id=?"
                " AND worker=? AND fence=? AND status=?",
                params=(job_id, worker, fence, Constants.running),
            ).fetchone()
            if row is None:
                return False
            if infrastructure_failure and cast(
                typ="int",
                val=row["attempts"],
            ) < cast(typ="int", val=row["max_attempts"]):
                status: str = Constants.queued
            elif exit_code == 0 and not infrastructure_failure:
                status = Constants.succeeded
            else:
                status = Constants.failed
            _ = self._run(
                sql="UPDATE jobs SET status=?, exit_code=?, worker=NULL,"
                " lease_expires=NULL WHERE id=?",
                params=(status, exit_code, job_id),
            )
            return True

    def cancel(self, *, job_id: str) -> bool:
        """Cancel a job that has not finished.

        Args:
            job_id: Job to cancel.

        Returns:
            ``True`` when a job was cancelled.

        """
        with self._transaction():
            cursor: Cursor = self._run(
                sql="UPDATE jobs SET status=?, worker=NULL,"
                " lease_expires=NULL, fence=fence+1 WHERE id=?"
                " AND status IN (?,?)",
                params=(
                    Constants.cancelled,
                    job_id,
                    Constants.queued,
                    Constants.running,
                ),
            )
            return cursor.rowcount == 1

    def get(self, *, job_id: str) -> JobRecord | None:
        """Look a job up.

        Args:
            job_id: Job identifier.

        Returns:
            The job, or ``None``.

        """
        with self._transaction():
            row: RowLike | None = self._run(
                sql="SELECT * FROM jobs WHERE id=?",
                params=(job_id,),
            ).fetchone()
        return None if row is None else self._record(row=row)

    def append_log(
        self,
        *,
        job_id: str,
        worker: str,
        fence: int,
        text: str,
    ) -> int | None:
        """Add a log line if the caller still holds the lease.

        Args:
            job_id: Job being logged.
            worker: Caller.
            fence: Fencing token the caller received.
            text: Log line.

        Returns:
            The line's absolute sequence number, or ``None`` when fenced out.

        """
        with self._transaction():
            held: RowLike | None = self._run(
                sql="SELECT 1 FROM jobs WHERE id=? AND worker=? AND fence=?"
                " AND status=?",
                params=(job_id, worker, fence, Constants.running),
            ).fetchone()
            if held is None:
                return None
            top: RowLike | None = self._run(
                sql="SELECT COALESCE(MAX(seq), 0) AS top"
                " FROM logs WHERE job_id=?",
                params=(job_id,),
            ).fetchone()
            seq: int = cast(typ="int", val=top["top"] if top else 0) + 1
            _ = self._run(
                sql="INSERT INTO logs (job_id, seq, text) VALUES (?,?,?)",
                params=(job_id, seq, text),
            )
            _ = self._run(
                sql="DELETE FROM logs WHERE job_id=? AND seq<=?",
                params=(job_id, seq - self._retain),
            )
            return seq

    def read_logs(
        self,
        *,
        job_id: str,
        after: int,
        limit: int,
    ) -> tuple[list[tuple[int, str]], int]:
        """Read log lines after an absolute cursor.

        Args:
            job_id: Job whose log to read.
            after: Last sequence number already seen.
            limit: Most lines to return.

        Returns:
            The ``(seq, text)`` lines and the cursor to pass next time.

        """
        with self._transaction():
            rows: list[RowLike] = self._run(
                sql="SELECT seq, text FROM logs WHERE job_id=? AND seq>?"
                " ORDER BY seq LIMIT ?",
                params=(job_id, after, limit),
            ).fetchall()
        lines: list[tuple[int, str]] = [
            (cast(typ="int", val=r["seq"]), cast(typ="str", val=r["text"]))
            for r in rows
        ]
        return lines, (lines[-1][0] if lines else after)

    def count_by_status(self) -> dict[str, int]:
        """Count jobs per status.

        Returns:
            Every status mapped to its job count, zero when empty.

        """
        counts: dict[str, int] = dict.fromkeys(
            (
                Constants.queued,
                Constants.running,
                Constants.succeeded,
                Constants.failed,
                Constants.cancelled,
            ),
            0,
        )
        with self._transaction():
            rows: list[RowLike] = self._run(
                sql="SELECT status, COUNT(*) AS total"
                " FROM jobs GROUP BY status",
            ).fetchall()
        for row in rows:
            counts[cast(typ="str", val=row["status"])] = cast(
                typ="int",
                val=row["total"],
            )
        return counts

    def list_jobs(self, *, limit: int) -> list[JobRecord]:
        """List jobs, newest first.

        Args:
            limit: Most jobs returned.

        Returns:
            The newest job records.

        """
        with self._transaction():
            rows: list[RowLike] = self._run(
                sql="SELECT * FROM jobs ORDER BY created DESC, id LIMIT ?",
                params=(limit,),
            ).fetchall()
        return [self._record(row=row) for row in rows]

    @staticmethod
    def _record(*, row: RowLike) -> JobRecord:
        """Convert a database row.

        Args:
            row: Row from the jobs table.

        Returns:
            The matching record.

        """
        return JobRecord(
            id=cast(typ="str", val=row["id"]),
            owner=cast(typ="str", val=row["owner"]),
            priority=cast(typ="int", val=row["priority"]),
            status=cast(typ="str", val=row["status"]),
            attempts=cast(typ="int", val=row["attempts"]),
            max_attempts=cast(typ="int", val=row["max_attempts"]),
            payload=cast(typ="str", val=row["payload"]),
            worker=cast(typ="str | None", val=row["worker"]),
            fence=cast(typ="int", val=row["fence"]),
            exit_code=cast(typ="int | None", val=row["exit_code"]),
        )

    @contextmanager
    def _transaction(self) -> Generator[None]:
        """Serialize access and commit, or roll back on failure.

        Yields:
            Nothing; the body runs inside the transaction.

        """
        with self._lock:
            try:
                yield
            except BaseException:
                self._db.rollback()
                raise
            self._db.commit()

    def _run(self, sql: str, params: tuple[SqlValue, ...] = ()) -> Cursor:
        """Execute a statement written with ``?`` placeholders.

        Args:
            sql: Statement using ``?`` markers.
            params: Values bound to the markers.

        Returns:
            The cursor with the result.

        """
        return self._db.execute(sql.replace("?", self._dialect.marker), params)

    def _reclaim(self) -> None:
        """Re-queue or fail jobs whose lease expired."""
        now: float = self._clock()
        _ = self._run(
            sql="UPDATE jobs SET status=CASE WHEN attempts<max_attempts"
            " THEN ? ELSE ? END, worker=NULL, lease_expires=NULL"
            " WHERE status=? AND lease_expires<?",
            params=(
                Constants.queued,
                Constants.failed,
                Constants.running,
                now,
            ),
        )

    def _fetch(self, *, job_id: str) -> JobRecord:
        """Load a job that must exist.

        Args:
            job_id: Job identifier.

        Returns:
            The stored job.

        """
        return self._record(
            row=cast(
                typ="RowLike",
                val=self._run(
                    sql="SELECT * FROM jobs WHERE id=?",
                    params=(job_id,),
                ).fetchone(),
            ),
        )


def open_sqlite_store(
    *,
    database: str,
    clock: Callable[[], float],
    retain_lines: int = 10000,
) -> SqlJobStore:
    """Open a single-host store on a SQLite file or ``:memory:``.

    Args:
        database: SQLite path, or ``:memory:``.
        clock: Source of the current time in seconds.
        retain_lines: Most log lines kept per job.

    Returns:
        The ready store; call ``close`` when done.

    """
    connection: SQLiteConnection = connect(
        database=database,
        check_same_thread=False,
    )
    connection.row_factory = Row
    return SqlJobStore(
        connection=connection,
        dialect=Dialects.sqlite,
        clock=clock,
        retain_lines=retain_lines,
    )


def open_postgres_store(
    *,
    connection: Connection,
    clock: Callable[[], float],
    retain_lines: int = 10000,
) -> SqlJobStore:
    """Open a shared store on a PostgreSQL connection.

    The caller creates the connection with a mapping row factory (for
    psycopg, ``row_factory=dict_row``) so columns are read by name. Workers
    on several hosts can lease concurrently: the lease query skips rows
    another transaction already holds.

    Args:
        connection: Open PostgreSQL connection the store now owns.
        clock: Source of the current time in seconds.
        retain_lines: Most log lines kept per job.

    Returns:
        The ready store; call ``close`` when done.

    """
    return SqlJobStore(
        connection=connection,
        dialect=Dialects.postgres,
        clock=clock,
        retain_lines=retain_lines,
    )
