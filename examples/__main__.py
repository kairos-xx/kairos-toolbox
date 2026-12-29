# Copyright (c) 2026 Project contributors.
"""Run all (or a selected group of) examples as ``python examples``."""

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
        examples: Directory holding one runnable group per category.
        root: Repository root; the children's working directory so
            ``python -m examples.<group>`` always resolves.

    """

    examples: Final[Path] = Path(__file__).resolve().parent
    root: Final[Path] = Path(__file__).resolve().parents[1]


def _groups() -> list[str]:
    """List the runnable example groups.

    Returns:
        Sorted names of ``examples`` children holding a
        ``__main__.py``.

    """
    return sorted(
        child.name
        for child in Constants.examples.iterdir()
        if child.is_dir() and (child / "__main__.py").is_file()
    )


def _run_group(*, group: str, names: Sequence[str]) -> int:
    """Run one example group as ``python -m examples.<group>``.

    Args:
        group: Group directory under ``examples``.
        names: Members inside the group; empty runs all of them.

    Returns:
        The group runner's exit status; ``1`` when it could not
        launch.

    """
    try:
        completed: CompletedProcess[bytes] = run(
            args=[executable, "-m", f"examples.{group}", *names],
            cwd=Constants.root,
            check=False,
        )
    except OSError as error:
        stderr.write(f"examples.{group}: {error}\n")
        return 1
    return completed.returncode


def main(arguments: Sequence[str] = ()) -> int:
    """Run every example group, or one group plus its named members.

    Args:
        arguments: Optional group name followed by member names, e.g.
            ``("tools",)`` or ``("tools", "arach", "bowman")``.

    Returns:
        ``0`` when every selected group succeeded, ``1`` when any
        failed and ``2`` for an unknown group name.

    """
    groups: list[str] = _groups()
    names: Sequence[str] = ()
    if arguments:
        group: str = arguments[0]
        if group not in groups:
            stderr.write(f"unknown example group: {group}\n")
            stderr.write(f"available groups: {', '.join(groups)}\n")
            return 2
        selected: list[str] = [group]
        names = tuple(arguments[1:])
    else:
        selected = groups
    failures: list[str] = []
    status: int = 0
    for name in selected:
        stdout.write(f"\n===== examples.{name} =====\n")
        status = _run_group(group=name, names=names)
        if status != 0:
            failures.append(name)
    if failures:
        stderr.write(f"failed example group(s): {', '.join(failures)}\n")
        # A single selected group is a pure proxy: keep its exit code
        # (2 for usage errors) instead of flattening it to 1.
        return status if len(selected) == 1 else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(arguments=argv[1:]))
