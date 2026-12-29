# Copyright (c) 2026 Project contributors.
"""One runnable example per tool, plus the shared ``--demo`` dispatcher.

Every ``tools/<name>`` package with a matching
``examples/tools/<name>/run.py`` exposes the flag through its
``__main__`` entry point: ``python -m tools.<name> --demo`` imports the
example module and calls its ``main()`` in-process — no subprocess is
spawned, so the example shares the caller's interpreter state.
"""

from __future__ import annotations

from importlib import import_module
from pathlib import Path
from sys import argv, path, stderr
from typing import TYPE_CHECKING, Final, final

if TYPE_CHECKING:
    from collections.abc import Sequence
    from types import ModuleType


@final
class Constants:
    """Filesystem locations shared by example dispatch.

    Attributes:
        root: Repository root derived from this file's location.
        tools: Tool packages directory under the root.
        examples: Example packages directory under the root.

    """

    root: Final[Path] = Path(__file__).resolve().parents[2]
    tools: Final[Path] = root / "tools"
    examples: Final[Path] = Path(__file__).resolve().parent


def run_demo(
    *,
    tool: str,
    arguments: Sequence[str] | None = None,
) -> int | None:
    """Run ``examples/tools/<tool>/run.py::main()`` for ``--demo``.

    Args:
        tool: Directory name shared by ``tools/`` and
            ``examples/tools/``.
        arguments: Command-line arguments after the program name;
            ``None`` reads ``sys.argv``.

    Returns:
        The example's exit status when ``--demo`` is the sole argument
        and the example exists, ``2`` when it was requested but is
        missing, and ``None`` when the flag is absent — or combined
        with other arguments — and normal dispatch should continue.

    """
    args: Sequence[str] = tuple(argv[1:]) if arguments is None else arguments
    # Only a sole ``--demo`` runs the example: tools whose CLIs already
    # define their own ``--demo`` (persienne's popup) keep the flag's
    # native meaning whenever other arguments accompany it.
    if tuple(args) != ("--demo",):
        return None
    # Examples import both ``tools.<name>`` packages and bare
    # top-level packages (maire, qrpen, local_access); expose both
    # roots before importing the example module.
    for entry in (Constants.root, Constants.tools):
        text: str = str(object=entry)
        if text not in path:
            path.insert(0, text)
    run_py: Path = Constants.examples / tool / "run.py"
    if not run_py.is_file():
        _ = stderr.write(f"tools.{tool}: no example at {run_py}\n")
        return 2
    module: ModuleType = import_module(name=f"examples.tools.{tool}.run")
    main: object = getattr(module, "main", None)
    if not callable(main):
        _ = stderr.write(f"tools.{tool}: {run_py} has no callable main()\n")
        return 2
    status: object = main()
    return status if isinstance(status, int) else 0
