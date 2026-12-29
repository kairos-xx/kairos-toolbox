# Copyright (c) 2026 Project contributors.
"""Tests for the ``python -m tools.maire`` entry points."""

from __future__ import annotations

from pathlib import Path
from runpy import run_module, run_path
from sys import modules, path
from typing import Final, final

import pytest
from maire import __main__ as entry
from maire.product import Product

from tests.tools.stationer.helpers import check, expect


@final
class Constants:
    """Group module-level constants.

    Attributes:
        package: Grouped module constant.

    """

    package: Final[Path] = Path(entry.__file__).resolve().parent


def test_module_entry_point_runs_the_cli(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``python -m tools.maire --version`` exits cleanly.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        capsys: Pytest output capture fixture.

    """
    monkeypatch.setattr(target="sys.argv", name=["maire", "--version"])
    monkeypatch.delitem(dic=modules, name="maire.__main__", raising=False)
    with pytest.raises(expected_exception=SystemExit) as raised:
        _ = run_module(mod_name="maire", run_name="__main__")
    expect(actual=raised.value.code, expected=0)
    check(
        condition=Product.version in capsys.readouterr().out,
        reason="--version must print the product version",
    )


@pytest.mark.parametrize(
    argnames="state",
    argvalues=["already-listed", "missing"],
)
def test_directory_script_makes_the_repository_root_importable(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    state: str,
) -> None:
    """``python ./tools/maire`` has no package context and fixes its path.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        capsys: Pytest output capture fixture.
        state: Whether the root starts on ``sys.path`` or is missing.

    """
    root: str = str(object=Constants.package.parents[1])
    paths: list[str] = [item for item in path if item != root]
    if state == "already-listed":
        paths.insert(0, root)
    monkeypatch.setattr(target="sys.path", name=paths)
    monkeypatch.setattr(target="sys.argv", name=["maire", "--version"])
    with pytest.raises(expected_exception=SystemExit) as raised:
        _ = run_path(
            path_name=str(object=Constants.package),
            run_name="__main__",
        )
    expect(actual=raised.value.code, expected=0)
    expect(actual=paths.count(root), expected=1)
    check(
        condition=Product.version in capsys.readouterr().out,
        reason="--version must print the product version",
    )


def test_frozen_entry_script_runs_the_installed_package(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The script PyInstaller freezes imports ``maire`` and runs its CLI.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        capsys: Pytest output capture fixture.

    """
    monkeypatch.setattr(target="sys.argv", name=["maire", "--version"])
    with pytest.raises(expected_exception=SystemExit) as raised:
        _ = run_path(
            path_name=str(object=Constants.package / "maire_entry.py"),
            run_name="__main__",
        )
    expect(actual=raised.value.code, expected=0)
    check(
        condition=Product.version in capsys.readouterr().out,
        reason="--version must print the product version",
    )
