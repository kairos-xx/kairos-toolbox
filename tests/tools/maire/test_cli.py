# Copyright (c) 2026 Project contributors.
"""Tests for the maire command-line interface."""

from __future__ import annotations

import pytest
from maire.cli import build_parser, main
from maire.product import Product

from tests.tools.stationer.helpers import check, expect


def test_bare_run_prints_usage_and_succeeds(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A run without arguments shows how to use the tool.

    Args:
        capsys: Pytest output capture fixture.

    """
    expect(actual=main(arguments=()), expected=0)
    check(
        condition="usage: maire" in capsys.readouterr().out,
        reason="a bare run must print the usage text",
    )


def test_version_flag_reports_the_product_version(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``--version`` prints the name and version, then exits cleanly.

    Args:
        capsys: Pytest output capture fixture.

    """
    with pytest.raises(expected_exception=SystemExit) as raised:
        _ = main(arguments=("--version",))
    expect(actual=raised.value.code, expected=0)
    expect(
        actual=capsys.readouterr().out.strip(),
        expected=f"{Product.name} {Product.version}",
    )


def test_help_flag_exits_cleanly(capsys: pytest.CaptureFixture[str]) -> None:
    """``--help`` documents the command and exits with status zero.

    Args:
        capsys: Pytest output capture fixture.

    """
    with pytest.raises(expected_exception=SystemExit) as raised:
        _ = main(arguments=("--help",))
    expect(actual=raised.value.code, expected=0)
    check(
        condition="reversible steps" in capsys.readouterr().out,
        reason="help must describe what maire does",
    )


def test_unknown_option_is_a_usage_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Unknown options exit with argparse's usage status.

    Args:
        capsys: Pytest output capture fixture.

    """
    with pytest.raises(expected_exception=SystemExit) as raised:
        _ = main(arguments=("--nope",))
    expect(actual=raised.value.code, expected=2)
    check(
        condition="unrecognized arguments" in capsys.readouterr().err,
        reason="the error must name the problem",
    )


def test_parser_program_name_is_the_command() -> None:
    """The parser advertises the public command name."""
    expect(actual=build_parser().prog, expected=Product.command)
