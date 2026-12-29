# Copyright (c) 2026 MultiTunnel contributors.
"""Restrict native service-manager and inventory subprocess execution."""

from __future__ import annotations

from pathlib import Path
from shutil import which
from subprocess import DEVNULL, CompletedProcess
from typing import TYPE_CHECKING, Final, final

from anyio import fail_after, run_process
from anyio import run as anyio_run

if TYPE_CHECKING:
    from collections.abc import Sequence


@final
class Constants:
    """Approved platform-native commands.

    Attributes:
        executable_allowlist: Approved command basenames for fleet operations.
        max_output_bytes: Maximum native stdout and stderr returned to callers.

    """

    executable_allowlist: Final[frozenset[str]] = frozenset(
        {"docker", "launchctl", "systemctl", "schtasks"},
    )
    max_output_bytes: Final[int] = 1_000_000


def run_native(
    *,
    args: Sequence[str],
    timeout: float = 15.0,
) -> CompletedProcess[str]:
    """Execute an approved native executable with argv, timeout and no shell.

    Args:
        args: Executable name and complete argument vector.
        timeout: Maximum allowed process runtime in seconds.

    Returns:
        Native process status with bounded decoded output.

    Raises:
        ValueError: Unapproved or invalid invocation.
        FileNotFoundError: Native service manager is unavailable.
        TimeoutError: Native command exceeded its configured time budget.

    """
    if (
        not args
        or args[0] not in Constants.executable_allowlist
        or timeout <= 0
    ):
        msg: str = "Unapproved native executable or invalid timeout"
        raise ValueError(msg)
    executable: str | None = which(cmd=args[0])
    if executable is None or not Path(executable).is_absolute():
        msg = f"Native executable not found: {args[0]}"
        raise FileNotFoundError(msg)

    async def invoke() -> CompletedProcess[str]:
        """Execute a previously validated executable without inherited stdin.

        Returns:
            Captured bounded process output and status.

        """
        command: tuple[str, ...] = (executable, *args[1:])
        with fail_after(delay=timeout):
            result: CompletedProcess[bytes] = await run_process(
                command=command,
                stdin=DEVNULL,
                check=False,
            )
        return CompletedProcess(
            args=command,
            returncode=result.returncode,
            stdout=(result.stdout or b"")[: Constants.max_output_bytes].decode(
                encoding="utf-8",
                errors="replace",
            ),
            stderr=(result.stderr or b"")[: Constants.max_output_bytes].decode(
                encoding="utf-8",
                errors="replace",
            ),
        )

    return anyio_run(func=invoke)
