"""Run Persienne from ``python -m tools.persienne``."""

from __future__ import annotations

from importlib import import_module
from sys import argv
from typing import TYPE_CHECKING

from tools.persienne.core import main

if TYPE_CHECKING:
    from types import ModuleType
if __name__ == "__main__":
    # A sole ``--demo`` runs the bundled example; persienne's own
    # ``--demo`` (built-in popup) keeps its meaning when combined with
    # other arguments — the dispatcher returns ``None`` for those.
    demo: int | None = None
    if "--demo" in argv[1:]:
        examples: ModuleType = import_module(name="examples.tools")
        demo = examples.run_demo(tool="persienne", arguments=argv[1:])
    if demo is not None:
        raise SystemExit(demo)
    main()
