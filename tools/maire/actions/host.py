# Copyright (c) 2026 Project contributors.
"""The local machine as an install target."""

from __future__ import annotations

from pathlib import Path
from shutil import copy2, copytree, rmtree
from typing import Final, final


@final
class Constants:
    """Fixed values of host installs.

    Attributes:
        executable_mode: Permission bits of executable files.
        plain_mode: Permission bits of other files.

    """

    executable_mode: Final[int] = 0o755
    plain_mode: Final[int] = 0o644


@final
class HostTarget:
    """Install onto the machine maire runs on."""

    @staticmethod
    def exists(*, path: str) -> bool:
        """Report whether a path exists, including a dangling link.

        Args:
            path: Absolute path.

        Returns:
            ``True`` when something is at the path.

        """
        return Path(path).exists() or Path(path).is_symlink()

    @staticmethod
    def place(*, source: Path, destination: str) -> None:
        """Copy a file or tree.

        Args:
            source: Existing path.
            destination: Path that must not exist yet.

        """
        target: Path = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            _ = copytree(src=source, dst=target)
        else:
            _ = copy2(src=source, dst=target)

    @staticmethod
    def write(*, destination: str, text: str, executable: bool) -> None:
        """Create a text file.

        Args:
            destination: Absolute path; parents are created.
            text: File content.
            executable: Whether the file gets the execute bit.

        """
        target: Path = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        _ = target.write_text(data=text, encoding="utf-8")
        target.chmod(
            mode=Constants.executable_mode
            if executable
            else Constants.plain_mode,
        )

    @staticmethod
    def remove(*, path: str) -> None:
        """Delete a file or tree.

        Args:
            path: Absolute path; a missing path is ignored.

        """
        target: Path = Path(path)
        if target.is_dir() and not target.is_symlink():
            rmtree(path=target)
        else:
            target.unlink(missing_ok=True)
