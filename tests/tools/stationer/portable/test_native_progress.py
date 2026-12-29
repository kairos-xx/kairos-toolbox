# Copyright (c) 2026 Project contributors.
"""Test the generated dependency-free bootstrap progress sources."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tools.stationer.portable.native_progress import (
    NativeProgressWindow,
    WindowConfig,
)

from .helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(
    argnames=("width", "height"),
    argvalues=[(100, 190), (480, 100)],
)
def test_window_config_rejects_too_small_geometry(
    width: int,
    height: int,
) -> None:
    """Geometry below the layout minimum is refused.

    Args:
        width: Client width under test.
        height: Client height under test.

    """
    with pytest.raises(expected_exception=ValueError, match="420 by 170"):
        WindowConfig(width=width, height=height)


def test_generate_writes_sources_and_build_docs(tmp_path: Path) -> None:
    """Every platform source and the build guide are generated.

    Args:
        tmp_path: Pytest temporary directory.

    """
    window: NativeProgressWindow = NativeProgressWindow(
        config=WindowConfig(title="Install Demo", status="Preparing Demo"),
    )
    paths: tuple[Path, ...] = window.generate(output_dir=tmp_path / "progress")
    expect(
        actual=sorted(path.name for path in paths),
        expected=["BUILD.md", "common.h", "linux.c", "macos.m", "windows.c"],
    )
    windows_source: str = (tmp_path / "progress" / "windows.c").read_text(
        encoding="utf-8",
    )
    check(
        condition="Install Demo" in windows_source,
        reason="window title was not embedded",
    )
    macos_source: str = (tmp_path / "progress" / "macos.m").read_text(
        encoding="utf-8",
    )
    check(
        condition="Preparing Demo" in macos_source,
        reason="status text was not embedded",
    )


def test_build_documentation_describes_the_control_protocol() -> None:
    """The shipped guide explains serving and shell control."""
    documentation: str = NativeProgressWindow.build_documentation()
    check(
        condition="progress-window --id installer serve" in documentation,
        reason="serve command missing from the build guide",
    )


def test_generate_rejects_non_ascii_window_text(tmp_path: Path) -> None:
    """Windows wide literals require ASCII-compatible text.

    Args:
        tmp_path: Pytest temporary directory.

    """
    window: NativeProgressWindow = NativeProgressWindow(
        config=WindowConfig(title="Instalación"),
    )
    with pytest.raises(expected_exception=ValueError, match="ASCII"):
        _ = window.generate(output_dir=tmp_path / "progress")
