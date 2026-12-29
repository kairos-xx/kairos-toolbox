# Copyright (c) 2026 Project contributors.
"""Upload extraction: formats, quotas and every unsafe member."""

from __future__ import annotations

from io import BytesIO
from tarfile import TarInfo
from tarfile import open as open_tar
from typing import TYPE_CHECKING
from zipfile import ZipFile, ZipInfo

import pytest
from mcp_shipyard.hosting.archive import extract_archive, sniff_format
from mcp_shipyard.hosting.errors import InvalidRequestError

from tests.tools.stationer.helpers import expect

if TYPE_CHECKING:
    from pathlib import Path


def _zip(*, members: dict[str, bytes]) -> bytes:
    """Build a zip archive.

    Args:
        members: Member name to content.

    Returns:
        Archive bytes.

    """
    buffer: BytesIO = BytesIO()
    with ZipFile(file=buffer, mode="w") as bundle:
        for name, content in members.items():
            bundle.writestr(zinfo_or_arcname=name, data=content)
    return buffer.getvalue()


def _tar(*, members: dict[str, bytes], gzipped: bool = False) -> bytes:
    """Build a tar archive.

    Args:
        members: Member name to content.
        gzipped: Whether to compress it.

    Returns:
        Archive bytes.

    """
    buffer: BytesIO = BytesIO()
    with (
        open_tar(fileobj=buffer, mode="w:gz")
        if gzipped
        else open_tar(fileobj=buffer, mode="w")
    ) as bundle:
        for name, content in members.items():
            info: TarInfo = TarInfo(name=name)
            info.size = len(content)
            bundle.addfile(
                tarinfo=info,
                fileobj=BytesIO(initial_bytes=content),
            )
    return buffer.getvalue()


def _extract(*, data: bytes, destination: Path, files: int = 10) -> int:
    """Extract with generous default quotas.

    Args:
        data: Archive bytes.
        destination: Target directory.
        files: File-count ceiling.

    Returns:
        How many files were extracted.

    """
    return extract_archive(
        data=data,
        destination=destination,
        max_files=files,
        max_bytes=1000,
    )


def test_formats_are_sniffed_from_their_magic() -> None:
    """Zip, gzip and plain tar are recognised; anything else is refused."""
    expect(actual=sniff_format(data=_zip(members={"a": b"x"})), expected="zip")
    expect(
        actual=sniff_format(data=_tar(members={"a": b"x"}, gzipped=True)),
        expected="tar",
    )
    expect(
        actual=sniff_format(data=_tar(members={"a": b"x"})),
        expected="tar",
    )
    with pytest.raises(expected_exception=InvalidRequestError):
        _ = sniff_format(data=b"plain text, not an archive")


def test_good_archives_extract_with_their_directories(tmp_path: Path) -> None:
    """Every supported format unpacks files, nested paths included.

    Args:
        tmp_path: Per-test directory.

    """
    members: dict[str, bytes] = {"a.py": b"x = 1\n", "pkg/b.py": b"y = 2\n"}
    for number, data in enumerate(
        iterable=(
            _zip(members=members),
            _tar(members=members),
            _tar(members=members, gzipped=True),
        ),
    ):
        target: Path = tmp_path / f"run{number}"
        expect(actual=_extract(data=data, destination=target), expected=2)
        expect(
            actual=(target / "pkg" / "b.py").read_bytes(),
            expected=b"y = 2\n",
        )


def test_unsafe_members_are_all_refused(tmp_path: Path) -> None:
    """Traversal, absolute paths, links and devices never extract.

    Args:
        tmp_path: Per-test directory.

    """
    link: TarInfo = TarInfo(name="evil")
    link.type = b"2"
    link.linkname = "/etc/passwd"
    buffer: BytesIO = BytesIO()
    with open_tar(fileobj=buffer, mode="w") as bundle:
        bundle.addfile(tarinfo=link)
    hostile: dict[str, bytes] = {
        "zip traversal": _zip(members={"../evil.py": b"x"}),
        "zip absolute": _zip(members={"/etc/evil.py": b"x"}),
        "zip backslash": _zip(members={"..\\evil.py": b"x"}),
        "tar traversal": _tar(members={"../evil.py": b"x"}),
        "tar absolute": _tar(members={"/etc/evil.py": b"x"}),
        "tar symlink": buffer.getvalue(),
    }
    for label, data in hostile.items():
        with pytest.raises(expected_exception=InvalidRequestError):
            _ = _extract(
                data=data,
                destination=tmp_path / label.replace(" ", "_"),
            )


def test_quotas_and_corruption_are_refused(tmp_path: Path) -> None:
    """Too many files, too many bytes and damaged archives are rejected.

    Args:
        tmp_path: Per-test directory.

    """
    many: dict[str, bytes] = {f"f{n}": b"x" for n in range(4)}
    with pytest.raises(expected_exception=InvalidRequestError):
        _ = _extract(
            data=_zip(members=many),
            destination=tmp_path / "a",
            files=2,
        )
    with pytest.raises(expected_exception=InvalidRequestError):
        _ = _extract(
            data=_tar(members=many),
            destination=tmp_path / "b",
            files=2,
        )
    big: dict[str, bytes] = {"big": b"x" * 5000}
    with pytest.raises(expected_exception=InvalidRequestError):
        _ = _extract(data=_zip(members=big), destination=tmp_path / "c")
    with pytest.raises(expected_exception=InvalidRequestError):
        _ = _extract(data=_tar(members=big), destination=tmp_path / "d")
    directory: ZipInfo = ZipInfo(filename="only_a_dir/")
    buffer: BytesIO = BytesIO()
    with ZipFile(file=buffer, mode="w") as bundle:
        bundle.writestr(zinfo_or_arcname=directory, data=b"")
        bundle.writestr(zinfo_or_arcname="ok.py", data=b"1")
    expect(
        actual=_extract(data=buffer.getvalue(), destination=tmp_path / "e"),
        expected=1,
    )
    for damaged in (
        b"PK\x03\x04 truncated",
        _tar(members={"a": b"x"}, gzipped=True)[:30],
    ):
        with pytest.raises(expected_exception=InvalidRequestError):
            _ = _extract(data=damaged, destination=tmp_path / "f")
