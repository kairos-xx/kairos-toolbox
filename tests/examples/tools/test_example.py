# Copyright (c) 2026 Project contributors.
"""Tests for the shared ``examples.tools`` ``--demo`` dispatcher."""

from __future__ import annotations

import subprocess
from io import StringIO
from types import ModuleType, SimpleNamespace
from typing import TYPE_CHECKING, Final, final

import pytest

from examples import tools as example
from examples.tools import run_demo
from tests.tools.stationer.helpers import check

if TYPE_CHECKING:
    from pathlib import Path

    from _pytest.monkeypatch import MonkeyPatch
from examples.tools.bowman import run as bowman_run
from examples.tools.district import run as district_run
from examples.tools.maire import run as maire_run


@final
class Constants:
    """Expected exit statuses used by the dispatcher contract.

    Attributes:
        usage: Usage-error status returned for missing examples.
        ran: Status propagated from a fake example entry point.

    """

    usage: Final[int] = 2
    ran: Final[int] = 3


def test_missing_flag_lets_dispatch_continue() -> None:
    """Return ``None`` so the tool's normal CLI handles other arguments.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    for args in ((), ("--demo", "x"), ("--other",)):
        check(
            condition=run_demo(tool="arach", arguments=args) is None,
            reason="dispatch should continue",
        )


def test_missing_example_reports_usage_error(
    monkeypatch: MonkeyPatch,
) -> None:
    """Return ``2`` with a stderr hint when ``run.py`` does not exist.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    errors: StringIO = StringIO()
    monkeypatch.setattr(target=example, name="stderr", value=errors)
    status: int | None = run_demo(
        tool="no_such_tool",
        arguments=("--demo",),
    )
    check(condition=status == Constants.usage, reason="unexpected status")
    check(
        condition="no example" in errors.getvalue(),
        reason="stderr hint missing",
    )


def test_missing_main_reports_usage_error(
    monkeypatch: MonkeyPatch,
) -> None:
    """Return ``2`` when ``run.py`` lacks a callable ``main``.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    empty: SimpleNamespace = SimpleNamespace()
    errors: StringIO = StringIO()

    def fake_import(*_args: object, **_kwargs: object) -> object:
        """Return a module-shaped object with no ``main``.

        Args:
            _args: Unused positional arguments.
            _kwargs: Unused keyword arguments.

        Returns:
            The empty module stand-in.

        """
        return empty

    monkeypatch.setattr(target=example, name="stderr", value=errors)
    monkeypatch.setattr(
        target=example,
        name="import_module",
        value=fake_import,
    )
    check(
        condition=run_demo(tool="arach", arguments=("--demo",))
        == Constants.usage,
        reason="expected usage error",
    )
    check(
        condition="no callable main" in errors.getvalue(),
        reason="stderr hint missing",
    )


def test_non_callable_main_reports_usage_error(
    monkeypatch: MonkeyPatch,
) -> None:
    """Return ``2`` when ``main`` exists but is not callable.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    fake: SimpleNamespace = SimpleNamespace(main=5)
    errors: StringIO = StringIO()

    def fake_import(*_args: object, **_kwargs: object) -> object:
        """Return a module whose ``main`` is not callable.

        Args:
            _args: Unused positional arguments.
            _kwargs: Unused keyword arguments.

        Returns:
            The module stand-in.

        """
        return fake

    monkeypatch.setattr(target=example, name="stderr", value=errors)
    monkeypatch.setattr(
        target=example,
        name="import_module",
        value=fake_import,
    )
    check(
        condition=run_demo(tool="arach", arguments=("--demo",))
        == Constants.usage,
        reason="expected usage error",
    )
    check(
        condition="no callable main" in errors.getvalue(),
        reason="stderr hint missing",
    )


def test_example_main_runs_in_process(monkeypatch: MonkeyPatch) -> None:
    """Invoke ``run.main()`` directly and propagate its exit status.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    calls: list[str] = []

    def fake_main() -> int:
        """Record an in-process invocation of the example entry point.

        Returns:
            Process exit status.

        """
        calls.append("ran")
        return Constants.ran

    module: SimpleNamespace = SimpleNamespace(main=fake_main)

    def fake_import(*_args: object, **_kwargs: object) -> object:
        """Return the instrumented example module.

        Args:
            _args: Unused positional arguments.
            _kwargs: Unused keyword arguments.

        Returns:
            The module stand-in.

        """
        return module

    monkeypatch.setattr(
        target=example,
        name="import_module",
        value=fake_import,
    )
    status: int | None = run_demo(tool="arach", arguments=("--demo",))
    check(condition=status == Constants.ran, reason="unexpected status")
    check(condition=calls == ["ran"], reason="main was not invoked")


def test_demo_runs_real_example_without_subprocess(
    monkeypatch: MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Run a real example while every subprocess entry point explodes.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        tmp_path: Per-test directory for isolated artifacts.

    Raises:
        AssertionError: If the operation cannot complete.
        RuntimeError: If any subprocess function is invoked.

    """

    def explode(*_args: object, **_kwargs: object) -> None:
        """Raise when a subprocess would be spawned.

        Args:
            _args: Unused positional arguments.
            _kwargs: Unused keyword arguments.

        Raises:
            RuntimeError: Always, to prove no subprocess is spawned.

        """
        msg: str = "subprocess is forbidden for --demo"
        raise RuntimeError(msg)

    monkeypatch.setattr(target=subprocess, name="run", value=explode)
    monkeypatch.setattr(target=subprocess, name="Popen", value=explode)
    monkeypatch.setattr(
        target=bowman_run.Constants,
        name="artifacts",
        value=tmp_path,
    )
    status: int | None = run_demo(tool="bowman", arguments=("--demo",))
    check(condition=status == 0, reason="unexpected status")
    check(
        condition=(tmp_path / "audit.jsonl").is_file(),
        reason="artifact missing",
    )


def test_district_entrypoint_routes_demo(
    monkeypatch: MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Route ``district --demo`` through its ``main()`` entry point.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        tmp_path: Per-test directory for isolated artifacts.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    module: ModuleType = example.import_module(
        name="tools.district.__main__",
    )
    monkeypatch.setattr(
        target=district_run.Constants,
        name="artifacts",
        value=tmp_path,
    )
    status: int = module.main(arguments=("--demo",))
    check(condition=status == 0, reason="unexpected status")
    check(
        condition=(tmp_path / "activity.db").is_file(),
        reason="artifact missing",
    )


def test_normal_arguments_pass_through_unchanged(
    monkeypatch: MonkeyPatch,
) -> None:
    """Leave normal tool invocation untouched when ``--demo`` is absent.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    seen: list[str] = []

    def unexpected(*_args: object, **_kwargs: object) -> object:
        """Record an import attempt that must never happen.

        Args:
            _args: Unused positional arguments.
            _kwargs: Unused keyword arguments.

        Returns:
            Never reached; records the attempt.

        """
        seen.append("imported")
        return SimpleNamespace()

    monkeypatch.setattr(target=example, name="import_module", value=unexpected)
    check(
        condition=run_demo(tool="arach", arguments=("--demo", "--shell"))
        is None,
        reason="combined --demo must keep the tool's native meaning",
    )
    check(condition=seen == [], reason="import should not run")
    check(
        condition=run_demo(tool="arach", arguments=()) is None,
        reason="dispatch should continue",
    )


def test_bowman_main_runs_demo(
    monkeypatch: MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Run ``tools.bowman --demo`` through its ``main()`` entry point.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        tmp_path: Per-test directory for isolated artifacts.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    module: ModuleType = example.import_module(name="tools.bowman.__main__")
    monkeypatch.setattr(
        target=module,
        name="argv",
        value=["tools.bowman", "--demo"],
    )
    monkeypatch.setattr(
        target=bowman_run.Constants,
        name="artifacts",
        value=tmp_path,
    )
    with pytest.raises(expected_exception=SystemExit) as raised:
        module.main()
    check(condition=raised.value.code == 0, reason="unexpected status")
    check(
        condition=(tmp_path / "audit.jsonl").is_file(),
        reason="artifact missing",
    )


def test_bowman_main_delegates_to_cli_without_demo(
    monkeypatch: MonkeyPatch,
) -> None:
    """Delegate non-demo arguments to :mod:`tools.bowman.cli`.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    module: ModuleType = example.import_module(name="tools.bowman.__main__")
    monkeypatch.setattr(target=module, name="argv", value=["tools.bowman"])
    with pytest.raises(expected_exception=SystemExit) as raised:
        module.main()
    check(
        condition=raised.value.code == Constants.usage,
        reason="unexpected status",
    )


def test_local_access_main_runs_demo(monkeypatch: MonkeyPatch) -> None:
    """Run ``tools.local_access --demo`` through ``main()``.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    module: ModuleType = example.import_module(
        name="tools.local_access.__main__",
    )
    monkeypatch.setattr(
        target=module,
        name="argv",
        value=["tools.local_access", "--demo"],
    )
    with pytest.raises(expected_exception=SystemExit) as raised:
        module.main()
    check(condition=raised.value.code == 0, reason="unexpected status")


def test_local_access_main_reports_usage_without_demo(
    monkeypatch: MonkeyPatch,
) -> None:
    """Report the usage hint when ``--demo`` is absent.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    module: ModuleType = example.import_module(
        name="tools.local_access.__main__",
    )
    errors: StringIO = StringIO()
    monkeypatch.setattr(
        target=module,
        name="argv",
        value=["tools.local_access"],
    )
    monkeypatch.setattr(target=module, name="stderr", value=errors)
    with pytest.raises(expected_exception=SystemExit) as raised:
        module.main()
    check(
        condition=raised.value.code == Constants.usage,
        reason="unexpected status",
    )
    check(condition="--demo" in errors.getvalue(), reason="hint missing")


def test_maire_main_runs_demo(
    monkeypatch: MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Run ``tools.maire --demo`` through its ``main()`` entry point.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        tmp_path: Per-test directory for isolated artifacts.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    module: ModuleType = example.import_module(name="tools.maire.__main__")
    monkeypatch.setattr(
        target=module,
        name="argv",
        value=["tools.maire", "--demo"],
    )
    monkeypatch.setattr(
        target=maire_run.Constants,
        name="artifacts",
        value=tmp_path,
    )
    with pytest.raises(expected_exception=SystemExit) as raised:
        module.main()
    check(condition=raised.value.code == 0, reason="unexpected status")
    check(
        condition=(tmp_path / "payload" / "example").exists(),
        reason="artifact missing",
    )


def test_maire_main_dispatches_cli_without_demo(
    monkeypatch: MonkeyPatch,
) -> None:
    """Dispatch to the real CLI when ``--demo`` is absent.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    module: ModuleType = example.import_module(name="tools.maire.__main__")
    cli: SimpleNamespace = SimpleNamespace(main=lambda: 0)

    def fake_import(*_args: object, **_kwargs: object) -> object:
        """Return the instrumented CLI module.

        Args:
            _args: Unused positional arguments.
            _kwargs: Unused keyword arguments.

        Returns:
            The CLI stand-in.

        """
        return cli

    monkeypatch.setattr(
        target=module,
        name="argv",
        value=["tools.maire", "install"],
    )
    monkeypatch.setattr(target=module, name="import_module", value=fake_import)
    with pytest.raises(expected_exception=SystemExit) as raised:
        module.main()
    check(condition=raised.value.code == 0, reason="unexpected status")
