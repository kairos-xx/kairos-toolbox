"""Verify packaged District integrations use canonical staging roots."""

from __future__ import annotations

from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import MagicMock

from tests.tools.stationer.helpers import expect
from tools.district.build_backend import staged

if TYPE_CHECKING:
    from types import ModuleType

    import pytest


def test_staged_integration_layout() -> None:
    """Stage real sources and restore the original working directory."""
    original: Path = Path.cwd()
    with staged():
        _staged: Path = Path.cwd()
        expect(
            actual=(
                _staged / "integrations/hook/tools/district/install.py"
            ).is_file(),
            expected=True,
        )
        expect(
            actual=(
                _staged / "integrations/mcp/tools/district/install.py"
            ).is_file(),
            expected=True,
        )
        expect(
            actual=(_staged / "web/monitor/js/metadata.js").is_file(),
            expected=True,
        )
        expect(
            actual=(_staged / "web/monitor/mcp.html").is_file(),
            expected=True,
        )
        expect(
            actual=(_staged / "integrations/mcp/external").exists(),
            expected=False,
        )
        expect(
            actual='"hook" = "integrations/hook"'
            in (_staged / "pyproject.toml").read_text(),
            expected=True,
        )
    expect(actual=Path.cwd(), expected=original)
    expect(actual=_staged.exists(), expected=False)


def test_backend_entrypoints(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Delegate build hooks with absolute isolated artifact destinations.

    Args:
        tmp_path: Artifact output directory.
        monkeypatch: Controlled setuptools backend hooks.

    """
    module: ModuleType = import_module(name="tools.district.build_backend")
    for name in (
        "build_wheel",
        "build_sdist",
        "build_editable",
        "prepare_metadata_for_build_wheel",
        "prepare_metadata_for_build_editable",
    ):
        monkeypatch.setattr(
            target=module.build_meta,
            name=name,
            value=MagicMock(return_value="artifact"),
        )
    expect(
        actual=module.build_wheel(
            wheel_directory=str(object=tmp_path),
            metadata_directory=str(object=tmp_path),
        ),
        expected="artifact",
    )
    expect(
        actual=module.build_sdist(sdist_directory=str(object=tmp_path)),
        expected="artifact",
    )
    expect(
        actual=module.build_editable(wheel_directory=str(object=tmp_path)),
        expected="artifact",
    )
    expect(
        actual=module.prepare_metadata_for_build_wheel(
            metadata_directory=str(object=tmp_path),
        ),
        expected="artifact",
    )
    expect(
        actual=module.prepare_metadata_for_build_editable(
            metadata_directory=str(object=tmp_path),
        ),
        expected="artifact",
    )
