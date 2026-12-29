# Copyright (c) 2026 Project contributors.
"""Module entry point for ``python -m tools.bowman``.

``--demo`` runs the bundled example under ``examples/tools/bowman/``;
any other arguments are forwarded to :mod:`tools.bowman.cli`, the full
command-line interface over the Bowman public API.
"""

from __future__ import annotations

from importlib import import_module
from pathlib import Path
from sys import argv, path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import ModuleType


def main() -> None:
    """Dispatch to the bundled example or the Bowman CLI.

    Raises:
        SystemExit: Always, with the example's or CLI's status.

    """
    # ``python -m bowman`` exposes only ``tools/`` on sys.path and direct
    # directory execution only ``tools/bowman``; the shared dispatcher
    # and sibling modules live under the repository root and ``tools/``.
    for entry in Path(__file__).resolve().parents[1:3]:
        text: str = str(object=entry)
        if text not in path:
            path.insert(0, text)
    arguments: list[str] = argv[1:]
    if "--demo" in arguments:
        examples: ModuleType = import_module(name="examples.tools")
        demo: int | None = examples.run_demo(
            tool="bowman",
            arguments=arguments,
        )
        if demo is not None:
            raise SystemExit(demo)
    cli: ModuleType = import_module(name="tools.bowman.cli")
    raise SystemExit(cli.main(arguments=arguments))


if __name__ == "__main__":
    main()
