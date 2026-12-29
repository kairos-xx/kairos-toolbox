"""Locate, read and package the reports one run produced.

A run writes ``EXACTUS_RESULTS`` inside its mounted workspace; the same
tree is also staged into the collected artifacts. Report paths are always
validated to stay inside the run's results directory.
"""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING
from zipfile import ZIP_DEFLATED, ZipFile

from mcp_shipyard.hosting.errors import InvalidRequestError, NotFoundError

if TYPE_CHECKING:
    from mcp_shipyard.hosting.models import JsonObject


@dataclass(frozen=True, slots=True, kw_only=True)
class ReportFile:
    """One file inside a run's results tree.

    Attributes:
        path: Path relative to the results root.
        size: File size in bytes.

    """

    path: str
    size: int

    def payload(self: ReportFile) -> JsonObject:
        """Serialize the entry.

        Returns:
            The JSON-compatible file payload.

        """
        return {"path": self.path, "size": self.size}


def results_root(*, run_dir: Path) -> Path:
    """Return a run's results directory.

    Args:
        run_dir: Run workspace on the host.

    Returns:
        ``<run_dir>/EXACTUS_RESULTS``.

    """
    return run_dir / "EXACTUS_RESULTS"


def list_reports(*, run_dir: Path) -> tuple[ReportFile, ...]:
    """Enumerate every regular file a run produced.

    Args:
        run_dir: Run workspace on the host.

    Returns:
        Relative path and size of each regular file under
        ``EXACTUS_RESULTS``, sorted by path.

    """
    root: Path = results_root(run_dir=run_dir)
    if not root.is_dir():
        return ()
    files: list[ReportFile] = []
    for path in sorted(root.rglob(pattern="*")):
        if not path.is_file() or path.is_symlink():
            continue
        files.append(
            ReportFile(
                path=str(object=path.relative_to(root)),
                size=path.stat().st_size,
            ),
        )
    return tuple(files)


def resolve_report(*, run_dir: Path, name: str) -> Path:
    """Resolve one report path, refusing escapes.

    Args:
        run_dir: Run workspace on the host.
        name: Report path relative to the results root.

    Returns:
        The absolute report path inside the results tree.

    Raises:
        InvalidRequestError: When the name is unsafe.
        NotFoundError: When the report does not exist or is not a
            regular file.

    """
    relative: PurePosixPath = PurePosixPath(name)
    if (
        relative.is_absolute()
        or ".." in relative.parts
        or "\\" in name
        or "\x00" in name
        or not name
    ):
        msg: str = "Unsafe report path"
        raise InvalidRequestError(msg)
    root: Path = results_root(run_dir=run_dir).resolve()
    target: Path = root.joinpath(*relative.parts).resolve()
    if not target.is_relative_to(root):
        msg = "Unsafe report path"
        raise InvalidRequestError(msg)
    if not target.is_file() or target.is_symlink():
        msg = f"Report not found: {name}"
        raise NotFoundError(msg)
    return target


def read_report(*, run_dir: Path, name: str, max_bytes: int) -> str:
    """Read one report as text.

    Args:
        run_dir: Run workspace on the host.
        name: Report path relative to the results root.
        max_bytes: Largest report returned.

    Returns:
        The report content.

    Raises:
        InvalidRequestError: When the report exceeds ``max_bytes`` or is
            not UTF-8 text.
        NotFoundError: When the report does not exist.

    """
    target: Path = resolve_report(run_dir=run_dir, name=name)
    if target.stat().st_size > max_bytes:
        msg: str = f"Report exceeds the {max_bytes} byte limit"
        raise InvalidRequestError(msg)
    try:
        return target.read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        msg = f"Report is not UTF-8 text: {name}"
        raise InvalidRequestError(msg) from error


def build_reports_zip(*, run_dir: Path) -> bytes:
    """Package every report of a run into one ZIP archive.

    Args:
        run_dir: Run workspace on the host.

    Returns:
        The archive bytes, empty files included; an empty archive when
        the run produced no results.

    """
    root: Path = results_root(run_dir=run_dir)
    buffer: BytesIO = BytesIO()
    with ZipFile(file=buffer, mode="w", compression=ZIP_DEFLATED) as out:
        if root.is_dir():
            for entry in list_reports(run_dir=run_dir):
                target: Path = resolve_report(run_dir=run_dir, name=entry.path)
                out.write(filename=target, arcname=entry.path)
    return buffer.getvalue()
