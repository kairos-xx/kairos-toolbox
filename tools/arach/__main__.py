# Copyright (c) 2026 Project contributors.
"""Run Arach from ``python -m tools.arach``."""

from __future__ import annotations

from importlib import import_module
from sys import argv
from typing import TYPE_CHECKING

from tools.arach.cli import main

if TYPE_CHECKING:
    from types import ModuleType
if __name__ == "__main__":
    demo: int | None = None
    if "--demo" in argv[1:]:
        examples: ModuleType = import_module(name="examples.tools")
        demo = examples.run_demo(tool="arach", arguments=argv[1:])
    if demo is not None:
        raise SystemExit(demo)
    main()
