# Copyright (c) 2026 Project contributors.
"""A conjure backend as a maire install target.

This is what lets maire install into an environment: its actions call
``exists``/``place``/``write``/``remove`` and this adapter turns them into
backend commands and uploads, whatever the backend is.

Uploaded files can end up owned by a different account than the user
commands run as, so directories are always created by running commands
(``mkdir -p``) and only files are uploaded: the command user then owns
every directory and can delete what is inside it later.
"""

from __future__ import annotations

from pathlib import Path
from shutil import copy2
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Final, final

from tools.maire.actions.base import ActionError

if TYPE_CHECKING:
    from mcp_shipyard.hosting.backend import Backend


@final
class Constants:
    """Fixed values of the adapter.

    Attributes:
        executable_mode: Mode of uploaded executables.
        plain_mode: Mode of other uploaded files.
        timeout_seconds: Longest one backend command may take.

    """

    executable_mode: Final[int] = 0o755
    plain_mode: Final[int] = 0o644
    timeout_seconds: Final[float] = 60.0


@final
class BackendTarget:
    """Install into whatever a backend provides."""

    def __init__(self, *, backend: Backend) -> None:
        """Bind the adapter to a started backend.

        Args:
            backend: Runner commands and uploads go through; the caller
                keeps ownership and closes it.

        """
        self._backend: Backend = backend

    def exists(self, *, path: str) -> bool:
        """Report whether a path exists in the backend.

        Args:
            path: Absolute backend path.

        Returns:
            ``True`` when the path exists.

        """
        return (
            self._backend.run(
                command=("test", "-e", path),
                timeout_seconds=Constants.timeout_seconds,
            ).return_code
            == 0
        )

    def place(self, *, source: Path, destination: str) -> None:
        """Copy a host file or tree into the backend.

        Args:
            source: Existing host path.
            destination: Absolute backend path that must not exist yet.

        """
        if not source.is_dir():
            self._send(source=source, destination=destination)
            return
        members: list[Path] = sorted(source.rglob(pattern="*"))
        folders: list[str] = [
            destination,
            *(
                f"{destination}/{m.relative_to(source).as_posix()}"
                for m in members
                if m.is_dir()
            ),
        ]
        self._run(command=("mkdir", "-p", "--", *folders))
        for member in members:
            if member.is_file():
                self._send(
                    source=member,
                    destination=(
                        f"{destination}"
                        f"/"
                        f"{member.relative_to(source).as_posix()}"
                    ),
                )

    def write(self, *, destination: str, text: str, executable: bool) -> None:
        """Create a text file in the backend.

        Args:
            destination: Absolute backend path.
            text: File content.
            executable: Whether the file gets the execute bit.

        """
        with TemporaryDirectory() as scratch:
            staged: Path = Path(scratch) / "content"
            _ = staged.write_text(data=text, encoding="utf-8")
            staged.chmod(
                mode=Constants.executable_mode
                if executable
                else Constants.plain_mode,
            )
            self._send(source=staged, destination=destination)

    def remove(self, *, path: str) -> None:
        """Delete a path in the backend.

        Args:
            path: Absolute backend path below the install directories.

        Raises:
            ActionError: When the path is not a specific absolute path.

        """
        if not path.startswith("/") or path.rstrip("/") == "":
            msg: str = f"Refusing to remove {path!r}"
            raise ActionError(msg)
        self._run(command=("rm", "-rf", "--", path))

    def _send(self, *, source: Path, destination: str) -> None:
        """Upload one file with readable permissions.

        Args:
            source: Host file.
            destination: Absolute backend file path.

        """
        parent: str = destination.rsplit(sep="/", maxsplit=1)[0] or "/"
        self._run(command=("mkdir", "-p", "--", parent))
        with TemporaryDirectory() as scratch:
            staged: Path = Path(scratch) / source.name
            _ = copy2(src=source, dst=staged)
            staged.chmod(
                mode=Constants.executable_mode
                if source.stat().st_mode & 0o111
                else Constants.plain_mode,
            )
            self._backend.upload(source=staged, destination=destination)

    def _run(self, *, command: tuple[str, ...]) -> None:
        """Run a command that must succeed.

        Args:
            command: Executable and arguments.

        """
        _ = self._backend.run(
            command=command,
            check=True,
            timeout_seconds=Constants.timeout_seconds,
        )
