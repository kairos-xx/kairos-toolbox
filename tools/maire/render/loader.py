"""Load the optional PySide renderer without importing Qt eagerly."""

from __future__ import annotations

from importlib import import_module
from importlib.util import find_spec
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from types import ModuleType

    from .protocol import Renderer


def load_qt_renderer() -> type[Renderer] | None:
    """Return the PySide renderer when PySide6 is available.

    Returns:
        Renderer class, or ``None`` when the optional GUI is unavailable.

    """
    if find_spec(name="PySide6") is None:
        return None
    module: ModuleType = import_module(name="maire.render.qt")
    return cast(typ="type[Renderer]", val=module.QtRenderer)
