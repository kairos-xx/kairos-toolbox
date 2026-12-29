"""Test the portable installer's private-runtime handoff."""

from __future__ import annotations

from typing import TYPE_CHECKING

from tools.stationer.portable.bootstrap import BootstrapBuilder

from .helpers import check

if TYPE_CHECKING:
    from pathlib import Path

    from tools.stationer.portable.bootstrap import BootstrapAssets


def test_posix_bootstrap_installs_pyside_and_writes_handoff(
    tmp_path: Path,
) -> None:
    """POSIX bootstrap prepares a private GUI runtime.

    Args:
        tmp_path: Pytest temporary directory.

    """
    assets: BootstrapAssets = BootstrapBuilder.generate(
        platform="macos",
        output=tmp_path,
    )
    script: str = assets.hook.read_text(encoding="utf-8")
    for required in (
        "installer-runtime",
        "PySide6",
        "python.path",
        "STATIONER_RESOURCE_PROGRESS_WINDOW",
    ):
        check(
            condition=required in script,
            reason=f"missing {required} in the POSIX hook",
        )
    check(
        condition=(
            BootstrapBuilder.pyside_requirement
            in assets.requirements.read_text(encoding="utf-8")
        ),
        reason="missing pinned PySide requirement",
    )


def test_windows_bootstrap_installs_pyside_and_writes_handoff(
    tmp_path: Path,
) -> None:
    """Windows bootstrap uses the same runtime and handoff contract.

    Args:
        tmp_path: Pytest temporary directory.

    """
    assets: BootstrapAssets = BootstrapBuilder.generate(
        platform="windows",
        output=tmp_path,
    )
    script: str = assets.hook.read_text(encoding="utf-8")
    for required in (
        "installer-runtime",
        "PySide6",
        "python.path",
        "STATIONER_RESOURCE_PROGRESS_WINDOW",
    ):
        check(
            condition=required in script,
            reason=f"missing {required} in the Windows hook",
        )
