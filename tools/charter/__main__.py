# Copyright (c) 2026 Project contributors.
"""Module entry point for ``python -m tools.charter``."""

from __future__ import annotations

from pathlib import Path
from sys import argv, path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import ModuleType
if __package__ in {None, ""}:
    path.insert(0, str(object=Path(__file__).resolve().parents[2]))
if __name__ == "__main__":
    from importlib import import_module

    from tools.charter.cli import main

    demo: int | None = None
    if "--demo" in argv[1:]:
        examples: ModuleType = import_module(name="examples.tools")
        demo = examples.run_demo(tool="charter", arguments=argv[1:])
    raise SystemExit(main() if demo is None else demo)
