"""Tests for submission ZIP validation."""

from __future__ import annotations

from typing import TYPE_CHECKING
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pytest

from tools.conjure.job_artifacts import ArtifactLimitError
from tools.conjure.job_zip import validate_zip

from .helpers import expect

if TYPE_CHECKING:
    from pathlib import Path


def _zip(*, path: Path, entries: dict[str, bytes], link: str = "") -> Path:
    """Write a ZIP of regular entries and an optional symlink.

    Args:
        path: Directory that receives the archive.
        entries: Names and contents.
        link: Name of a symlink entry to add, if any.

    Returns:
        The archive path.

    """
    target: Path = path / "in.zip"
    with ZipFile(file=target, mode="w", compression=ZIP_DEFLATED) as out:
        for name, data in entries.items():
            out.writestr(zinfo_or_arcname=name, data=data)
        if link:
            info: ZipInfo = ZipInfo(filename=link)
            info.external_attr = 0o120777 << 16
            out.writestr(zinfo_or_arcname=info, data="/etc/passwd")
    return target


def test_a_clean_archive_is_counted(tmp_path: Path) -> None:
    """Valid files are accepted and counted.

    Args:
        tmp_path: Isolated workspace.

    """
    path: Path = _zip(path=tmp_path, entries={"a.py": b"x", "d/b.py": b"y"})
    expect(
        actual=validate_zip(path=path, max_files=5, max_bytes=100),
        expected=2,
    )


def test_garbage_is_not_a_zip(tmp_path: Path) -> None:
    """Non-ZIP bytes are reported as an invalid submission.

    Args:
        tmp_path: Isolated workspace.

    """
    path: Path = tmp_path / "bad.zip"
    path.write_bytes(data=b"not a zip")
    with pytest.raises(expected_exception=ArtifactLimitError, match="valid"):
        _ = validate_zip(path=path, max_files=5, max_bytes=100)


def test_traversal_names_are_rejected(tmp_path: Path) -> None:
    """A member that climbs out of the root is refused.

    Args:
        tmp_path: Isolated workspace.

    """
    path: Path = _zip(path=tmp_path, entries={"../x": b"1"})
    with pytest.raises(expected_exception=ArtifactLimitError, match="Unsafe"):
        _ = validate_zip(path=path, max_files=5, max_bytes=100)


def test_symlinks_are_rejected(tmp_path: Path) -> None:
    """A symlink member is refused.

    Args:
        tmp_path: Isolated workspace.

    """
    path: Path = _zip(path=tmp_path, entries={"a": b"1"}, link="l")
    with pytest.raises(expected_exception=ArtifactLimitError, match="link"):
        _ = validate_zip(path=path, max_files=5, max_bytes=100)


def test_count_and_size_limits(tmp_path: Path) -> None:
    """Too many files or too many bytes fail validation.

    Args:
        tmp_path: Isolated workspace.

    """
    path: Path = _zip(path=tmp_path, entries={"a": b"1", "b": b"2"})
    with pytest.raises(expected_exception=ArtifactLimitError, match="limit"):
        _ = validate_zip(path=path, max_files=1, max_bytes=100)
    with pytest.raises(expected_exception=ArtifactLimitError, match="limit"):
        _ = validate_zip(path=path, max_files=5, max_bytes=1)


def test_zip_bombs_are_rejected(tmp_path: Path) -> None:
    """A tiny archive expanding enormously is refused by ratio.

    Args:
        tmp_path: Isolated workspace.

    """
    path: Path = _zip(path=tmp_path, entries={"z": b"0" * 1_000_000})
    with pytest.raises(expected_exception=ArtifactLimitError, match="limit"):
        _ = validate_zip(path=path, max_files=5, max_bytes=10**9)
