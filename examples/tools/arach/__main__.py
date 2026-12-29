# Copyright (c) 2026 Project contributors.
"""Run the Arach dual-server demonstration."""

from importlib import import_module
from pathlib import Path
from sys import path
from types import ModuleType

_root: Path = Path(__file__).resolve().parents[3]
if str(object=_root) not in path:
    path.insert(0, str(object=_root))
_run: ModuleType = import_module(name="examples.tools.arach.run")
if __name__ == "__main__":
    raise SystemExit(_run.main())
