# Copyright (c) 2026 Project contributors.
"""Freeze one release of one project into ``lib/<kind>/<name>/<version>``.

A snapshot is an immutable copy of the project's ``bin`` outputs for one
version, with a ``SHA256SUMS.txt`` and an ``artifacts.json`` whose paths
are relative to the snapshot. Writing the same bytes again is allowed;
writing different bytes is a conflict unless the owner forces it.
"""

from __future__ import annotations

from json import dumps, loads
from re import Pattern, escape
from re import compile as re_compile
from shutil import copy2, rmtree
from typing import TYPE_CHECKING, Final, final

from tools.stationer.layout import Constants as LayoutConstants
from tools.stationer.layout import bin_root, lib_snapshot, pypi_root
from tools.stationer.partition.checksums import file_digest, write_sums

if TYPE_CHECKING:
    from pathlib import Path

    from tools.stationer.layout import Kind


@final
class Constants:
    """Group the fixed snapshot file names.

    Attributes:
        sums_name: Checksum manifest written into every snapshot.
        report_name: Report file read from the root and written filtered.
        partial_suffix: Suffix of the directory a snapshot is staged in.
        path_keys: Report fields that hold a path.

    """

    sums_name: Final[str] = "SHA256SUMS.txt"
    report_name: Final[str] = "artifacts.json"
    partial_suffix: Final[str] = ".partial"
    path_keys: Final[tuple[str, ...]] = ("executable", "installer", "pyz")


class SnapshotConflictError(Exception):
    """Raised when a released version would change."""


def _mentions(*, file_name: str, version: str) -> bool:
    """Tell whether a file name carries exactly this version.

    Args:
        file_name: Artifact file name.
        version: Released version.

    Returns:
        ``False`` for a longer version such as ``1.2.30`` for ``1.2.3``.

    """
    pattern: Pattern[str] = re_compile(
        pattern=rf"(?<![\d.]){escape(pattern=version)}(?!\d|\.\d)",
    )
    return pattern.search(string=file_name) is not None


def _sources(
    *,
    root: Path,
    kind: Kind,
    name: str,
    version: str,
) -> dict[str, Path]:
    """Find the files that belong in the snapshot.

    Args:
        root: Build output root.
        kind: ``tools`` or ``plugins``.
        name: Project name.
        version: Released version.

    Returns:
        Snapshot-relative POSIX path to the source file.

    """
    found: dict[str, Path] = {}
    for path in sorted(
        bin_root(root=root).glob(pattern=f"*/*/*/{kind}/{name}/*/*"),
    ):
        if path.is_file() and _mentions(file_name=path.name, version=version):
            parts: tuple[str, ...] = path.relative_to(
                bin_root(root=root),
            ).parts
            platform_name, architecture, abi, _, _, folder, file = parts
            key: str = f"{platform_name}/{architecture}/{abi}/{folder}/{file}"
            found[key] = path
    distributions: Path = pypi_root(root=root) / kind / name
    if distributions.is_dir():
        for path in sorted(distributions.iterdir()):
            if path.is_file() and _mentions(
                file_name=path.name,
                version=version,
            ):
                found[f"{LayoutConstants.pypi_name}/{path.name}"] = path
    return found


def _existing(*, directory: Path) -> dict[str, str]:
    """Describe a written snapshot's payload files.

    Args:
        directory: Existing snapshot directory.

    Returns:
        Snapshot-relative path to digest, without the metadata files.

    """
    return {
        path.relative_to(directory).as_posix(): file_digest(path=path)
        for path in sorted(directory.rglob(pattern="*"))
        if path.is_file()
        and path.name not in {Constants.sums_name, Constants.report_name}
    }


def _filtered_report(*, root: Path, kind: Kind, name: str) -> str:
    """Keep this project's report entries, relative to the snapshot.

    Args:
        root: Build output root.
        kind: ``tools`` or ``plugins``.
        name: Project name.

    Returns:
        JSON text of the filtered entries.

    """
    report: Path = root / Constants.report_name
    entries: list[dict[str, object]] = (
        loads(s=report.read_text(encoding="utf-8")) if report.is_file() else []
    )
    prefix: Pattern[str] = re_compile(
        pattern=(
            rf"^{LayoutConstants.bin_name}/([^/]+)/([^/]+)/([^/]+)/"
            rf"{kind}/{escape(pattern=name)}/(.*)$"
        ),
    )
    kept: list[dict[str, object]] = []
    for entry in entries:
        rewritten: dict[str, object] = dict(entry)
        matched: bool = False
        for key in Constants.path_keys:
            value: object = entry.get(key)
            if isinstance(value, str) and (hit := prefix.match(string=value)):
                rewritten[key] = "/".join(hit.groups())
                matched = True
        if matched:
            kept.append(rewritten)
    return dumps(obj=kept, indent=2, sort_keys=True) + "\n"


def write_snapshot(
    *,
    root: Path,
    kind: Kind,
    name: str,
    version: str,
    force: bool = False,
) -> Path:
    """Freeze one release of one project.

    The snapshot is staged beside its destination and renamed into place,
    so an interrupted run never leaves a half-written release.

    Args:
        root: Build output root.
        kind: ``tools`` or ``plugins``.
        name: Project name.
        version: Released version.
        force: Replace an existing snapshot whose bytes differ.

    Returns:
        The snapshot directory.

    Raises:
        FileNotFoundError: When no build of that version exists.
        SnapshotConflictError: When the version is already frozen with
            different bytes and ``force`` is not set.

    """
    sources: dict[str, Path] = _sources(
        root=root,
        kind=kind,
        name=name,
        version=version,
    )
    if not sources:
        msg: str = f"no {kind}/{name} {version} builds under {root}"
        raise FileNotFoundError(msg)
    destination: Path = lib_snapshot(
        root=root,
        kind=kind,
        name=name,
        version=version,
    )
    wanted: dict[str, str] = {
        relative: file_digest(path=source)
        for relative, source in sources.items()
    }
    if destination.is_dir():
        if _existing(directory=destination) == wanted:
            return destination
        if not force:
            msg = f"{kind}/{name} {version} is already frozen differently"
            raise SnapshotConflictError(msg)
    staging: Path = destination.with_name(
        name=destination.name + Constants.partial_suffix,
    )
    if staging.exists():
        rmtree(path=staging)
    for relative, source in sources.items():
        target: Path = staging / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        _ = copy2(src=source, dst=target)
    _ = (staging / Constants.report_name).write_text(
        data=_filtered_report(root=root, kind=kind, name=name),
        encoding="utf-8",
    )
    _ = write_sums(directory=staging, names=sorted(sources))
    if destination.exists():
        rmtree(path=destination)
    _ = staging.rename(target=destination)
    return destination
