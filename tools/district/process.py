# Copyright (c) 2026 Project contributors.
"""Run child processes without shell interpretation."""

from __future__ import annotations

from subprocess import CompletedProcess
from subprocess import run as _run
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path


class Constants:
    """Process-runner constants.

    Attributes:
        text_encoding: Text encoding.

    """

    text_encoding: Final[str] = "utf-8"


def run(
    *,
    args: tuple[str, ...],
    check: bool,
    capture_output: bool = False,
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> CompletedProcess[str]:
    """Execute an argument vector directly and optionally capture output.

    Args:
        args: Args.
        check: Check.
        capture_output: Capture output.
        cwd: Working directory for the child, when not the current one.
        env: Environment for the child, when not the inherited one.

    Returns:
        The resulting value.

    Raises:
        ValueError: When the operation cannot complete.

    """
    if not args:
        msg: str = "Process argument vector cannot be empty."
        raise ValueError(msg)
    return _run(
        args=args,
        check=check,
        capture_output=capture_output,
        text=True,
        encoding=Constants.text_encoding,
        cwd=cwd,
        env=env,
    )
