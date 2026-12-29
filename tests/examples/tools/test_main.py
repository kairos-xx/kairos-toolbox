# Copyright (c) 2026 Project contributors.
"""Tests for the aggregate ``examples.tools`` example runner."""

from __future__ import annotations

from importlib import import_module
from io import StringIO
from subprocess import CompletedProcess
from typing import TYPE_CHECKING

from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path
    from types import ModuleType

    from _pytest.monkeypatch import MonkeyPatch
runner: ModuleType = import_module(name="examples.tools.__main__")
spawned: list[tuple[list[str], Path, bool]] = []


def _fake_spawn(
    *,
    args: list[str],
    cwd: Path,
    check: bool,
) -> CompletedProcess[list[str]]:
    """Report a failing child process without spawning anything.

    Args:
        args: Interpreter command line for the example.
        cwd: Working directory the child would inherit.
        check: Whether non-zero exits would raise.

    Returns:
        A completed process with a non-zero status.

    """
    spawned.append((args, cwd, check))
    return CompletedProcess(args=args, returncode=1)


def test_main_runs_every_example_when_no_arguments(
    monkeypatch: MonkeyPatch,
) -> None:
    """An empty selection runs every tool example as a subprocess.

    Args:
        monkeypatch: Captures the runner's own stdout.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    buffer: StringIO = StringIO()
    monkeypatch.setattr(target=runner, name="stdout", value=buffer)
    status: int = runner.main(arguments=[])
    text: str = buffer.getvalue()
    expect(actual=status, expected=0)
    available: list[str] = runner.available()
    for name in available:
        check(condition=f"examples.tools.{name}" in text, reason=text)
    check(
        condition=f"{len(available)} example(s) completed" in text,
        reason=text,
    )


def test_main_runs_only_the_selected_example(
    monkeypatch: MonkeyPatch,
) -> None:
    """A named example runs alone through its own interpreter.

    Args:
        monkeypatch: Captures the runner's own stdout.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    buffer: StringIO = StringIO()
    monkeypatch.setattr(target=runner, name="stdout", value=buffer)
    status: int = runner.main(arguments=("qrpen",))
    text: str = buffer.getvalue()
    expect(actual=status, expected=0)
    check(condition="examples.tools.qrpen" in text, reason=text)
    check(condition="examples.tools.arach" not in text, reason=text)
    check(condition="1 example(s) completed" in text, reason=text)


def test_main_rejects_unknown_example_names(
    monkeypatch: MonkeyPatch,
) -> None:
    """An unknown example name exits 2 and lists the choices.

    Args:
        monkeypatch: Captures stderr.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    errors: StringIO = StringIO()
    monkeypatch.setattr(target=runner, name="stderr", value=errors)
    status: int = runner.main(arguments=("no-such-tool",))
    expect(actual=status, expected=2)
    check(
        condition="unknown example(s): no-such-tool" in errors.getvalue(),
        reason=errors.getvalue(),
    )
    check(condition="arach" in errors.getvalue(), reason=errors.getvalue())


def test_main_reports_a_failing_example(
    monkeypatch: MonkeyPatch,
) -> None:
    """A non-zero child status is summarized and propagated.

    Args:
        monkeypatch: Replaces the subprocess spawn and captures stderr.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    monkeypatch.setattr(target=runner, name="run", value=_fake_spawn)
    errors: StringIO = StringIO()
    monkeypatch.setattr(target=runner, name="stderr", value=errors)
    status: int = runner.main(arguments=("qrpen",))
    expect(actual=status, expected=1)
    check(
        condition="failed example(s): qrpen" in errors.getvalue(),
        reason=errors.getvalue(),
    )
    check(
        condition=spawned[-1][0][1:] == ["-m", "examples.tools.qrpen"],
        reason=str(object=spawned),
    )
