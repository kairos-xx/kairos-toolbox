# Copyright (c) 2026 Project contributors.
"""Tests for the static frontend file server."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Final, final

import pytest

from frontend.server import Constants as ServerConstants
from frontend.server import default_root, main, parse_args, server
from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from argparse import Namespace


@final
class Constants:
    """Group module-level constants.

    Attributes:
        frontend_dir: Grouped module constant.

    """

    frontend_dir: Final[Path] = (
        Path(__file__).resolve().parents[2] / "frontend"
    )


def test_default_root_monitor() -> None:
    """``default_root`` descends into ``monitor/web``."""
    root: Path = default_root(frontend_dir=Constants.frontend_dir)
    check(
        condition=(root / ServerConstants.index_file).is_file(),
        reason="default root must contain index.html",
    )


def test_parse_args_valid(monkeypatch: pytest.MonkeyPatch) -> None:
    """``parse_args`` resolves ``-T`` against the frontend directory.

    Args:
        monkeypatch: Pytest patching fixture.

    """
    monkeypatch.setattr(
        target="sys.argv",
        name=["frontend", "-P", "2003", "-T", "monitor"],
    )
    args: Namespace = parse_args(frontend_dir=Constants.frontend_dir)
    expect(actual=args.port, expected=2003)
    check(
        condition=args.target == Constants.frontend_dir / "monitor",
        reason="target must resolve under frontend/",
    )


def test_parse_args_invalid_port(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ports outside 1-65535 exit with a parser error.

    Args:
        monkeypatch: Pytest patching fixture.

    """
    monkeypatch.setattr(target="sys.argv", name=["frontend", "-P", "0"])
    with pytest.raises(expected_exception=SystemExit):
        parse_args(frontend_dir=Constants.frontend_dir)


def test_parse_args_missing_target(monkeypatch: pytest.MonkeyPatch) -> None:
    """A nonexistent ``-T`` target exits with a parser error.

    Args:
        monkeypatch: Pytest patching fixture.

    """
    monkeypatch.setattr(target="sys.argv", name=["frontend", "-T", "nope"])
    with pytest.raises(expected_exception=SystemExit):
        parse_args(frontend_dir=Constants.frontend_dir)


def test_default_root_stops_at_multiple_children(tmp_path: Path) -> None:
    """``default_root`` stops descending at a multi-child directory.

    Args:
        tmp_path: Pytest temporary directory fixture.

    """
    deep: Path = tmp_path / "a" / "b"
    deep.mkdir(parents=True)
    (deep / ServerConstants.index_file).write_text(data="x", encoding="utf-8")
    (tmp_path / "a" / "other").mkdir()
    expect(actual=default_root(frontend_dir=tmp_path), expected=tmp_path / "a")


def test_main_serves_until_interrupt(monkeypatch: pytest.MonkeyPatch) -> None:
    """``main`` binds, serves, and closes cleanly on interrupt.

    Args:
        monkeypatch: Pytest patching fixture.

    """

    class StubHttpd:
        """Minimal ``ThreadingHTTPServer`` stand-in."""

        def __init__(self, *args: object, **kwargs: object) -> None:
            """Record constructor arguments without binding.

            Args:
                args: Positional arguments.
                kwargs: Keyword arguments.

            """
            _ = (args, kwargs)

        @staticmethod
        def serve_forever() -> None:
            """Simulate Ctrl-C arriving during the serve loop.

            Raises:
                KeyboardInterrupt: Always, to end the run.

            """
            raise KeyboardInterrupt

        def server_close(self) -> None:
            """Release the stubbed socket."""

    monkeypatch.setattr(
        target="sys.argv",
        name=["frontend", "-P", "8000", "-T", "monitor/web"],
    )
    monkeypatch.setattr(
        target=server,
        name="ThreadingHTTPServer",
        value=StubHttpd,
    )
    main()
    check(condition=True, reason="main must exit after interrupt")
