"""Validate a submitted ZIP before any of it is extracted.

Everything is judged from the central directory, so a hostile archive is
refused without writing a byte: unsafe names, links, too many members, an
oversized total and implausible compression ratios (zip bombs).
"""

from __future__ import annotations

from stat import S_IFLNK, S_IFMT
from typing import TYPE_CHECKING, Final, final
from zipfile import BadZipFile, ZipFile, ZipInfo

from tools.conjure.job_artifacts import ArtifactLimitError, safe_member_path

if TYPE_CHECKING:
    from pathlib import Path


@final
class Constants:
    """Fixed values of ZIP validation.

    Attributes:
        mode_shift: Bits the Unix mode is shifted in ``external_attr``.
        max_ratio: Largest allowed uncompressed/compressed ratio.

    """

    mode_shift: Final[int] = 16
    max_ratio: Final[int] = 200


def validate_zip(*, path: Path, max_files: int, max_bytes: int) -> int:
    """Check a ZIP's central directory against the submission policy.

    Args:
        path: Archive to inspect.
        max_files: Most members accepted.
        max_bytes: Most total uncompressed bytes accepted.

    Returns:
        The number of file members.

    Raises:
        ArtifactLimitError: When the archive is corrupt, holds an unsafe
            name or link, or breaks a count, size or ratio limit.

    """
    try:
        with ZipFile(file=path) as archive:
            infos: list[ZipInfo] = archive.infolist()
    except BadZipFile as error:
        msg: str = "Submission is not a valid ZIP archive"
        raise ArtifactLimitError(msg) from error
    total: int = 0
    files: int = 0
    for info in infos:
        _ = safe_member_path(name=info.filename)
        mode: int = info.external_attr >> Constants.mode_shift
        if S_IFMT(mode) == S_IFLNK:
            msg = "Submission contains a symbolic link"
            raise ArtifactLimitError(msg)
        if info.is_dir():
            continue
        files += 1
        total += info.file_size
        if (
            files > max_files
            or total > max_bytes
            or info.file_size
            > Constants.max_ratio * max(info.compress_size, 1)
        ):
            msg = "Submission count, size, or compression limit exceeded"
            raise ArtifactLimitError(msg)
    return files
