# Copyright (c) 2026
"""Run the Lorybird client and the sole-flag offline demonstration."""

from __future__ import annotations

from importlib import import_module
from pathlib import Path
from sys import argv, path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import ModuleType


def main() -> int:
    """Resolve the same CLI for package or checkout-directory invocation.

    Returns:
        Actual CLI or checkout example status.

    """
    root: Path = Path(__file__).resolve().parents[2]
    if __package__:
        package: str = __package__
    else:
        text: str = str(object=root)
        if text not in path:
            path.insert(0, text)
        package = "tools.lorybird"
    if (
        argv[1:] == ["--demo"]
        and (root / "examples/tools/lorybird/run.py").is_file()
    ):
        examples: ModuleType = import_module(name="examples.tools")
        dispatch: Callable[..., int | None] = examples.run_demo
        result: int | None = dispatch(tool="lorybird", arguments=argv[1:])
        if result is not None:
            return result
    cli: ModuleType = import_module(name=f"{package}.cli")
    entry: Callable[[], int] = cli.main
    return entry()


if __name__ == "__main__":
    raise SystemExit(main())
