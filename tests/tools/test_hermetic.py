# Copyright (c) 2026 Project contributors.
"""Tests for the sandbox that keeps tests off the real machine."""

from __future__ import annotations

from os import environ, pathsep
from pathlib import Path
from subprocess import CompletedProcess, run
from sys import executable
from textwrap import dedent
from typing import TYPE_CHECKING, Final

import pytest

from tests.tools.hermetic import (
    CommandGuard,
    Constants,
    RealMachineAccessError,
    machine_snapshot,
)
from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from collections.abc import Mapping
SHA256_HEX_LENGTH: Final[int] = 64
REPOSITORY: Final[Path] = Path(__file__).resolve().parents[2]
CONFTEST: Final[str] = dedent(
    text="""
    from tests.conftest import (
        pytest_addoption,
        pytest_collection_modifyitems,
        pytest_configure,
    )
    from tests.tools.conftest import command_guard, sandbox_machine
    """,
)


def _run_inner(
    *,
    pytester: pytest.Pytester,
    monkeypatch: pytest.MonkeyPatch,
    arguments: tuple[str, ...] = (),
) -> pytest.RunResult:
    """Run a nested pytest session that can import this repository.

    Args:
        pytester: Pytest helper that runs a nested session.
        monkeypatch: Monkeypatch.
        arguments: Extra command-line arguments.

    Returns:
        The nested session's result.

    """
    monkeypatch.setenv(name="PYTHONPATH", value=str(object=REPOSITORY))
    return pytester.runpytest_subprocess(*arguments, "-p", "no:cacheprovider")


def test_home_is_sandboxed(sandbox_machine: Path) -> None:
    """``Path.home()`` points into the throwaway tree.

    Args:
        sandbox_machine: Root of the throwaway machine.

    """
    home: Path = Path.home()
    check(
        condition=home.is_relative_to(sandbox_machine),
        reason=f"{home} is outside {sandbox_machine}",
    )


@pytest.mark.parametrize(
    argnames="name",
    argvalues=[
        "HOME",
        "USERPROFILE",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_CACHE_HOME",
        "XDG_STATE_HOME",
        "APPDATA",
        "LOCALAPPDATA",
        "TMPDIR",
    ],
)
def test_user_directories_are_sandboxed(
    sandbox_machine: Path,
    name: str,
) -> None:
    """Every variable that names a user directory is redirected.

    Args:
        sandbox_machine: Root of the throwaway machine.
        name: Environment variable under test.

    """
    value: str | None = environ.get(name)
    check(
        condition=value is not None
        and Path(value).is_relative_to(sandbox_machine),
        reason=f"{name}={value!r} is not under {sandbox_machine}",
    )


def test_path_starts_with_the_sandbox_bin(sandbox_machine: Path) -> None:
    """The sandbox ``bin`` comes first and the interpreter stays reachable.

    Args:
        sandbox_machine: Root of the throwaway machine.

    """
    entries: list[str] = environ["PATH"].split(sep=pathsep)
    expect(actual=entries[0], expected=str(object=sandbox_machine / "bin"))
    check(
        condition=str(object=Path(executable).parent) in entries,
        reason="the interpreter directory must stay on PATH",
    )


@pytest.mark.parametrize(
    argnames="command",
    argvalues=sorted(Constants.forbidden_commands),
)
def test_real_command_is_refused(command: str) -> None:
    """A command that changes the machine never starts.

    Args:
        command: Program name from the refusal list.

    """
    with pytest.raises(expected_exception=RealMachineAccessError):
        _ = run(args=[command, "--version"], check=False)


@pytest.mark.parametrize(
    argnames="program",
    argvalues=["/usr/bin/sudo", "C:\\Windows\\System32\\REG.EXE", "./Docker"],
)
def test_path_and_suffix_variants_are_refused(program: str) -> None:
    """Directories, upper case and ``.exe`` suffixes do not hide a command.

    Args:
        program: Program path as a caller might write it.

    """
    with pytest.raises(expected_exception=RealMachineAccessError):
        _ = run(args=[program], check=False)


def test_shell_command_strings_are_scanned() -> None:
    """A refused command inside a shell string is still refused."""
    guard: CommandGuard = CommandGuard()
    guard.arm()
    with pytest.raises(expected_exception=RealMachineAccessError):
        guard.check(
            event="subprocess.Popen",
            arguments=(
                "/bin/sh",
                ["/bin/sh", "-c", "echo ready && launchctl list"],
                None,
                None,
            ),
        )
    guard.check(
        event="subprocess.Popen",
        arguments=("/bin/sh", ["/bin/sh", "-c", "echo ready"], None, None),
    )


def test_os_system_commands_are_scanned() -> None:
    """``os.system`` events (bytes or text) go through the same guard."""
    guard: CommandGuard = CommandGuard()
    guard.arm()
    for command in (b"systemctl status", "sudo ls"):
        with pytest.raises(expected_exception=RealMachineAccessError):
            guard.check(event="os.system", arguments=(command,))
    guard.check(event="os.system", arguments=(b"echo fine",))


def test_the_interpreter_still_runs() -> None:
    """Commands the suite needs are not blocked."""
    result: CompletedProcess[str] = run(
        args=[executable, "-c", "print('ok')"],
        capture_output=True,
        text=True,
        check=True,
    )
    expect(actual=result.stdout.strip(), expected="ok")


def test_a_disarmed_guard_lets_everything_through() -> None:
    """Disarming is explicit and reversible."""
    guard: CommandGuard = CommandGuard()
    guard.disarm()
    arguments: tuple[object, ...] = (None, ["sudo"], None, None)
    guard.check(event="subprocess.Popen", arguments=arguments)
    guard.arm()
    with pytest.raises(expected_exception=RealMachineAccessError):
        guard.check(event="subprocess.Popen", arguments=arguments)


def test_unrelated_audit_events_are_ignored() -> None:
    """Only process-starting events are inspected."""
    guard: CommandGuard = CommandGuard()
    guard.arm()
    guard.check(event="open", arguments=("sudo", "r", 0))


def test_snapshot_detects_a_single_changed_byte(tmp_path: Path) -> None:
    """Changing one byte of one file changes the snapshot.

    Args:
        tmp_path: Pytest temporary directory.

    """
    target: Path = tmp_path / "a" / "file.txt"
    target.parent.mkdir()
    target.write_bytes(data=b"hello")
    before: Mapping[str, str] = machine_snapshot(root=tmp_path)
    target.write_bytes(data=b"hellO")
    after: Mapping[str, str] = machine_snapshot(root=tmp_path)
    check(condition=before != after, reason="a changed byte went unnoticed")
    expect(actual=set(before), expected=set(after))


def test_snapshot_is_equal_for_identical_trees(tmp_path: Path) -> None:
    """Two reads of an untouched tree agree.

    Args:
        tmp_path: Pytest temporary directory.

    """
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "f").write_bytes(data=b"x")
    expect(
        actual=machine_snapshot(root=tmp_path),
        expected=machine_snapshot(root=tmp_path),
    )


def test_snapshot_records_directories_and_links(tmp_path: Path) -> None:
    """Empty directories and links are part of the state.

    Args:
        tmp_path: Pytest temporary directory.

    """
    (tmp_path / "empty").mkdir()
    (tmp_path / "real").write_bytes(data=b"x")
    (tmp_path / "link").symlink_to(target="real")
    rows: Mapping[str, str] = machine_snapshot(root=tmp_path)
    expect(actual=rows["empty"], expected="dir")
    expect(actual=rows["link"], expected="link:real")
    check(
        condition=len(rows["real"]) == SHA256_HEX_LENGTH,
        reason="files record SHA-256",
    )


def test_snapshot_of_a_missing_root_is_empty(tmp_path: Path) -> None:
    """A tree that does not exist yet has an empty snapshot.

    Args:
        tmp_path: Pytest temporary directory.

    """
    expect(actual=dict(machine_snapshot(root=tmp_path / "nope")), expected={})


def test_marked_tests_are_skipped_without_the_flag(
    pytester: pytest.Pytester,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``real_machine`` tests are skipped unless the owner opts in.

    Args:
        pytester: Pytest helper that runs a nested session.
        monkeypatch: Monkeypatch.

    """
    pytester.makeconftest(source=CONFTEST)
    pytester.makepyfile(
        test_inner=dedent(
            text="""
            import pytest

            @pytest.mark.real_machine
            def test_marked():
                raise AssertionError("must not run")
            """,
        ),
    )
    result: pytest.RunResult = _run_inner(
        pytester=pytester,
        monkeypatch=monkeypatch,
    )
    result.assert_outcomes(skipped=1)


def test_flag_runs_marked_tests_with_the_guard_disarmed(
    pytester: pytest.Pytester,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``--real-machine`` runs them; the home stays sandboxed.

    Args:
        pytester: Pytest helper that runs a nested session.
        monkeypatch: Monkeypatch.

    """
    pytester.makeconftest(source=CONFTEST)
    pytester.makepyfile(
        test_inner=dedent(
            text="""
            import os
            from pathlib import Path

            import pytest

            @pytest.mark.real_machine
            def test_marked(command_guard, sandbox_machine):
                assert not command_guard.armed
                assert Path.home().is_relative_to(sandbox_machine)

            def test_unmarked(command_guard):
                assert command_guard.armed
            """,
        ),
    )
    result: pytest.RunResult = _run_inner(
        pytester=pytester,
        monkeypatch=monkeypatch,
        arguments=("--real-machine",),
    )
    result.assert_outcomes(passed=2)


def test_the_sandbox_never_leaks_between_tests(
    pytester: pytest.Pytester,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A file written in one test is absent in the next.

    Args:
        pytester: Pytest helper that runs a nested session.
        monkeypatch: Monkeypatch.

    """
    pytester.makeconftest(source=CONFTEST)
    pytester.makepyfile(
        test_inner=dedent(
            text="""
            from pathlib import Path

            def test_a_writes():
                (Path.home() / "leak.txt").write_text("x", encoding="utf-8")

            def test_b_sees_a_clean_home():
                assert not (Path.home() / "leak.txt").exists()
            """,
        ),
    )
    result: pytest.RunResult = _run_inner(
        pytester=pytester,
        monkeypatch=monkeypatch,
    )
    result.assert_outcomes(passed=2)
