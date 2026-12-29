"""Own private native-registration writes, backups and cooperative locks."""

from __future__ import annotations

from contextlib import contextmanager
from os import O_CREAT, O_EXCL, O_WRONLY, close, fsync
from os import open as open_file
from pathlib import Path
from stat import S_IMODE
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING, Final, final

if TYPE_CHECKING:
    from collections.abc import Generator


@final
class Constants:
    """Bound native client configuration reads.

    Attributes:
        config_bytes: Maximum native file size.

    """

    config_bytes: Final[int] = 8 * 1024 * 1024


def read(*, path: Path) -> str:
    """Read bounded configuration text without following a file symlink.

    Args:
        path: Explicit native configuration or ownership sidecar.

    Returns:
        Original text, or an empty string for an absent file.

    Raises:
        ValueError: When a path is linked, oversized or not a regular file.

    """
    if path.is_symlink() or (
        path.exists()
        and (
            not path.is_file() or path.stat().st_size > Constants.config_bytes
        )
    ):
        msg: str = "Native configuration must be a bounded regular file"
        raise ValueError(msg)
    return path.read_text(encoding="utf-8") if path.exists() else ""


def write(
    *,
    path: Path,
    text: str,
    expected: str | None = None,
    backup: bool = False,
) -> None:
    """Replace a file atomically, refusing observed non-cooperating writes.

    Args:
        path: Configuration destination.
        text: Complete validated replacement text.
        expected: Required previous contents for a configuration replacement.
        backup: Keep the first private original configuration backup.

    Raises:
        ValueError: When configuration changed or a destination is linked.

    """
    current: str = read(path=path)
    if expected is not None and current != expected:
        msg: str = "Native configuration changed during installation; retry"
        raise ValueError(msg)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if backup and path.exists():
        original: Path = path.with_name(name=path.name + ".mcp-shipyard-bak")
        if original.is_symlink():
            msg = "Refusing a linked native configuration backup"
            raise ValueError(msg)
        if not original.exists():
            write(path=original, text=current)
    mode: int = S_IMODE(path.stat().st_mode) if path.exists() else 0o600
    temporary: Path | None = None
    try:
        with NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            delete=False,
        ) as stream:
            temporary = Path(stream.name)
            _ = stream.write(text)
            stream.flush()
            fsync(fd=stream.fileno())
        temporary.chmod(mode=mode)
        if expected is not None and read(path=path) != expected:
            msg = "Native configuration changed during installation; retry"
            raise ValueError(msg)
        _ = temporary.replace(target=path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


@contextmanager
def locked(*, path: Path) -> Generator[None]:
    """Serialize cooperating native installers without stealing busy locks.

    Args:
        path: Native configuration whose private sidecar is locked.

    Yields:
        Exclusive ownership of the cooperative installer lock.

    """
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock: Path = path.with_name(name=path.name + ".mcp-shipyard-lock")
    descriptor: int = open_file(
        path=lock,
        flags=O_CREAT | O_EXCL | O_WRONLY,
        mode=0o600,
    )
    close(fd=descriptor)
    try:
        yield
    finally:
        lock.unlink()
