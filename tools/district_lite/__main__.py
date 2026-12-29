# Copyright (c) 2026 Project contributors.
"""Module entry point for the District lite shell and host-token codec."""

from __future__ import annotations

from importlib import import_module
from sys import argv, stderr
from typing import TYPE_CHECKING

from .cli import main as cli_main

if TYPE_CHECKING:
    from types import ModuleType


def main(*, arguments: tuple[str, ...] | None = None) -> int:
    """Run the standalone District lite command.

    Args:
        arguments: Command-line arguments, or ``None`` to use ``sys.argv``.

    Returns:
        Process exit status.

    """
    args: tuple[str, ...] = tuple(argv[1:]) if arguments is None else arguments
    if "--demo" in args:
        # Imported lazily: this module also ships inside the standalone
        # ``client.pyz``, where the repository tree is absent.
        try:
            module: ModuleType = import_module(name="examples.tools")
        except ModuleNotFoundError:
            _ = stderr.write(
                "district-lite: example unavailable outside the repository\n",
            )
            return 2
        status: int | None = module.run_demo(
            tool="district_lite",
            arguments=args,
        )
        if status is not None:
            return status
    return cli_main(arguments=args)


if __name__ == "__main__":
    raise SystemExit(main())
