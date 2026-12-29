# Copyright (c) 2026 Project contributors.
"""Tests for the qrpen command-line interface."""

from __future__ import annotations

from io import StringIO
from runpy import run_module
from typing import TYPE_CHECKING

import pytest
from qrpen import cli
from qrpen.cli import Cli, main

from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def out(monkeypatch: pytest.MonkeyPatch) -> StringIO:
    """Swap the CLI's stdout for an in-memory buffer.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Returns:
        The captured stdout buffer.

    """
    buffer: StringIO = StringIO()
    monkeypatch.setattr(target=cli, name="sys_stdout", value=buffer)
    return buffer


def test_cli_size(out: StringIO) -> None:
    """``--size`` prints the viewport dimensions instead of the code.

    Args:
        out: In-memory stdout buffer.

    """
    expect(
        actual=Cli.run(arguments=["hello", "--mode", "svg", "--size"]),
        expected=0,
    )
    check(
        condition="viewport" in out.getvalue(),
        reason="--size must report the rendered viewport",
    )


def test_cli_terminal(out: StringIO) -> None:
    """A plain run draws a framed QR block on stdout.

    Args:
        out: In-memory stdout buffer.

    """
    expect(
        actual=Cli.run(arguments=["hello", "--no-color", "--frame"]),
        expected=0,
    )
    check(
        condition="┌" in out.getvalue(),
        reason="--frame must draw the frame's top edge",
    )


def test_cli_hook(out: StringIO) -> None:
    """The hook format emits the session display instruction.

    Args:
        out: In-memory stdout buffer.

    """
    expect(
        actual=Cli.run(
            arguments=["hello", "--mode", "hook", "--instruction", "Read me"],
        ),
        expected=0,
    )
    check(
        condition="SESSION START" in out.getvalue(),
        reason="hook output must begin with the session instruction",
    )


def test_cli_files(tmp_path: Path) -> None:
    """Each file format writes its artifact to ``--output-file``.

    Args:
        tmp_path: Pytest temporary directory fixture.

    """
    svg: Path = tmp_path / "x.svg"
    png: Path = tmp_path / "x.png"
    txt: Path = tmp_path / "x.txt"
    for fmt, path in (("svg", svg), ("png", png), ("txt", txt)):
        expect(
            actual=Cli.run(
                arguments=[
                    "hello",
                    "--mode",
                    fmt,
                    "--output-file",
                    str(object=path),
                ],
            ),
            expected=0,
        )
    check(
        condition="viewBox" in svg.read_text(),
        reason="svg files must carry a viewBox",
    )
    check(
        condition=png.read_bytes().startswith(b"\x89PNG"),
        reason="png files must carry the PNG signature",
    )
    check(
        condition=bool(txt.read_text()),
        reason="txt files must not be empty",
    )


def test_cli_settings_flag(out: StringIO) -> None:
    """``--settings`` prints the loaded configuration as JSON.

    Args:
        out: In-memory stdout buffer.

    """
    expect(actual=Cli.run(arguments=["--settings"]), expected=0)
    out_str: str = out.getvalue()
    check(
        condition='"shared"' in out_str and '"modes"' in out_str,
        reason="--settings must dump shared and mode tables",
    )


def test_cli_missing_content_errors() -> None:
    """Omitting the content argument exits with a parser error."""
    with pytest.raises(expected_exception=SystemExit):
        Cli.run(arguments=[])


def test_cli_binary_without_file_errors() -> None:
    """Binary formats without ``--output-file`` raise ``SystemExit``."""
    with pytest.raises(
        expected_exception=SystemExit,
        match="binary output requires --output-file",
    ):
        Cli.run(arguments=["hello", "--mode", "png"])


def test_cli_main_entrypoint(
    out: StringIO,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``main`` forwards ``sys.argv`` into ``Cli.run``.

    Args:
        out: In-memory stdout buffer.
        monkeypatch: Pytest patching fixture.

    """
    monkeypatch.setattr(target="sys.argv", name=["qrpen", "hi", "--no-color"])
    expect(actual=main(), expected=0)
    check(
        condition=out.getvalue().strip() != "",
        reason="main must render the code to stdout",
    )


def test_cli_without_pyproject_config(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Runs without a ``pyproject.toml`` fall back to built-in defaults.

    Args:
        tmp_path: Pytest temporary directory fixture.
        monkeypatch: Pytest patching fixture.

    """
    monkeypatch.chdir(path=tmp_path)
    expect(actual=Cli.run(arguments=["hi", "--no-color"]), expected=0)


def test_main_module_entrypoint(
    out: StringIO,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``python -m qrpen`` delegates to ``main`` and exits zero.

    Args:
        out: In-memory stdout buffer.
        monkeypatch: Pytest patching fixture.

    """
    monkeypatch.setattr(target="sys.argv", name=["qrpen", "hi", "--no-color"])
    with pytest.raises(expected_exception=SystemExit) as raised:
        run_module(mod_name="qrpen", run_name="__main__")
    expect(actual=raised.value.code, expected=0)
    check(
        condition=out.getvalue().strip() != "",
        reason="the module entrypoint must render the code",
    )
