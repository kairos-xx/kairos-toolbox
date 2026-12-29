"""Entry point so ``python frontend`` starts the static file server.

Executes ``server.py`` as ``__main__``; command-line arguments such as
``-P``/``-T`` pass straight through to its ``argparse`` parser.
"""

from pathlib import Path
from runpy import run_path

run_path(
    path_name=str(object=Path(__file__).resolve().with_name(name="server.py")),
    run_name="__main__",
)
