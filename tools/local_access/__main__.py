# Copyright (c) 2026 Project contributors.
"""Module entry point for ``python -m tools.local_access``.

Local-access is a library; the only direct command is ``--demo``, which
runs the bundled example under ``examples/tools/local_access/``.
"""

from __future__ import annotations

from importlib import import_module
from pathlib import Path
from sys import argv, path, stderr
from textwrap import dedent
from typing import TYPE_CHECKING, Final, final

if TYPE_CHECKING:
    from types import ModuleType


@final
class Constants:
    """Grouped module constants.

    Attributes:
        usage: Usage-error exit status.

    """

    usage: Final[int] = 2


def main() -> None:
    """Run the bundled example or report how to invoke it.

    Raises:
        SystemExit: Always, with the example's or usage status.

    """
    # ``python -m local_access`` exposes only ``tools/`` on sys.path and
    # direct directory execution only ``tools/local_access``; the shared
    # dispatcher lives under the repository root.
    for entry in Path(__file__).resolve().parents[1:3]:
        text: str = str(object=entry)
        if text not in path:
            path.insert(0, text)
    demo: int | None = None
    if "--demo" in argv[1:]:
        examples: ModuleType = import_module(name="examples.tools")
        demo = examples.run_demo(tool="local_access", arguments=argv[1:])
    if demo is None:
        _ = stderr.write(
            dedent(
                text="""\
    tools.local_access is a library; pass --demo to run its example.
    """,
            ),
        )
        demo = Constants.usage
    raise SystemExit(demo)


if __name__ == "__main__":
    main()
