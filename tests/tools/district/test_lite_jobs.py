# Copyright (c) 2026 Project contributors.
"""District lite detached-job tests, run against real processes."""

from __future__ import annotations

from io import StringIO
from json import loads
from sys import executable
from time import monotonic, sleep
from typing import TYPE_CHECKING, Final, final
from unittest.mock import patch

import pytest

from tools.district_lite import jobs
from tools.district_lite.cli import run as lite_run
from tools.district_lite.jobs import JobSpec

from .helpers import check, expect, section

if TYPE_CHECKING:
    from pathlib import Path

    from tools.district_lite.jobs import JsonValue


@final
class Constants:
    """Fixed values of the job tests.

    Attributes:
        runner: Command that re-enters the module as the detached runner.
        deadline: Longest wait for a background job to settle, in seconds.
        poll: Interval between status checks.

    """

    runner: Final[tuple[str, ...]] = (
        executable,
        "-m",
        "tools.district_lite",
        "job",
        "run",
    )
    deadline: Final[float] = 20.0
    poll: Final[float] = 0.05


def _begin(
    *,
    root: Path,
    job_id: str,
    argv: tuple[str, ...],
    timeout: float = 0.0,
) -> None:
    """Start a job with the module runner.

    Args:
        root: Workspace root.
        job_id: Job identifier.
        argv: Command.
        timeout: Time limit in seconds.

    """
    _ = jobs.start(
        root=root,
        job_id=job_id,
        spec=JobSpec(argv=argv, timeout=timeout),
        runner=Constants.runner,
    )


def _settle(*, root: Path, job_id: str, state: str) -> dict[str, JsonValue]:
    """Wait until a job reaches a state.

    Args:
        root: Workspace root.
        job_id: Job identifier.
        state: State to wait for.

    Returns:
        The final status document.

    Raises:
        AssertionError: When the state is not reached in time.

    """
    stop: float = monotonic() + Constants.deadline
    reported: dict[str, JsonValue] = jobs.status(root=root, job_id=job_id)
    while reported.get("state") != state and monotonic() < stop:
        sleep(Constants.poll)
        reported = jobs.status(root=root, job_id=job_id)
    if reported.get("state") != state:
        msg: str = f"job never reached {state}: {reported}"
        raise AssertionError(msg)
    return reported


def _exit(*, report: dict[str, JsonValue]) -> dict[str, object]:
    """Return the exit document of a settled job.

    Args:
        report: A status document in the ``exited`` state.

    Returns:
        The recorded exit document.

    """
    return section(value=report.get("exit"))


def test_output_is_interleaved_and_the_exit_code_recorded(
    tmp_path: Path,
) -> None:
    """Stdout and stderr land in one log and the exit status is kept.

    Args:
        tmp_path: Per-test temporary workspace.

    """
    _begin(
        root=tmp_path,
        job_id="a",
        argv=("sh", "-c", "echo out; echo err >&2; exit 3"),
    )
    report: dict[str, JsonValue] = _settle(
        root=tmp_path,
        job_id="a",
        state="exited",
    )
    log: str = (tmp_path / ".district/jobs/a/output.log").read_text(
        encoding="utf-8",
    )
    expect(actual=_exit(report=report)["code"], expected=3)
    expect(actual=sorted(log.split()), expected=["err", "out"])


def test_a_missing_command_exits_127_with_a_message(tmp_path: Path) -> None:
    """A command that cannot start is recorded, not lost.

    Args:
        tmp_path: Per-test temporary workspace.

    """
    _begin(root=tmp_path, job_id="m", argv=("no-such-binary-xyz",))
    report: dict[str, JsonValue] = _settle(
        root=tmp_path,
        job_id="m",
        state="exited",
    )
    log: str = (tmp_path / ".district/jobs/m/output.log").read_text(
        encoding="utf-8",
    )
    expect(actual=_exit(report=report)["code"], expected=127)
    check(condition="no-such-binary-xyz" in log, reason="error not logged")


def test_the_time_limit_records_124(tmp_path: Path) -> None:
    """A job past its timeout is terminated and flagged.

    Args:
        tmp_path: Per-test temporary workspace.

    """
    _begin(root=tmp_path, job_id="t", argv=("sleep", "30"), timeout=0.3)
    exited: dict[str, object] = _exit(
        report=_settle(root=tmp_path, job_id="t", state="exited"),
    )
    expect(actual=exited["code"], expected=124)
    expect(actual=exited["timed_out"], expected=True)


def test_stop_terminates_the_whole_process_group(tmp_path: Path) -> None:
    """Stopping a job signals its children too and marks it killed.

    Args:
        tmp_path: Per-test temporary workspace.

    """
    _begin(
        root=tmp_path,
        job_id="k",
        argv=("sh", "-c", "sleep 30 & sleep 30; wait"),
    )
    while not (tmp_path / ".district/jobs/k/child.pid").exists():
        sleep(Constants.poll)
    result: dict[str, JsonValue] = jobs.stop(root=tmp_path, job_id="k")
    exited: dict[str, object] = _exit(
        report=_settle(root=tmp_path, job_id="k", state="exited"),
    )
    expect(actual=result["killed"], expected=True)
    expect(actual=exited["killed"], expected=True)
    expect(actual=exited["signal"], expected=15)


def test_stop_forces_a_process_that_ignores_sigterm(tmp_path: Path) -> None:
    """A stubborn command is killed after the grace period.

    Args:
        tmp_path: Per-test temporary workspace.

    """
    _begin(
        root=tmp_path,
        job_id="s",
        argv=("sh", "-c", "trap '' TERM; sleep 30"),
    )
    while not (tmp_path / ".district/jobs/s/child.pid").exists():
        sleep(Constants.poll)
    sleep(0.3)
    _ = jobs.stop(root=tmp_path, job_id="s")
    exited: dict[str, object] = _exit(
        report=_settle(root=tmp_path, job_id="s", state="exited"),
    )
    expect(actual=exited["signal"], expected=9)


def test_stopping_a_finished_or_unknown_job_is_a_noop(tmp_path: Path) -> None:
    """Only a running command is signalled.

    Args:
        tmp_path: Per-test temporary workspace.

    """
    _begin(root=tmp_path, job_id="f", argv=("true",))
    _ = _settle(root=tmp_path, job_id="f", state="exited")
    expect(
        actual=jobs.stop(root=tmp_path, job_id="f"),
        expected={"id": "f", "killed": False},
    )
    expect(
        actual=jobs.stop(root=tmp_path, job_id="ghost"),
        expected={"id": "ghost", "killed": False},
    )


def test_unknown_and_orphaned_jobs_are_reported(tmp_path: Path) -> None:
    """Missing jobs say so; a dead runner without an exit is lost.

    Args:
        tmp_path: Per-test temporary workspace.

    """
    expect(
        actual=jobs.status(root=tmp_path, job_id="none"),
        expected={"id": "none", "state": "missing"},
    )
    orphan: Path = tmp_path / ".district/jobs/lost"
    orphan.mkdir(parents=True)
    _ = (orphan / "runner.pid").write_text(data="2147483646", encoding="utf-8")
    expect(
        actual=jobs.status(root=tmp_path, job_id="lost")["state"],
        expected="lost",
    )


def test_unsafe_requests_are_refused(tmp_path: Path) -> None:
    """Bad ids, escaping directories, empty commands and repeats fail.

    Args:
        tmp_path: Per-test temporary workspace.

    """
    with pytest.raises(expected_exception=ValueError, match="job id"):
        _begin(root=tmp_path, job_id="../x", argv=("true",))
    with pytest.raises(expected_exception=ValueError, match="cwd"):
        _ = jobs.start(
            root=tmp_path,
            job_id="e",
            spec=JobSpec(argv=("true",), cwd=".."),
            runner=Constants.runner,
        )
    with pytest.raises(expected_exception=ValueError, match="command"):
        _begin(root=tmp_path, job_id="n", argv=())
    _begin(root=tmp_path, job_id="d", argv=("true",))
    with pytest.raises(expected_exception=ValueError, match="already exists"):
        _begin(root=tmp_path, job_id="d", argv=("true",))


def test_the_command_runs_in_the_requested_directory(tmp_path: Path) -> None:
    """A relative cwd is honoured.

    Args:
        tmp_path: Per-test temporary workspace.

    """
    (tmp_path / "sub").mkdir()
    _ = jobs.start(
        root=tmp_path,
        job_id="w",
        spec=JobSpec(argv=("pwd",), cwd="sub"),
        runner=Constants.runner,
    )
    _ = _settle(root=tmp_path, job_id="w", state="exited")
    log: str = (tmp_path / ".district/jobs/w/output.log").read_text(
        encoding="utf-8",
    )
    check(condition=log.strip().endswith("sub"), reason=log)


def _cli(*, arguments: tuple[str, ...]) -> tuple[int, str]:
    """Run the ``job`` CLI and capture what it prints.

    Args:
        arguments: Arguments after ``job``.

    Returns:
        The exit status and the standard output text.

    """
    buffer: StringIO = StringIO()
    with (
        patch.object(target=jobs, attribute="stdout", new=buffer),
        patch.object(
            target=jobs,
            attribute="relaunch",
            return_value=Constants.runner,
        ),
    ):
        status: int = jobs.main(arguments=arguments)
    return status, buffer.getvalue()


def test_the_cli_starts_reports_and_stops_jobs(tmp_path: Path) -> None:
    """The ``job`` subcommand prints JSON and signals usage errors.

    Args:
        tmp_path: Per-test temporary workspace.

    """
    root: str = str(object=tmp_path)
    status, printed = _cli(
        arguments=("start", "--root", root, "--id", "c", "--", "true"),
    )
    expect(actual=status, expected=0)
    check(
        condition=isinstance(loads(s=printed), dict),
        reason="start prints JSON",
    )
    _ = _settle(root=tmp_path, job_id="c", state="exited")
    status, printed = _cli(arguments=("status", "--root", root, "--id", "c"))
    expect(actual=status, expected=0)
    check(condition='"state": "exited"' in printed, reason=printed)
    expect(
        actual=_cli(arguments=("stop", "--root", root, "--id", "c"))[0],
        expected=0,
    )
    expect(actual=_cli(arguments=("frobnicate",))[0], expected=2)
    expect(actual=_cli(arguments=())[0], expected=2)
    expect(actual=_cli(arguments=("status", "--root", root))[0], expected=2)
    expect(
        actual=_cli(
            arguments=("start", "--root", root, "--id", "..", "--", "true"),
        )[0],
        expected=2,
    )


def test_lite_delegates_the_job_subcommand(tmp_path: Path) -> None:
    """``district-lite job ...`` reaches the job runner.

    Args:
        tmp_path: Per-test temporary workspace.

    """
    buffer: StringIO = StringIO()
    with patch.object(target=jobs, attribute="stdout", new=buffer):
        status: int = lite_run(
            arguments=(
                "job",
                "status",
                "--root",
                str(object=tmp_path),
                "--id",
                "z",
            ),
            environment={},
            lookup=lambda _name: None,
            execute=lambda _program, _argv, _env: 0,
            create_id=lambda _size: "000000",
        )
    expect(actual=status, expected=0)
    check(condition='"missing"' in buffer.getvalue(), reason=buffer.getvalue())


def test_relaunch_uses_the_module_or_the_program_path(tmp_path: Path) -> None:
    """``-m`` launches name the module; zipapps use ``sys.argv[0]``.

    Args:
        tmp_path: Per-test temporary workspace.

    """
    as_module: tuple[str, ...] = jobs.relaunch()
    expect(actual=as_module[0], expected=executable)
    expect(actual=as_module[-2:], expected=("job", "run"))
    with (
        patch.object(
            target=jobs,
            attribute="modules",
            new=dict[str, object](),
        ),
        patch.object(target=jobs, attribute="argv", new=["/opt/lite.pyz"]),
    ):
        expect(
            actual=jobs.relaunch(),
            expected=(executable, "/opt/lite.pyz", "job", "run"),
        )
    expect(
        actual=jobs.job_directory(root=tmp_path, job_id="ok"),
        expected=tmp_path / ".district" / "jobs" / "ok",
    )


def test_log_reads_bounded_slices_from_an_offset(tmp_path: Path) -> None:
    """``read_log`` returns text, the next offset, and honours the limit.

    Args:
        tmp_path: Per-test temporary workspace.

    """
    _begin(root=tmp_path, job_id="l", argv=("printf", "abcdef"))
    _ = _settle(root=tmp_path, job_id="l", state="exited")
    whole: dict[str, JsonValue] = jobs.read_log(
        root=tmp_path,
        job_id="l",
        offset=0,
        limit=100,
    )
    expect(actual=whole["text"], expected="abcdef")
    expect(actual=whole["next"], expected=6)
    part: dict[str, JsonValue] = jobs.read_log(
        root=tmp_path,
        job_id="l",
        offset=2,
        limit=3,
    )
    expect(actual=part["text"], expected="cde")
    expect(actual=part["next"], expected=5)
    log: Path = jobs.job_directory(root=tmp_path, job_id="l") / "output.log"
    _ = log.write_bytes(data=b"x" * (jobs.Constants.log_limit + 1))
    bounded: dict[str, JsonValue] = jobs.read_log(
        root=tmp_path,
        job_id="l",
        offset=0,
        limit=10**9,
    )
    expect(actual=bounded["next"], expected=jobs.Constants.log_limit)
    expect(
        actual=jobs.read_log(
            root=tmp_path,
            job_id="ghost",
            offset=0,
            limit=10,
        )["text"],
        expected="",
    )
    with pytest.raises(expected_exception=ValueError, match="negative"):
        _ = jobs.read_log(root=tmp_path, job_id="l", offset=-1, limit=1)


def test_the_cli_log_command_prints_json(tmp_path: Path) -> None:
    """``job log`` prints the slice and rejects a negative offset.

    Args:
        tmp_path: Per-test temporary workspace.

    """
    root: str = str(object=tmp_path)
    _begin(root=tmp_path, job_id="c2", argv=("printf", "hi"))
    _ = _settle(root=tmp_path, job_id="c2", state="exited")
    status, printed = _cli(
        arguments=("log", "--root", root, "--id", "c2", "--offset", "1"),
    )
    expect(actual=status, expected=0)
    expect(actual=loads(s=printed)["text"], expected="i")
    expect(
        actual=_cli(
            arguments=("log", "--root", root, "--id", "c2", "--offset", "-5"),
        )[0],
        expected=2,
    )
