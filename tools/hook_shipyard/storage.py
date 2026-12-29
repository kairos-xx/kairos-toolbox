"""Protect shared JSON configuration with bounded, atomic local writes."""

from __future__ import annotations

from contextlib import contextmanager
from json import JSONDecodeError, dumps, loads
from os import fsync
from pathlib import Path
from shutil import copy2
from stat import S_IMODE
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING, cast

from .migrations import suffixes

if TYPE_CHECKING:
    from collections.abc import Generator

    from .models import JsonObject, JsonValue


def load(*, path: Path) -> JsonObject:
    """Read an object without normalizing or discarding foreign fields.

    Args:
        path: Explicit operator-selected configuration.

    Returns:
        Original object, or empty object for an absent file.

    Raises:
        ValueError: For symlinks or malformed JSON.
        TypeError: For non-object documents.

    """
    if path.is_symlink():
        msg: str = "Refusing to replace a symlinked hook configuration"
        raise ValueError(msg)
    if not path.exists():
        return {}
    try:
        raw: JsonValue = cast(
            typ="JsonValue",
            val=loads(s=path.read_text(encoding="utf-8")),
        )
    except JSONDecodeError as error:
        msg = "Hook configuration is not valid JSON; refusing to modify it"
        raise ValueError(msg) from error
    if not isinstance(raw, dict):
        msg = "Hook configuration must contain a JSON object"
        raise TypeError(msg)
    return raw


def save(
    *,
    path: Path,
    data: JsonObject,
    backup_suffix: str = ".hook-shipyard-bak",
) -> None:
    """Replace an object atomically, retaining one private original backup.

    Args:
        path: Configuration destination.
        data: Complete preserved document.
        backup_suffix: Consumer-selected compatibility backup filename suffix.

    Raises:
        ValueError: When a destination or backup is a symlink.

    """
    backup: Path = path.with_name(name=path.name + backup_suffix)
    if path.is_symlink() or backup.is_symlink():
        msg: str = "Refusing a symlinked hook destination or backup"
        raise ValueError(msg)
    path.parent.mkdir(parents=True, exist_ok=True)
    mode: int = S_IMODE(path.stat().st_mode) if path.exists() else 0o600
    if path.exists() and not backup.exists():
        _ = copy2(src=path, dst=backup)
        backup.chmod(mode=0o600)
    temporary: Path | None = None
    try:
        with NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            delete=False,
        ) as handle:
            temporary = Path(handle.name)
            _ = handle.write(dumps(obj=data, indent=2, allow_nan=False) + "\n")
            handle.flush()
            fsync(fd=handle.fileno())
        temporary.chmod(mode=mode)
        _ = temporary.replace(target=path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


@contextmanager
def locked(*, path: Path) -> Generator[None]:
    """Serialize cooperating managers without waiting on an abandoned lock.

    Args:
        path: Configuration destination.

    Yields:
        Exclusive access until the caller leaves the context.

    """
    path.parent.mkdir(parents=True, exist_ok=True)
    names: tuple[str, ...] = tuple(
        sorted(
            {
                ".hook-shipyard-lock",
                *suffixes(kind="locks"),
            },
        ),
    )
    owned: list[Path] = []
    try:
        for suffix in names:
            lock: Path = path.with_name(name=path.name + suffix)
            with lock.open(mode="x", encoding="utf-8"):
                owned.append(lock)
        yield
    finally:
        for lock in reversed(owned):
            lock.unlink(missing_ok=True)
