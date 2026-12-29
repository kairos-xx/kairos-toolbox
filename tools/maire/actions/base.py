# Copyright (c) 2026 Project contributors.
"""The contract of reversible install actions and where they act.

An :class:`Action` applies one step and returns the :class:`Effect` that
undoes it. Actions never touch a machine directly: they act on a
:class:`Target`, so the same steps install onto the local host or, through
a conjure backend, into a container or VM. Paths on a target are POSIX
strings.
"""

from __future__ import annotations

from dataclasses import dataclass
from posixpath import isabs, normpath
from typing import TYPE_CHECKING, Protocol, final

if TYPE_CHECKING:
    from pathlib import Path

    from tools.maire.model import Effect, InstallRequest


class ActionError(RuntimeError):
    """Raised when an action cannot be applied or inverted."""


class Target(Protocol):
    """The filesystem surface install actions act on."""

    def exists(self, *, path: str) -> bool:
        """Report whether a path exists on the target.

        Args:
            path: Absolute target path.

        Returns:
            ``True`` when the path exists.

        """
        ...

    def place(self, *, source: Path, destination: str) -> None:
        """Copy a host file or tree onto the target.

        Args:
            source: Existing host path.
            destination: Absolute target path that must not exist yet;
                its parents are created.

        """
        ...

    def write(self, *, destination: str, text: str, executable: bool) -> None:
        """Create a text file on the target.

        Args:
            destination: Absolute target path; parents are created.
            text: File content.
            executable: Whether the file gets the execute bit.

        """
        ...

    def remove(self, *, path: str) -> None:
        """Delete a file or tree; a missing path is not an error.

        Args:
            path: Absolute target path.

        """
        ...


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Context:
    """What an action needs to run.

    Attributes:
        request: The install being performed.
        target: Where the effects land.
        root: Directory payloads are placed in.
        bin_dir: Directory command aliases are created in.
        interpreter: Python the aliases run.

    """

    request: InstallRequest
    target: Target
    root: str
    bin_dir: str
    interpreter: str = "python3"

    def guard(self, *, path: str) -> str:
        """Confine a path to this install's directories.

        Receipts are read back at uninstall time, so every path an
        inverse acts on is checked again here.

        Args:
            path: Path an action is about to create or remove.

        Returns:
            The normalized path.

        Raises:
            ActionError: When the path is relative, escapes through
                ``..``, or lies outside the payload and alias directories.

        """
        clean: str = normpath(path=path)
        inside: bool = any(
            clean.startswith(f"{base.rstrip('/')}/")
            for base in (self.root, self.bin_dir)
        )
        if not isabs(s=path) or ".." in path.split(sep="/") or not inside:
            msg: str = f"Path outside the install directories: {path}"
            raise ActionError(msg)
        return clean


class Action(Protocol):
    """One reversible install step."""

    @property
    def name(self) -> str:
        """Return the action's stable name, recorded in receipts.

        Returns:
            The name used to find the action again at uninstall.

        """
        ...

    def apply(self, *, context: Context) -> Effect:
        """Perform the step.

        Args:
            context: The install and its target.

        Returns:
            What the inverse needs to undo it.

        """
        ...

    def invert(self, *, effect: Effect, context: Context) -> None:
        """Undo the step; undoing twice is harmless.

        Args:
            effect: The effect :meth:`apply` returned, or an empty one
                when the step was interrupted before it completed.
            context: The install and its target.

        """
        ...
