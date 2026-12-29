# Copyright (c) 2026
"""Exercise the bounded local client without booting or reaching a VM."""

from __future__ import annotations

from base64 import b64encode
from time import time
from typing import TYPE_CHECKING, Final
from uuid import uuid4

import pytest

from tools.lorybird import cli

if TYPE_CHECKING:
    from pathlib import Path

TOKEN: Final[str] = "a" * 64


def test_invalid_descriptor_permissions(tmp_path: Path) -> None:
    """Reject nonprivate session credentials before parsing their bytes.

    Args:
        tmp_path: Isolated test directory.

    """
    path: Path = tmp_path / "session.json"
    _ = path.write_text(data="{}", encoding="utf-8")
    path.chmod(mode=0o644)
    with pytest.raises(expected_exception=ValueError, match="Unsafe"):
        cli.connection(path=path)


def test_reject_symlink_descriptor(tmp_path: Path) -> None:
    """Never follow a connection-file symlink.

    Args:
        tmp_path: Isolated directory.

    """
    source: Path = tmp_path / "source"
    _ = source.write_text(data="{}", encoding="utf-8")
    target: Path = tmp_path / "session.json"
    target.symlink_to(target=source)
    with pytest.raises(expected_exception=OSError, match="symbolic link"):
        cli.connection(path=target)


def test_reject_unknown_and_expired_operations(tmp_path: Path) -> None:
    """Reject operations outside the fixed protocol before opening a socket.

    Args:
        tmp_path: Isolated directory.

    """
    target: cli.Connection = cli.Connection(
        socket_path=tmp_path / "none",
        token=TOKEN,
        session=uuid4(),
        expiry=time() - 1,
    )
    with pytest.raises(expected_exception=ValueError, match="expired"):
        cli.request(target=target, action=cli.Action(operation="status"))
    live: cli.Connection = cli.Connection(
        socket_path=tmp_path / "none",
        token=TOKEN,
        session=uuid4(),
        expiry=time() + 30,
    )
    with pytest.raises(expected_exception=ValueError, match="Unsupported"):
        cli.request(target=live, action=cli.Action(operation="shell"))


def test_png_signature_and_no_overwrite(tmp_path: Path) -> None:
    """Write only a new output and reject an incorrect screenshot signature.

    Args:
        tmp_path: Isolated directory.

    """
    destination: Path = tmp_path / "screenshot.png"
    data: bytes = b"\x89PNG\r\n\x1a\nfixture"
    encoded: str = b64encode(s=data).decode(encoding="ascii")
    if cli.save_png(png=encoded, path=destination) != str(object=destination):
        pytest.fail(reason="Screenshot output path mismatch")
    if destination.read_bytes() != data:
        pytest.fail(reason="Screenshot bytes changed")
    with pytest.raises(expected_exception=FileExistsError):
        cli.save_png(png=encoded, path=destination)
    with pytest.raises(expected_exception=ValueError, match="not a PNG"):
        cli.save_png(png=b64encode(s=b"invalid").decode(), path=destination)


def test_export_native_never_replaces_existing_directory(
    tmp_path: Path,
) -> None:
    """Export only source and leave an existing destination intact.

    Args:
        tmp_path: Isolated directory.

    """
    destination: Path = tmp_path / "native"
    exported: Path = cli.export_native(destination=destination)
    if (
        exported != destination
        or not (destination / "Package.swift").is_file()
    ):
        pytest.fail(reason="Native source export is incomplete")
    with pytest.raises(expected_exception=FileExistsError):
        cli.export_native(destination=destination)
