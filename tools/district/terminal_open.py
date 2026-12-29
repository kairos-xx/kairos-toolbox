# Copyright (c) 2026 Project contributors.
"""Open a District attachment in the host's system terminal."""

from __future__ import annotations

from platform import system
from shlex import join
from shutil import which
from subprocess import Popen
from typing import Final


class SystemTerminal:
    """Launch a safe, fixed District attachment command.

    Attributes:
        loopback: Hosts treated as local for terminal launching.

    """

    loopback: Final[frozenset[str]] = frozenset({"127.0.0.1", "::1"})

    @staticmethod
    def open(*, session_id: str, arguments: tuple[str, ...] = ()) -> bool:
        """Open ``district ID`` in the platform's normal terminal.

        Args:
            session_id: Session to attach to.
            arguments: Additional fixed District arguments.

        Returns:
            Whether a terminal launch was attempted.

        """
        command_parts: tuple[str, ...] = ("district", session_id, *arguments)
        command: str = join(split_command=command_parts)
        operating_system: str = system().lower()
        if operating_system == "darwin":
            script: str = (
                'tell application "Terminal" to do script "' + command + '"'
            )
            _ = Popen(args=("osascript", "-e", script))
            return True
        if operating_system == "windows":
            _ = Popen(args=("cmd.exe", "/d", "/s", "/c", "start", "", command))
            return True
        terminal: str | None = next(
            (
                executable
                for name in (
                    "x-terminal-emulator",
                    "gnome-terminal",
                    "konsole",
                )
                if (executable := which(cmd=name)) is not None
            ),
            None,
        )
        if terminal is None:
            return False
        separator: tuple[str, ...] = (
            ("--",) if terminal.endswith("gnome-terminal") else ("-e",)
        )
        _ = Popen(args=(terminal, *separator, *command_parts))
        return True
