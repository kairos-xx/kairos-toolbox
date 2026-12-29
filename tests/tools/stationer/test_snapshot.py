# Copyright (c) 2026 Project contributors.
"""Tests for the immutable ``lib/`` release snapshots."""

from __future__ import annotations

from json import dumps, loads
from typing import TYPE_CHECKING

import pytest

from tools.stationer.layout import Cell, bin_cell, lib_snapshot, pypi_cell
from tools.stationer.partition.checksums import file_digest, parse_sums
from tools.stationer.snapshot import SnapshotConflictError, write_snapshot

from .helpers import check, expect

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path


def _populate(*, root: Path) -> None:
    """Create a fake ``bin`` tree for ``demo`` 1.2.3 and a newer 1.2.30.

    Args:
        root: Build output root.

    """
    cells: tuple[Cell, ...] = (
        Cell(
            platform_name="linux",
            architecture="amd64",
            abi="glibc",
            kind="tools",
            name="demo",
        ),
        Cell(
            platform_name="macos",
            architecture="arm64",
            abi="native",
            kind="tools",
            name="demo",
        ),
    )
    for cell in cells:
        base: Path = bin_cell(root=root, cell=cell)
        for folder, name in (
            ("pyinstaller", f"demo-1.2.3-{cell.platform_name}"),
            ("installer", f"demo-1.2.3-{cell.platform_name}.pkg"),
            ("pyinstaller", f"demo-1.2.30-{cell.platform_name}"),
        ):
            (base / folder).mkdir(parents=True, exist_ok=True)
            (base / folder / name).write_bytes(data=name.encode())
    wheels: Path = pypi_cell(root=root, kind="tools", name="demo")
    wheels.mkdir(parents=True)
    (wheels / "demo-1.2.3-py3-none-any.whl").write_bytes(data=b"wheel")
    (wheels / "demo-1.2.3.tar.gz").write_bytes(data=b"sdist")
    (wheels / "demo-1.2.30.tar.gz").write_bytes(data=b"other")
    other: Path = bin_cell(
        root=root,
        cell=Cell(
            platform_name="linux",
            architecture="amd64",
            abi="glibc",
            kind="tools",
            name="other",
        ),
    )
    (other / "pyinstaller").mkdir(parents=True)
    (other / "pyinstaller" / "other-1.2.3-linux").write_bytes(data=b"x")
    entries: list[dict[str, str]] = [
        {
            "executable": "bin/linux/amd64/glibc/tools/demo/pyinstaller/"
            "demo-1.2.3-linux",
        },
        {
            "executable": "bin/linux/amd64/glibc/tools/other/pyinstaller/"
            "other-1.2.3-linux",
        },
    ]
    (root / "artifacts.json").write_text(
        data=dumps(obj=entries),
        encoding="utf-8",
    )


def _snapshot(*, root: Path, force: bool = False) -> Path:
    """Write the ``demo`` 1.2.3 snapshot.

    Args:
        root: Build output root.
        force: Replace an existing different snapshot.

    Returns:
        The snapshot directory.

    """
    return write_snapshot(
        root=root,
        kind="tools",
        name="demo",
        version="1.2.3",
        force=force,
    )


def test_snapshot_copies_only_this_projects_version(tmp_path: Path) -> None:
    """Other versions and other projects are not part of the snapshot.

    Args:
        tmp_path: Pytest temporary directory.

    """
    _populate(root=tmp_path)
    snapshot: Path = _snapshot(root=tmp_path)
    expect(
        actual=snapshot,
        expected=lib_snapshot(
            root=tmp_path,
            kind="tools",
            name="demo",
            version="1.2.3",
        ),
    )
    copied: set[str] = {
        path.relative_to(snapshot).as_posix()
        for path in snapshot.rglob(pattern="*")
        if path.is_file()
    }
    expect(
        actual=copied,
        expected={
            "SHA256SUMS.txt",
            "artifacts.json",
            "linux/amd64/glibc/pyinstaller/demo-1.2.3-linux",
            "linux/amd64/glibc/installer/demo-1.2.3-linux.pkg",
            "macos/arm64/native/pyinstaller/demo-1.2.3-macos",
            "macos/arm64/native/installer/demo-1.2.3-macos.pkg",
            "pypi/demo-1.2.3-py3-none-any.whl",
            "pypi/demo-1.2.3.tar.gz",
        },
    )


def test_checksums_cover_every_copied_file(tmp_path: Path) -> None:
    """``SHA256SUMS.txt`` lists each file with its real digest.

    Args:
        tmp_path: Pytest temporary directory.

    """
    _populate(root=tmp_path)
    snapshot: Path = _snapshot(root=tmp_path)
    sums: Mapping[str, str] = parse_sums(
        text=(snapshot / "SHA256SUMS.txt").read_text(encoding="ascii"),
    )
    expect(actual=len(sums), expected=6)
    for name, digest in sums.items():
        expect(actual=file_digest(path=snapshot / name), expected=digest)


def test_report_keeps_only_this_project_and_snapshot_relative_paths(
    tmp_path: Path,
) -> None:
    """``artifacts.json`` is filtered and rewritten relative to the snapshot.

    Args:
        tmp_path: Pytest temporary directory.

    """
    _populate(root=tmp_path)
    snapshot: Path = _snapshot(root=tmp_path)
    entries: list[dict[str, str]] = loads(
        s=(snapshot / "artifacts.json").read_text(encoding="utf-8"),
    )
    expect(
        actual=entries,
        expected=[
            {"executable": "linux/amd64/glibc/pyinstaller/demo-1.2.3-linux"},
        ],
    )


def test_rewriting_identical_content_is_allowed(tmp_path: Path) -> None:
    """A repeated release of unchanged bytes succeeds.

    Args:
        tmp_path: Pytest temporary directory.

    """
    _populate(root=tmp_path)
    first: Path = _snapshot(root=tmp_path)
    expect(actual=_snapshot(root=tmp_path), expected=first)


def test_one_changed_byte_is_a_conflict(tmp_path: Path) -> None:
    """A released version is immutable.

    Args:
        tmp_path: Pytest temporary directory.

    """
    _populate(root=tmp_path)
    _ = _snapshot(root=tmp_path)
    target: Path = (
        bin_cell(
            root=tmp_path,
            cell=Cell(
                platform_name="linux",
                architecture="amd64",
                abi="glibc",
                kind="tools",
                name="demo",
            ),
        )
        / "pyinstaller"
        / "demo-1.2.3-linux"
    )
    target.write_bytes(data=b"changed")
    with pytest.raises(expected_exception=SnapshotConflictError):
        _ = _snapshot(root=tmp_path)


def test_force_replaces_the_snapshot(tmp_path: Path) -> None:
    """The owner can override immutability explicitly.

    Args:
        tmp_path: Pytest temporary directory.

    """
    _populate(root=tmp_path)
    snapshot: Path = _snapshot(root=tmp_path)
    source: Path = (
        bin_cell(
            root=tmp_path,
            cell=Cell(
                platform_name="linux",
                architecture="amd64",
                abi="glibc",
                kind="tools",
                name="demo",
            ),
        )
        / "pyinstaller"
        / "demo-1.2.3-linux"
    )
    source.write_bytes(data=b"changed")
    _ = _snapshot(root=tmp_path, force=True)
    copied: Path = snapshot / "linux/amd64/glibc/pyinstaller/demo-1.2.3-linux"
    expect(actual=copied.read_bytes(), expected=b"changed")


def test_nothing_to_snapshot_is_an_error(tmp_path: Path) -> None:
    """A version with no builds cannot be frozen.

    Args:
        tmp_path: Pytest temporary directory.

    """
    with pytest.raises(expected_exception=FileNotFoundError):
        _ = _snapshot(root=tmp_path)
    check(
        condition=not (tmp_path / "lib").exists(),
        reason="a failed snapshot must leave nothing behind",
    )
