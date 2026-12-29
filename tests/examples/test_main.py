# Copyright (c) 2026 Project contributors.
"""Tests for the aggregate ``examples`` example runner."""

from __future__ import annotations

from importlib import import_module
from io import StringIO
from subprocess import CompletedProcess
from sys import executable
from typing import TYPE_CHECKING, final

from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path
    from types import ModuleType

    from _pytest.monkeypatch import MonkeyPatch


@final
class Spawner:
    """Stands in for ``subprocess.run`` and records the calls.

    Attributes:
        status: Exit status reported for every spawned group.
        calls: ``(args, cwd, check)`` triples passed to the fake
            spawn.

    """

    def __init__(self, *, status: int = 0) -> None:
        """Store the exit status to report.

        Args:
            status: Return code the fake child reports.

        """
        self.status: int = status
        self.calls: list[tuple[list[str], Path, bool]] = []

    def spawn(
        self,
        *,
        args: list[str],
        cwd: Path,
        check: bool,
    ) -> CompletedProcess[list[str]]:
        """Record the spawn arguments and report ``status``.

        Args:
            args: Interpreter command line for the group runner.
            cwd: Working directory the child would inherit.
            check: Whether non-zero exits would raise.

        Returns:
            A completed process carrying the configured status.

        """
        self.calls.append((args, cwd, check))
        return CompletedProcess(args=args, returncode=self.status)


runner: ModuleType = import_module(name="examples.__main__")


def test_main_runs_every_group_without_arguments(
    monkeypatch: MonkeyPatch,
) -> None:
    """No arguments spawns each discovered group with no members.

    Args:
        monkeypatch: Replaces the subprocess spawn.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    spawner: Spawner = Spawner()
    monkeypatch.setattr(target=runner, name="run", value=spawner.spawn)
    status: int = runner.main(arguments=[])
    expect(actual=status, expected=0)
    check(
        condition=spawner.calls
        == [
            (
                [executable, "-m", "examples.tools"],
                runner.Constants.root,
                False,
            ),
        ],
        reason=str(object=spawner.calls),
    )


def test_main_forwards_members_to_the_selected_group(
    monkeypatch: MonkeyPatch,
) -> None:
    """``("tools", "arach", "bowman")`` forwards the member names.

    Args:
        monkeypatch: Replaces the subprocess spawn.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    spawner: Spawner = Spawner()
    monkeypatch.setattr(target=runner, name="run", value=spawner.spawn)
    status: int = runner.main(arguments=("tools", "arach", "bowman"))
    expect(actual=status, expected=0)
    check(
        condition=spawner.calls
        == [
            (
                [executable, "-m", "examples.tools", "arach", "bowman"],
                runner.Constants.root,
                False,
            ),
        ],
        reason=str(object=spawner.calls),
    )


def test_main_rejects_an_unknown_group(
    monkeypatch: MonkeyPatch,
) -> None:
    """An unknown group name exits 2 and lists the choices.

    Args:
        monkeypatch: Captures stderr.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    errors: StringIO = StringIO()
    monkeypatch.setattr(target=runner, name="stderr", value=errors)
    status: int = runner.main(arguments=("no-such-group",))
    expect(actual=status, expected=2)
    check(
        condition="unknown example group: no-such-group" in errors.getvalue(),
        reason=errors.getvalue(),
    )
    check(condition="tools" in errors.getvalue(), reason=errors.getvalue())


def test_main_propagates_a_group_failure(
    monkeypatch: MonkeyPatch,
) -> None:
    """A failing group is summarized and propagated as status 1.

    Args:
        monkeypatch: Replaces the subprocess spawn and captures stderr.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    spawner: Spawner = Spawner(status=1)
    monkeypatch.setattr(target=runner, name="run", value=spawner.spawn)
    errors: StringIO = StringIO()
    monkeypatch.setattr(target=runner, name="stderr", value=errors)
    status: int = runner.main(arguments=[])
    expect(actual=status, expected=1)
    check(
        condition="failed example group(s): tools" in errors.getvalue(),
        reason=errors.getvalue(),
    )


def test_main_runs_a_tools_example_end_to_end() -> None:
    """``python examples tools qrpen`` reaches the real example.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    status: int = runner.main(arguments=("tools", "qrpen"))
    expect(actual=status, expected=0)
