# Copyright (c) 2026 Project contributors.
"""Module entry point: ``python -m tools.maire`` or ``python ./tools/maire``.

Run as a directory script there is no package context, so the repository
root is added to ``sys.path`` and the CLI is imported by its full name.
"""

from __future__ import annotations

from importlib import import_module
from pathlib import Path
from sys import argv
from sys import path as sys_path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import ModuleType


def main() -> None:
    """Run the command-line interface.

    Raises:
        SystemExit: Always, with the CLI's exit status.

    """
    package: str = __package__ or ""
    if not package:
        root: str = str(object=Path(__file__).resolve().parents[2])
        if root not in sys_path:
            sys_path.insert(0, root)
        package = "tools.maire"
    if "--demo" in argv[1:]:
        root_demo: str = str(object=Path(__file__).resolve().parents[2])
        if root_demo not in sys_path:
            sys_path.insert(0, root_demo)
        example: ModuleType = import_module(name="examples.tools")
        demo: int | None = example.run_demo(tool="maire", arguments=argv[1:])
        if demo is not None:
            raise SystemExit(demo)
    module: ModuleType = import_module(name=f"{package}.cli")
    raise SystemExit(module.main())


if __name__ == "__main__":
    main()
