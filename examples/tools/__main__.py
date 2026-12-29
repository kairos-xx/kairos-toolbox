# Copyright (c) 2026 Project contributors.
"""Run all (or selected) tool examples as ``python examples/tools``."""

from __future__ import annotations

from pathlib import Path
from subprocess import CompletedProcess, run
from sys import argv, executable, stderr, stdout
from typing import TYPE_CHECKING, Final, final

if TYPE_CHECKING:
    from collections.abc import Sequence


@final
class Constants:
    """Filesystem locations shared by the example runner.

    Attributes:
        tools: Directory holding one example package per tool.
        root: Repository root; the children's working directory so
            ``python -m examples.tools.<name>`` always resolves.

    """

    tools: Final[Path] = Path(__file__).resolve().parent
    root: Final[Path] = Path(__file__).resolve().parents[2]


def available() -> list[str]:
    """List the runnable tool examples.

    Returns:
        Sorted names of ``examples/tools`` children holding a
        ``run.py``.

    """
    return sorted(
        child.name
        for child in Constants.tools.iterdir()
        if child.is_dir() and (child / "run.py").is_file()
    )


def _run_one(*, name: str) -> int:
    """Run one example as ``python -m examples.tools.<name>``.

    Each example runs in its own interpreter so its imports, ``argv``
    parsing and ``sys.path`` setup cannot affect the others, and its
    real exit status is returned even when it crashes.

    Args:
        name: Tool directory under ``examples/tools``.

    Returns:
        The example's exit status; ``1`` when it could not launch.

    """
    try:
        completed: CompletedProcess[bytes] = run(
            args=[executable, "-m", f"examples.tools.{name}"],
            cwd=Constants.root,
            check=False,
        )
    except OSError as error:
        stderr.write(f"examples.tools.{name}: {error}\n")
        return 1
    return completed.returncode


def main(arguments: Sequence[str] = ()) -> int:
    """Run each selected tool example and print a summary.

    Args:
        arguments: Tool names to run; an empty sequence runs every
            discovered example in sorted order.

    Returns:
        ``0`` when every selected example succeeded, ``1`` when any
        failed and ``2`` for unknown example names.

    """
    choices: list[str] = available()
    selected: list[str] = list(arguments) or choices
    if unknown := sorted(set(selected).difference(choices)):
        stderr.write(f"unknown example(s): {', '.join(unknown)}\n")
        stderr.write(f"available examples: {', '.join(choices)}\n")
        return 2
    failures: list[str] = []
    for name in selected:
        stdout.write(f"\n===== examples.tools.{name} =====\n")
        if _run_one(name=name) != 0:
            failures.append(name)
    if failures:
        stderr.write(f"failed example(s): {', '.join(failures)}\n")
        return 1
    stdout.write(f"\n{len(selected)} example(s) completed\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(arguments=argv[1:]))
