# Copyright (c) 2026
"""Exercise the actual offline example and Toolbox CLI entrypoints."""

from __future__ import annotations

import sys
from io import StringIO
from json import loads
from pathlib import Path
from runpy import run_module, run_path
from types import ModuleType
from typing import cast

import pytest

from examples import tools as dispatcher
from examples.tools.lorybird import run
from tools.lorybird import cli


def transcript(*, output: StringIO) -> dict[str, object]:
    """Decode and validate the demonstration's explicitly synthetic receipt.

    Args:
        output: Captured real CLI output.

    Returns:
        Parsed receipt with verified dry-run identification.

    """
    parsed: object = loads(s=output.getvalue())
    if not isinstance(parsed, dict):
        pytest.fail(reason="Demo did not produce a JSON receipt.")
    checked: dict[str, object] = cast(typ="dict[str, object]", val=parsed)
    if (
        checked.get("mode") != "SYNTHETIC_OFFLINE_DRY_RUN"
        or checked.get("guest_execution") != "NOT_RUN"
    ):
        pytest.fail(reason="Demo falsely claims native execution.")
    return checked


def test_installed_demo(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run the actual installed CLI's sole-argument offline demo.

    Args:
        monkeypatch: Pytest scoped replacement fixture.

    """
    output: StringIO = StringIO()
    monkeypatch.setattr(target=cli, name="argv", value=["lorybird", "--demo"])
    monkeypatch.setattr(target=cli, name="stdout", value=output)
    if cli.main() != 0:
        pytest.fail(reason="Actual offline policy demo failed.")
    receipt: dict[str, object] = transcript(output=output)
    if receipt["instance_id"] != "a7c92f10":
        pytest.fail(reason="Synthetic instance identity changed.")
    refused: object = receipt.get("refused")
    if not isinstance(refused, dict) or set(
        cast(typ="dict[str, object]", val=refused),
    ) != {"cross_instance", "outside_exchange"}:
        pytest.fail(reason="Actual negative controls did not both refuse.")


def test_example_runner(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run the same real policy validation via the Toolbox example API.

    Args:
        monkeypatch: Pytest scoped replacement fixture.

    """
    output: StringIO = StringIO()
    monkeypatch.setattr(target=cli, name="stdout", value=output)
    if run.main() != 0:
        pytest.fail(reason="Toolbox example returned an error.")
    transcript(output=output)


def test_example_module(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run the example as a real in-process module without native work.

    Args:
        monkeypatch: Pytest scoped replacement fixture.

    """
    output: StringIO = StringIO()
    monkeypatch.setattr(target=cli, name="stdout", value=output)
    with pytest.raises(expected_exception=SystemExit, match="0"):
        run_module(mod_name="examples.tools.lorybird", run_name="__main__")
    transcript(output=output)


def test_tool_module_demo(monkeypatch: pytest.MonkeyPatch) -> None:
    """Use the real checkout shared demo dispatcher from the tool module.

    Args:
        monkeypatch: Pytest scoped replacement fixture.

    """
    output: StringIO = StringIO()
    monkeypatch.setattr(target=cli, name="stdout", value=output)
    monkeypatch.setattr(target=sys, name="argv", value=["lorybird", "--demo"])
    with pytest.raises(expected_exception=SystemExit, match="0"):
        run_module(mod_name="tools.lorybird", run_name="__main__")
    transcript(output=output)


def test_direct_tool_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise direct checkout path execution, still offline.

    Args:
        monkeypatch: Pytest scoped replacement fixture.

    """
    output: StringIO = StringIO()
    monkeypatch.setattr(target=cli, name="stdout", value=output)
    monkeypatch.setattr(target=sys, name="argv", value=["lorybird", "--demo"])
    entry: Path = Path(cli.__file__).with_name(name="__main__.py")
    with pytest.raises(expected_exception=SystemExit, match="0"):
        run_path(path_name=str(object=entry), run_name="__main__")
    transcript(output=output)


@pytest.mark.parametrize("flag", ["--help", "--version"])
def test_help_version(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    flag: str,
) -> None:
    """Show actual CLI help/version without touching a guest.

    Args:
        capsys: Pytest output capture fixture.
        flag: Explicit option to exercise.
        monkeypatch: Pytest scoped replacement fixture.

    """
    monkeypatch.setattr(target=cli, name="argv", value=["lorybird", flag])
    with pytest.raises(expected_exception=SystemExit, match="0"):
        cli.main()
    output: str = capsys.readouterr().out
    if flag == "--help" and ("--demo" not in output or "Guest" not in output):
        pytest.fail(reason="CLI help does not describe the offline demo.")
    if flag == "--version" and output.strip() != cli.Constants.version:
        pytest.fail(reason="CLI version differs from the source candidate.")


def test_demo_combined_flags_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Refuse a demo combined with an unrelated lifecycle operation.

    Args:
        monkeypatch: Pytest scoped replacement fixture.

    """
    monkeypatch.setattr(
        target=cli,
        name="argv",
        value=["lorybird", "--demo", "--list"],
    )
    with pytest.raises(expected_exception=SystemExit, match="2"):
        cli.main()


def test_demo_dispatcher_scope(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Exercise missing and inactive demo paths without external work.

    Args:
        monkeypatch: Scoped fixture replacing dispatch paths.
        tmp_path: Private synthetic demo root.

    """
    failure_status: int = 2
    output: StringIO = StringIO()
    monkeypatch.setattr(target=dispatcher, name="stderr", value=output)
    monkeypatch.setattr(target=dispatcher, name="path", value=[])
    monkeypatch.setattr(
        target=dispatcher.Constants,
        name="examples",
        value=tmp_path,
    )
    if (
        dispatcher.run_demo(tool="fixture", arguments=["--demo", "--json"])
        is not None
    ):
        pytest.fail(reason="Combined arguments must not trigger the demo.")
    if (
        dispatcher.run_demo(tool="fixture", arguments=["--demo"])
        != failure_status
    ):
        pytest.fail(reason="Missing example did not refuse.")
    if "no example" not in output.getvalue():
        pytest.fail(reason="Missing example diagnostic not recorded.")
    fixture: Path = tmp_path / "fixture"
    fixture.mkdir()
    (fixture / "run.py").touch()
    module: ModuleType = ModuleType(name="fixture")

    def import_fixture(*, name: str) -> ModuleType:
        """Return the non-callable synthetic example module.

        Args:
            name: Exact synthetic import name.

        Returns:
            Inert module without a main function.

        """
        if name != "examples.tools.fixture.run":
            pytest.fail(reason="Unexpected demo import.")
        return module

    monkeypatch.setattr(
        target=dispatcher,
        name="import_module",
        value=import_fixture,
    )
    if (
        dispatcher.run_demo(tool="fixture", arguments=["--demo"])
        != failure_status
    ):
        pytest.fail(reason="Non-callable demo entrypoint did not refuse.")
    if "no callable main()" not in output.getvalue():
        pytest.fail(reason="Invalid example diagnostic not recorded.")
