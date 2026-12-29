# Copyright (c) 2026 Project contributors.
"""Tests for the ``python -m tools.stationer`` dispatcher."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from runpy import run_module
from sys import modules
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest

from tools.stationer import __main__ as entry

from .helpers import check, expect

if TYPE_CHECKING:
    from types import ModuleType


@dataclass(slots=True)
class Calls:
    """Record which module the dispatcher loaded and what it passed.

    Attributes:
        modules: Module names requested through ``import_module``.
        arguments: Argument tuples handed to the loaded module.

    """

    modules: list[str] = field(default_factory=list)
    arguments: list[tuple[str, ...]] = field(default_factory=list)


def _dispatch(
    *,
    monkeypatch: pytest.MonkeyPatch,
    arguments: tuple[str, ...],
    status: int = 0,
) -> tuple[Calls, object]:
    """Run ``main`` against fake builder and release modules.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        arguments: Command-line arguments after the program name.
        status: Exit status the fake modules return.

    Returns:
        The recorded calls and the ``SystemExit`` code.

    """
    calls: Calls = Calls()

    def run(*, arguments: tuple[str, ...]) -> int:
        """Record the arguments and return the configured status.

        Args:
            arguments: Arguments the dispatcher forwarded.

        Returns:
            The configured exit status.

        """
        calls.arguments.append(arguments)
        return status

    def fake_import(*, name: str) -> ModuleType:
        """Return a stand-in for the requested module.

        Args:
            name: Dotted module name.

        Returns:
            An object exposing ``main`` and ``Cli.main``.

        """
        calls.modules.append(name)
        return cast(
            typ="ModuleType",
            val=SimpleNamespace(Cli=SimpleNamespace(main=run), main=run),
        )

    monkeypatch.setattr(target=entry, name="import_module", value=fake_import)
    monkeypatch.setattr(
        target=entry,
        name="sys_argv",
        value=["stationer", *arguments],
    )
    with pytest.raises(expected_exception=SystemExit) as raised:
        entry.main()
    return calls, raised.value.code


def test_build_word_routes_to_the_builder_without_the_word(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An explicit ``build`` is accepted and stripped.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """
    calls, code = _dispatch(
        monkeypatch=monkeypatch,
        arguments=("build", "--project", "demo"),
    )
    expect(actual=calls.modules, expected=["tools.stationer.builder"])
    expect(actual=calls.arguments, expected=[("--project", "demo")])
    expect(actual=code, expected=0)


@pytest.mark.parametrize(
    argnames="command",
    argvalues=sorted(entry.Constants.publish_commands),
)
def test_publish_commands_route_to_the_release_cli(
    monkeypatch: pytest.MonkeyPatch,
    command: str,
) -> None:
    """Every publish subcommand selects the release control plane.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        command: Publish subcommand under test.

    """
    calls, _ = _dispatch(monkeypatch=monkeypatch, arguments=(command,))
    expect(actual=calls.modules, expected=["tools.stationer.cli"])
    expect(actual=calls.arguments, expected=[(command,)])


def test_flags_before_a_command_are_skipped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Boolean flags and flag values precede the subcommand harmlessly.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """
    calls, _ = _dispatch(
        monkeypatch=monkeypatch,
        arguments=("--dry-run", "--project", "demo", "plan"),
    )
    expect(actual=calls.modules, expected=["tools.stationer.cli"])


def test_a_flag_value_that_looks_like_a_command_is_not_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``--project plan`` names a project; it is not the ``plan`` command.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """
    calls, _ = _dispatch(
        monkeypatch=monkeypatch,
        arguments=("--project", "plan", "--dry-run"),
    )
    expect(actual=calls.modules, expected=["tools.stationer.builder"])
    expect(
        actual=calls.arguments,
        expected=[("--project", "plan", "--dry-run")],
    )


@pytest.mark.parametrize(
    argnames="arguments",
    argvalues=[(), ("whatever",), ("--only-a-flag",)],
)
def test_everything_else_defaults_to_the_builder(
    monkeypatch: pytest.MonkeyPatch,
    arguments: tuple[str, ...],
) -> None:
    """Bare runs and unknown tokens go to the release builder.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        arguments: Argument tuple under test.

    """
    calls, _ = _dispatch(monkeypatch=monkeypatch, arguments=arguments)
    expect(actual=calls.modules, expected=["tools.stationer.builder"])
    expect(actual=calls.arguments, expected=[arguments])


def test_exit_status_is_propagated(monkeypatch: pytest.MonkeyPatch) -> None:
    """The loaded module's return value becomes the exit status.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """
    _, code = _dispatch(monkeypatch=monkeypatch, arguments=("plan",), status=7)
    expect(actual=code, expected=7)


def test_repository_root_is_added_to_sys_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Running ``python ./tools/stationer`` restores the repository root.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """
    paths: list[str] = []
    monkeypatch.setattr(target=entry, name="sys_path", value=paths)
    _ = _dispatch(monkeypatch=monkeypatch, arguments=())
    root: str = str(object=Path(entry.__file__).resolve().parents[2])
    expect(actual=paths, expected=[root])


def test_module_guard_runs_main(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``python -m tools.stationer --help`` exits cleanly through the guard.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        capsys: Pytest output capture fixture.

    """
    monkeypatch.setattr(
        target=__import__("sys"),
        name="argv",
        value=["x", "--help"],
    )
    monkeypatch.delitem(dic=modules, name="tools.stationer.__main__")
    with pytest.raises(expected_exception=SystemExit) as raised:
        _ = run_module(mod_name="tools.stationer", run_name="__main__")
    expect(actual=raised.value.code, expected=0)
    check(
        condition=bool(capsys.readouterr().out),
        reason="--help must print usage",
    )
