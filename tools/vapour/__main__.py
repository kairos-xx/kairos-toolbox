"""Execute Vapour as ``python -m vapour``."""

from __future__ import annotations

from importlib import import_module
from pathlib import Path
from sys import argv, path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import ModuleType
if __name__ == "__main__":
    # ``python -m vapour`` exposes only ``tools/`` on sys.path and direct
    # directory execution only ``tools/vapour``; the shared dispatcher
    # lives under the repository root and the CLI under ``tools/``.
    for entry in Path(__file__).resolve().parents[1:3]:
        text: str = str(object=entry)
        if text not in path:
            path.insert(0, text)
    if "--demo" in argv[1:]:
        examples: ModuleType = import_module(name="examples.tools")
        demo: int | None = examples.run_demo(
            tool="vapour",
            arguments=tuple(argv[1:]),
        )
        if demo is not None:
            raise SystemExit(demo)
    cli: ModuleType = import_module(name=f"{__package__}.cli")
    raise SystemExit(cli.main())
