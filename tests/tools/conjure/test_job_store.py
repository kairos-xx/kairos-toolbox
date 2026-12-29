"""Tests for the job queue, leases and log cursors."""

from __future__ import annotations

from sqlite3 import Connection, OperationalError, Row, connect
from typing import TYPE_CHECKING, Final

import pytest

from tools.conjure.job_store import (
    Capacity,
    Constants,
    JobRecord,
    JobSpec,
    SqlJobStore,
    open_postgres_store,
    open_sqlite_store,
)

if TYPE_CHECKING:
    from tools.conjure.job_store import Cursor, SqlValue
from .helpers import check, expect

BIG: Final[Capacity] = Capacity(cpus=8.0, memory_mb=8192, arch="arm64")
SMALL: Final[Capacity] = Capacity(cpus=1.0, memory_mb=256, arch="arm64")


class Clock:
    """Controllable time source."""

    def __init__(self) -> None:
        """Start at time zero."""
        self.now: float = 0.0

    def __call__(self) -> float:
        """Return the current fake time.

        Returns:
            Seconds.

        """
        return self.now


@pytest.fixture
def clock() -> Clock:
    """Provide a fake clock.

    Returns:
        The clock.

    """
    return Clock()


@pytest.fixture
def store(clock: Clock) -> SqlJobStore:
    """Provide an in-memory store keeping three log lines.

    Args:
        clock: Fake clock.

    Returns:
        The store.

    """
    return open_sqlite_store(database=":memory:", clock=clock, retain_lines=3)


def _submit(
    store: SqlJobStore,
    *,
    priority: int = 0,
    key: str | None = None,
    need: Capacity = SMALL,
    attempts: int = 2,
) -> JobRecord:
    """Submit a job with defaults.

    Args:
        store: Queue.
        priority: Job priority.
        key: Idempotency key.
        need: Resources required.
        attempts: Attempt budget.

    Returns:
        The stored job.

    """
    return store.submit(
        spec=JobSpec(
            owner="alice",
            payload="{}",
            priority=priority,
            idempotency_key=key,
            capacity=need,
            max_attempts=attempts,
        ),
    )


def _lease(
    store: SqlJobStore,
    *,
    worker: str = "w",
    ttl: float = 10,
) -> JobRecord:
    """Lease a job that must be available.

    Args:
        store: Queue.
        worker: Requesting worker.
        ttl: Lease length.

    Returns:
        The leased job.

    Raises:
        AssertionError: When nothing could be leased.

    """
    job: JobRecord | None = store.lease(worker=worker, capacity=BIG, ttl=ttl)
    if job is None:
        msg: str = "expected a leasable job"
        raise AssertionError(msg)
    return job


def test_priority_then_age_decides_order(
    store: SqlJobStore,
    clock: Clock,
) -> None:
    """Higher priority first; equal priority by submission time.

    Args:
        store: Queue.
        clock: Fake clock.

    """
    first: JobRecord = _submit(store=store)
    clock.now = 1.0
    second: JobRecord = _submit(store=store)
    clock.now = 2.0
    urgent: JobRecord = _submit(store=store, priority=9)
    order: list[str] = [_lease(store=store).id for _ in range(3)]
    expect(actual=order, expected=[urgent.id, first.id, second.id])


def test_repeated_idempotency_key_returns_the_same_job(
    store: SqlJobStore,
) -> None:
    """A retried submission does not duplicate work, per owner.

    Args:
        store: Queue.

    """
    one: JobRecord = _submit(store=store, key="k")
    expect(actual=_submit(store=store, key="k").id, expected=one.id)
    check(
        condition=(
            store.submit(
                spec=JobSpec(
                    owner="bob",
                    payload="{}",
                    idempotency_key="k",
                    capacity=SMALL,
                    max_attempts=2,
                ),
            ).id
            != one.id
        ),
        reason="keys must be scoped to the owner",
    )


def test_placement_respects_capacity_and_arch(store: SqlJobStore) -> None:
    """A worker only receives jobs that fit it.

    Args:
        store: Queue.

    """
    _ = _submit(
        store=store,
        need=Capacity(cpus=4.0, memory_mb=128, arch="arm64"),
    )
    _ = _submit(
        store=store,
        need=Capacity(cpus=1.0, memory_mb=128, arch="amd64"),
    )
    expect(
        actual=store.lease(worker="w", capacity=SMALL, ttl=5),
        expected=None,
    )


def test_lease_marks_running_with_a_growing_fence(
    store: SqlJobStore,
    clock: Clock,
) -> None:
    """Each lease increments attempts and the fencing token.

    Args:
        store: Queue.
        clock: Fake clock.

    """
    _ = _submit(store=store)
    first: JobRecord = _lease(store=store, ttl=5)
    expect(
        actual=(first.status, first.attempts, first.fence),
        expected=("running", 1, 1),
    )
    clock.now = 6.0
    second: JobRecord = _lease(store=store, worker="w2")
    expect(actual=(second.attempts, second.fence), expected=(2, 2))


def test_a_stale_worker_is_fenced_out(
    store: SqlJobStore,
    clock: Clock,
) -> None:
    """After reassignment the old holder cannot log, heartbeat or finish.

    Args:
        store: Queue.
        clock: Fake clock.

    """
    _ = _submit(store=store)
    old: JobRecord = _lease(store=store, worker="old", ttl=5)
    clock.now = 6.0
    new: JobRecord = _lease(store=store, worker="new")
    check(
        condition=not store.heartbeat(
            job_id=old.id,
            worker="old",
            fence=old.fence,
            ttl=5,
        ),
        reason="stale heartbeat accepted",
    )
    expect(
        actual=store.append_log(
            job_id=old.id,
            worker="old",
            fence=old.fence,
            text="x",
        ),
        expected=None,
    )
    check(
        condition=not store.complete(
            job_id=old.id,
            worker="old",
            fence=old.fence,
            exit_code=0,
            infrastructure_failure=False,
        ),
        reason="stale completion accepted",
    )
    check(
        condition=store.heartbeat(
            job_id=new.id,
            worker="new",
            fence=new.fence,
            ttl=5,
        ),
        reason="current holder refused",
    )


def test_exhausted_attempts_fail_an_expired_job(
    store: SqlJobStore,
    clock: Clock,
) -> None:
    """A job that keeps losing its lease eventually fails.

    Args:
        store: Queue.
        clock: Fake clock.

    """
    job: JobRecord = _submit(store=store, attempts=1)
    _ = _lease(store=store, ttl=1)
    clock.now = 5.0
    expect(actual=store.lease(worker="w", capacity=BIG, ttl=1), expected=None)
    final: JobRecord | None = store.get(job_id=job.id)
    expect(actual=final.status if final else None, expected=Constants.failed)


def test_only_infrastructure_failures_are_retried(store: SqlJobStore) -> None:
    """A job's own failure is final; a platform failure re-queues.

    Args:
        store: Queue.

    """
    job: JobRecord = _submit(store=store, attempts=3)
    leased: JobRecord = _lease(store=store)
    check(
        condition=store.complete(
            job_id=job.id,
            worker="w",
            fence=leased.fence,
            exit_code=1,
            infrastructure_failure=True,
        ),
        reason="completion refused",
    )
    again: JobRecord | None = store.get(job_id=job.id)
    expect(actual=again.status if again else None, expected=Constants.queued)
    leased = _lease(store=store)
    _ = store.complete(
        job_id=job.id,
        worker="w",
        fence=leased.fence,
        exit_code=1,
        infrastructure_failure=False,
    )
    done: JobRecord | None = store.get(job_id=job.id)
    expect(actual=done.status if done else None, expected=Constants.failed)


def test_success_and_cancellation(store: SqlJobStore) -> None:
    """Zero exit succeeds; cancelling frees and fences the job.

    Args:
        store: Queue.

    """
    ok: JobRecord = _submit(store=store)
    leased: JobRecord = _lease(store=store)
    _ = store.complete(
        job_id=ok.id,
        worker="w",
        fence=leased.fence,
        exit_code=0,
        infrastructure_failure=False,
    )
    fetched: JobRecord | None = store.get(job_id=ok.id)
    expect(
        actual=fetched.status if fetched else None,
        expected=Constants.succeeded,
    )
    check(
        condition=not store.cancel(job_id=ok.id),
        reason="finished job cancelled",
    )
    pending: JobRecord = _submit(store=store)
    check(condition=store.cancel(job_id=pending.id), reason="cancel refused")
    expect(actual=store.get(job_id="missing"), expected=None)


def test_log_cursors_are_absolute_across_trimming(store: SqlJobStore) -> None:
    """Sequence numbers keep growing after old lines are trimmed.

    Args:
        store: Queue.

    """
    _ = _submit(store=store)
    job: JobRecord = _lease(store=store)
    for index in range(5):
        seq: int | None = store.append_log(
            job_id=job.id,
            worker="w",
            fence=job.fence,
            text=f"line {index}",
        )
        expect(actual=seq, expected=index + 1)
    lines, cursor = store.read_logs(job_id=job.id, after=0, limit=10)
    expect(actual=[seq for seq, _ in lines], expected=[3, 4, 5])
    expect(actual=cursor, expected=5)
    empty, same = store.read_logs(job_id=job.id, after=cursor, limit=10)
    expect(actual=empty, expected=[])
    expect(actual=same, expected=5)
    page, _ = store.read_logs(job_id=job.id, after=0, limit=2)
    expect(actual=len(page), expected=2)
    store.close()


class PostgresShim:
    """SQLite behind a connection that speaks the PostgreSQL dialect."""

    def __init__(self) -> None:
        """Open the underlying database and the statement log."""
        self.inner: Connection = connect(
            database=":memory:",
            check_same_thread=False,
        )
        self.inner.row_factory = Row
        self.statements: list[str] = []
        self.commits: int = 0
        self.rollbacks: int = 0

    def execute(
        self,
        sql: str,
        params: tuple[SqlValue, ...] = (),
        /,
    ) -> Cursor:
        """Run a statement, refusing SQLite-style markers.

        Args:
            sql: Statement using ``%s`` markers.
            params: Bound values.

        Returns:
            The result cursor.

        Raises:
            AssertionError: When a ``?`` marker reaches the driver.

        """
        if "?" in sql:
            msg: str = "SQLite marker sent to PostgreSQL"
            raise AssertionError(msg)
        self.statements.append(sql)
        return self.inner.execute(
            sql.replace(" FOR UPDATE SKIP LOCKED", "").replace("%s", "?"),
            params,
        )

    def commit(self) -> None:
        """Commit and count."""
        self.commits += 1
        self.inner.commit()

    def rollback(self) -> None:
        """Roll back and count."""
        self.rollbacks += 1
        self.inner.rollback()

    def close(self) -> None:
        """Close the database."""
        self.inner.close()


def test_postgres_dialect_end_to_end(clock: Clock) -> None:
    """Markers translate, the lease skips locked rows, work commits.

    Args:
        clock: Fake clock.

    """
    shim: PostgresShim = PostgresShim()
    queue: SqlJobStore = open_postgres_store(connection=shim, clock=clock)
    job: JobRecord = _submit(store=queue)
    leased: JobRecord = _lease(store=queue)
    expect(actual=leased.id, expected=job.id)
    check(
        condition=any(
            statement.endswith("FOR UPDATE SKIP LOCKED")
            for statement in shim.statements
        ),
        reason="lease query lacks SKIP LOCKED",
    )
    check(condition=shim.commits > 0, reason="nothing committed")
    queue.close()


def test_a_failure_rolls_the_transaction_back(clock: Clock) -> None:
    """An error inside a transaction is rolled back and re-raised.

    Args:
        clock: Fake clock.

    """
    shim: PostgresShim = PostgresShim()
    queue: SqlJobStore = open_postgres_store(connection=shim, clock=clock)
    shim.inner.execute("DROP TABLE logs")
    with pytest.raises(expected_exception=OperationalError):
        _ = queue.read_logs(job_id="x", after=0, limit=1)
    check(condition=shim.rollbacks == 1, reason="no rollback")
    queue.close()


def test_counts_cover_every_status(store: SqlJobStore) -> None:
    """Unused statuses report zero and used ones their totals.

    Args:
        store: Queue.

    """
    _ = _submit(store=store)
    _ = _submit(store=store)
    _ = _lease(store=store)
    expect(
        actual=store.count_by_status(),
        expected={
            "queued": 1,
            "running": 1,
            "succeeded": 0,
            "failed": 0,
            "cancelled": 0,
        },
    )
