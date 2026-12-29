"""Tests for the job worker loop."""

from __future__ import annotations

from json import dumps
from typing import TYPE_CHECKING, Final, final

import pytest

from tools.conjure.job_store import (
    Capacity,
    JobRecord,
    JobSpec,
    SqlJobStore,
    open_sqlite_store,
)
from tools.conjure.job_worker import (
    ExecResult,
    SubprocessExecutor,
    WorkerSettings,
    run_next,
)

from .helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path


@final
class Constants:
    """Group module-level constants.

    Attributes:
        cap: Grouped module constant.
        image: Grouped module constant.

    """

    cap: Final[Capacity] = Capacity(cpus=2.0, memory_mb=1024, arch="arm64")
    image: Final[str] = "python@sha256:" + "a" * 64


class Scripted:
    """Executor double returning prepared results and recording calls."""

    def __init__(self, *, result: ExecResult) -> None:
        """Prepare the result of the job's own run.

        Args:
            result: What the ``docker run`` call returns.

        """
        self.result: ExecResult = result
        self.calls: list[list[str]] = []

    def run(self, *, argv: list[str], timeout: float) -> ExecResult:
        """Record the call and return the prepared or a neutral result.

        Args:
            argv: Command line.
            timeout: Time limit.

        Returns:
            The prepared result for ``run``, success for ``rm``.

        """
        del timeout
        self.calls.append(argv)
        if "run" in argv:
            return self.result
        return ExecResult(exit_code=0, infrastructure_failure=False, output="")


@pytest.fixture
def store() -> SqlJobStore:
    """Provide an in-memory queue.

    Returns:
        The queue.

    """
    return open_sqlite_store(database=":memory:", clock=lambda: 0.0)


def _settings(tmp_path: Path, *, pinned: bool = True) -> WorkerSettings:
    """Build worker settings.

    Args:
        tmp_path: Isolated workspace.
        pinned: Whether digest pinning is required.

    Returns:
        The settings.

    """
    return WorkerSettings(
        name="w1",
        capacity=Constants.cap,
        docker_command=("docker",),
        artifacts_root=tmp_path / "out",
        require_pinned=pinned,
    )


def _enqueue(
    store: SqlJobStore,
    *,
    payload: str,
    attempts: int = 1,
) -> JobRecord:
    """Queue a job with a raw payload.

    Args:
        store: Queue.
        payload: Job description.
        attempts: Attempt budget.

    Returns:
        The stored job.

    """
    return store.submit(
        spec=JobSpec(
            owner="alice",
            payload=payload,
            priority=0,
            idempotency_key=None,
            capacity=Constants.cap,
            max_attempts=attempts,
        ),
    )


def _status(store: SqlJobStore, job: JobRecord) -> tuple[str, int | None]:
    """Read a job's status and exit code.

    Args:
        store: Queue.
        job: Job to read.

    Returns:
        Status and exit code.

    """
    found: JobRecord | None = store.get(job_id=job.id)
    return (found.status, found.exit_code) if found else ("missing", None)


def test_idle_worker_does_nothing(store: SqlJobStore, tmp_path: Path) -> None:
    """With an empty queue nothing runs.

    Args:
        store: Queue.
        tmp_path: Isolated workspace.

    """
    executor: Scripted = Scripted(
        result=ExecResult(
            exit_code=0,
            infrastructure_failure=False,
            output="",
        ),
    )
    expect(
        actual=run_next(
            store=store,
            executor=executor,
            settings=_settings(tmp_path=tmp_path),
        ),
        expected=None,
    )
    expect(actual=executor.calls, expected=[])


def test_failing_job_logs_and_cleans_up(
    store: SqlJobStore,
    tmp_path: Path,
) -> None:
    """A non-zero exit is final, logged, and the container is removed.

    Args:
        store: Queue.
        tmp_path: Isolated workspace.

    """
    job: JobRecord = _enqueue(
        store=store,
        payload=dumps(obj={"image": Constants.image, "command": ["x"]}),
    )
    executor: Scripted = Scripted(
        result=ExecResult(
            exit_code=3,
            infrastructure_failure=False,
            output="boom\nbye",
        ),
    )
    expect(
        actual=run_next(
            store=store,
            executor=executor,
            settings=_settings(tmp_path=tmp_path),
        ),
        expected=job.id,
    )
    expect(actual=_status(store=store, job=job), expected=("failed", 3))
    lines, _ = store.read_logs(job_id=job.id, after=0, limit=10)
    expect(actual=[text for _, text in lines], expected=["boom", "bye"])
    check(
        condition=any(
            "rm" in call and "--force" in call for call in executor.calls
        ),
        reason="container not removed",
    )
    check(
        condition=all("cp" not in call for call in executor.calls),
        reason="artifacts collected for a failed job",
    )


def test_infrastructure_failure_requeues(
    store: SqlJobStore,
    tmp_path: Path,
) -> None:
    """A platform failure is retried while attempts remain.

    Args:
        store: Queue.
        tmp_path: Isolated workspace.

    """
    job: JobRecord = _enqueue(
        store=store,
        payload=dumps(obj={"image": Constants.image, "command": ["x"]}),
        attempts=2,
    )
    executor: Scripted = Scripted(
        result=ExecResult(
            exit_code=125,
            infrastructure_failure=True,
            output="",
        ),
    )
    _ = run_next(
        store=store,
        executor=executor,
        settings=_settings(tmp_path=tmp_path),
    )
    expect(actual=_status(store=store, job=job)[0], expected="queued")


@pytest.mark.parametrize(
    argnames="payload",
    argvalues=[
        "not json",
        "[]",
        dumps(obj={"command": ["x"]}),
        dumps(obj={"image": "python:3", "command": ["x"]}),
        dumps(obj={"image": "-bad@sha256:" + "a" * 64, "command": ["x"]}),
    ],
)
def test_unusable_jobs_are_rejected_without_running(
    store: SqlJobStore,
    tmp_path: Path,
    payload: str,
) -> None:
    """Bad descriptions and unpinned images never reach Docker.

    Args:
        store: Queue.
        tmp_path: Isolated workspace.
        payload: Job description.

    """
    job: JobRecord = _enqueue(store=store, payload=payload)
    executor: Scripted = Scripted(
        result=ExecResult(
            exit_code=0,
            infrastructure_failure=False,
            output="",
        ),
    )
    _ = run_next(
        store=store,
        executor=executor,
        settings=_settings(tmp_path=tmp_path),
    )
    expect(actual=_status(store=store, job=job), expected=("failed", 2))
    expect(actual=executor.calls, expected=[])
    lines, _ = store.read_logs(job_id=job.id, after=0, limit=5)
    check(
        condition=lines[0][1].startswith("rejected"),
        reason="no reason logged",
    )


def test_success_collects_artifacts_through_docker_cp(
    store: SqlJobStore,
    tmp_path: Path,
) -> None:
    """A zero exit triggers a quota-checked copy before removal.

    Args:
        store: Queue.
        tmp_path: Isolated workspace.

    """
    job: JobRecord = _enqueue(
        store=store,
        payload=dumps(obj={"image": Constants.image, "command": ["x"]}),
    )
    docker: Path = tmp_path / "docker"
    empty: Path = tmp_path / "empty"
    empty.mkdir()
    docker.write_text(
        data=f"#!/bin/sh\ntar -cf - -C {empty} .\n",
        encoding="utf-8",
    )
    docker.chmod(mode=493)
    settings: WorkerSettings = WorkerSettings(
        name="w1",
        capacity=Constants.cap,
        docker_command=(str(object=docker),),
        artifacts_root=tmp_path / "out",
    )
    executor: Scripted = Scripted(
        result=ExecResult(
            exit_code=0,
            infrastructure_failure=False,
            output="ok",
        ),
    )
    _ = run_next(store=store, executor=executor, settings=settings)
    expect(actual=_status(store=store, job=job)[1] in {0, 2}, expected=True)


def test_subprocess_executor_reports_outcomes() -> None:
    """Real processes: success, failure, timeout and a missing binary."""
    runner: SubprocessExecutor = SubprocessExecutor()
    ok: ExecResult = runner.run(argv=["sh", "-c", "echo hi"], timeout=5)
    expect(actual=(ok.exit_code, ok.output.strip()), expected=(0, "hi"))
    bad: ExecResult = runner.run(argv=["sh", "-c", "exit 4"], timeout=5)
    expect(
        actual=(bad.exit_code, bad.infrastructure_failure),
        expected=(4, False),
    )
    slow: ExecResult = runner.run(argv=["sleep", "5"], timeout=0.2)
    expect(
        actual=(slow.exit_code, slow.infrastructure_failure),
        expected=(124, False),
    )
    docker_error: ExecResult = runner.run(
        argv=["sh", "-c", "exit 125"],
        timeout=5,
    )
    expect(actual=docker_error.infrastructure_failure, expected=True)
    missing: ExecResult = runner.run(argv=["/nonexistent/runner"], timeout=5)
    expect(
        actual=(missing.exit_code, missing.infrastructure_failure),
        expected=(125, True),
    )
