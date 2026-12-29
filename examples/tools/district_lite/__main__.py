# Copyright (c) 2026 Project contributors.
"""Execute the district_lite example."""

from importlib import import_module
from pathlib import Path
from sys import path
from types import ModuleType

# The repository root puts tools.<pkg> on the import path; the
# tools directory itself additionally exposes bare-package imports
# (maire, qrpen, local_access) that several tools use
# internally.
_root: Path = Path(__file__).resolve().parents[3]
for _entry in (_root, _root / "tools"):
    if str(object=_entry) not in path:
        path.insert(0, str(object=_entry))
_run: ModuleType = import_module(name="examples.tools.district_lite.run")
if __name__ == "__main__":
    raise SystemExit(_run.main())
