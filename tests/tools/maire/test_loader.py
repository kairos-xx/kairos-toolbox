# Copyright (c) 2026 Project contributors.
"""Test the optional PySide renderer loader."""

from __future__ import annotations

from typing import TYPE_CHECKING

from maire.render import loader
from maire.render.qt import QtRenderer

from tests.tools.stationer.helpers import expect

if TYPE_CHECKING:
    from importlib.machinery import ModuleSpec

    import pytest


def test_loader_returns_none_without_pyside(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The loader reports ``None`` when PySide6 cannot be imported.

    Args:
        monkeypatch: Fixture patching module attributes.

    """

    def missing(*, name: str) -> ModuleSpec | None:
        """Report every optional dependency as absent.

        Args:
            name: Module name being probed.

        Returns:
            Always ``None``.

        """
        _ = name
        return None

    monkeypatch.setattr(target=loader, name="find_spec", value=missing)
    expect(actual=loader.load_qt_renderer(), expected=None)


def test_loader_exposes_the_qt_renderer_when_pyside_exists() -> None:
    """With PySide6 installed the loader exposes the Qt renderer."""
    expect(actual=loader.load_qt_renderer(), expected=QtRenderer)
