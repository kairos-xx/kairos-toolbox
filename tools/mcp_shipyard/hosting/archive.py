# Copyright (c) 2026 Project contributors.
"""Upload archive handling: format sniffing and quota-checked extraction.

A run starts from one uploaded project archive. Extraction applies the
same path, type, count and size rules conjure applies to container
artifacts, so an untrusted archive cannot escape its run directory or
exhaust the host. Byte quotas are enforced on the bytes actually
streamed to disk, not only on the sizes an archive header declares.
"""

from __future__ import annotations

from io import BytesIO
from tarfile import TarError, TarFile
from tarfile import open as open_tar
from typing import IO, TYPE_CHECKING, Final, final
from zipfile import BadZipFile, ZipFile
from zlib import error as zlib_error

from mcp_shipyard.hosting.errors import InvalidRequestError
from tools.conjure.job_artifacts import ArtifactLimitError, safe_member_path

if TYPE_CHECKING:
    from pathlib import Path, PurePosixPath


@final
class Constants:
    """Fixed values of archive handling.

    Attributes:
        zip_magic: First bytes of a ZIP archive.
        gzip_magic: First bytes of a gzip stream (tarballs here).
        tar_magic: Bytes at the tar ``ustar`` offset.
        tar_magic_offset: Offset of the tar magic inside a header block.
        chunk_bytes: Largest read from one member at a time.
        directory_mode: Permission bits of extracted directories.
        file_mode: Permission bits of extracted files.

    """

    zip_magic: Final[bytes] = b"PK\x03\x04"
    gzip_magic: Final[bytes] = b"\x1f\x8b"
    tar_magic: Final[bytes] = b"ustar"
    tar_magic_offset: Final[int] = 257
    chunk_bytes: Final[int] = 65536
    directory_mode: Final[int] = 0o777
    file_mode: Final[int] = 0o666


def sniff_format(*, data: bytes) -> str:
    """Identify the archive format of an upload.

    Args:
        data: First bytes of the uploaded archive.

    Returns:
        ``zip`` or ``tar``.

    Raises:
        InvalidRequestError: When the bytes match no supported format.

    """
    if data.startswith(Constants.zip_magic):
        return "zip"
    if data.startswith(Constants.gzip_magic):
        return "tar"
    offset: int = Constants.tar_magic_offset
    if data[offset : offset + len(Constants.tar_magic)] == (
        Constants.tar_magic
    ):
        return "tar"
    msg: str = "Upload must be a zip or tar(.gz) archive"
    raise InvalidRequestError(msg)


def extract_archive(
    *,
    data: bytes,
    destination: Path,
    max_files: int,
    max_bytes: int,
    dir_mode: int = Constants.directory_mode,
) -> int:
    """Unpack one upload into a fresh run directory.

    Args:
        data: Complete archive bytes.
        destination: Run directory to populate; created when missing.
        max_files: Most regular files accepted.
        max_bytes: Most cumulative bytes accepted.
        dir_mode: Permission bits applied to ``destination`` so the
            unprivileged container user can write into the mount.

    Returns:
        The number of files extracted.

    Raises:
        InvalidRequestError: When the archive is corrupt, unsafe or
            breaks a quota.

    """
    archive_format: str = sniff_format(data=data)
    destination.mkdir(parents=True, exist_ok=True)
    try:
        count: int = (
            _extract_zip(
                data=data,
                destination=destination,
                max_files=max_files,
                max_bytes=max_bytes,
            )
            if archive_format == "zip"
            else _extract_tar(
                data=data,
                destination=destination,
                max_files=max_files,
                max_bytes=max_bytes,
            )
        )
    except (
        ArtifactLimitError,
        OSError,
        BadZipFile,
        TarError,
        EOFError,
        zlib_error,
        RuntimeError,
    ) as error:
        msg: str = f"Upload rejected: {error}"
        raise InvalidRequestError(msg) from error
    destination.chmod(mode=dir_mode)
    _relax_tree(root=destination)
    return count


def _relax_tree(*, root: Path) -> None:
    """Open a run directory tree to the unprivileged container user.

    Args:
        root: Run directory to make readable (files, ``a+r``) and
            traversable/writable (directories, ``a+rwx``).

    """
    for path in root.rglob(pattern="*"):
        try:
            path.chmod(
                mode=(
                    Constants.directory_mode
                    if path.is_dir()
                    else Constants.file_mode
                ),
            )
        except OSError:
            continue


def _check_quota(
    *,
    files: int,
    total: int,
    max_files: int,
    max_bytes: int,
) -> None:
    """Enforce the member-count and cumulative-size quotas.

    Args:
        files: Files written so far, including the pending one.
        total: Bytes written so far, including the pending one.
        max_files: File-count ceiling.
        max_bytes: Cumulative byte ceiling.

    Raises:
        ArtifactLimitError: When a quota is exceeded.

    """
    if files > max_files:
        msg: str = "Archive file-count quota exceeded"
        raise ArtifactLimitError(msg)
    if total > max_bytes:
        msg = "Archive byte quota exceeded"
        raise ArtifactLimitError(msg)


def _member_target(*, name: str, destination: Path) -> Path:
    """Resolve one member to its extraction path, refusing escapes.

    Args:
        name: Archive member name.
        destination: Run directory the member must stay inside.

    Returns:
        The absolute target path inside ``destination``.

    Raises:
        ArtifactLimitError: When the name is unsafe or resolves outside
            the run directory.

    """
    relative: PurePosixPath = safe_member_path(name=name)
    root: Path = destination.resolve()
    target: Path = root.joinpath(*relative.parts)
    resolved_parent: Path = target.parent.resolve()
    if not resolved_parent.is_relative_to(root):
        msg: str = "Archive member escapes the run directory"
        raise ArtifactLimitError(msg)
    return target


def _extract_zip(
    *,
    data: bytes,
    destination: Path,
    max_files: int,
    max_bytes: int,
) -> int:
    """Unpack a ZIP archive under quota.

    Args:
        data: Complete archive bytes.
        destination: Run directory.
        max_files: File-count ceiling.
        max_bytes: Cumulative byte ceiling.

    Returns:
        The number of files extracted.

    """
    files: int = 0
    declared: int = 0
    written: int = 0
    with ZipFile(file=BytesIO(initial_bytes=data)) as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            _check_member_kind(name=info.filename)
            files += 1
            declared += info.file_size
            _check_quota(
                files=files,
                total=declared,
                max_files=max_files,
                max_bytes=max_bytes,
            )
            target: Path = _member_target(
                name=info.filename,
                destination=destination,
            )
            target.parent.mkdir(parents=True, exist_ok=True)
            with (
                archive.open(name=info) as source,
                target.open(mode="wb") as output,
            ):
                written += _copy(
                    source=source,
                    output=output,
                    limit=max_bytes - written,
                )
    return files


def _extract_tar(
    *,
    data: bytes,
    destination: Path,
    max_files: int,
    max_bytes: int,
) -> int:
    """Unpack a tar or tar.gz archive under quota.

    Args:
        data: Complete archive bytes.
        destination: Run directory.
        max_files: File-count ceiling.
        max_bytes: Cumulative byte ceiling.

    Returns:
        The number of files extracted.

    """
    with open_tar(fileobj=BytesIO(initial_bytes=data)) as archive:
        return _extract_members(
            archive=archive,
            destination=destination,
            max_files=max_files,
            max_bytes=max_bytes,
        )


def _extract_members(
    *,
    archive: TarFile,
    destination: Path,
    max_files: int,
    max_bytes: int,
) -> int:
    """Write every regular member of an open tar archive under quota.

    Args:
        archive: Open tar archive.
        destination: Run directory.
        max_files: File-count ceiling.
        max_bytes: Cumulative byte ceiling.

    Returns:
        The number of files extracted.

    Raises:
        ArtifactLimitError: When a member is not a regular file.

    """
    files: int = 0
    declared: int = 0
    written: int = 0
    for member in archive.getmembers():
        if member.isdir():
            continue
        _check_member_kind(name=member.name)
        if not member.isreg():
            msg: str = "Archive member is not a regular file"
            raise ArtifactLimitError(msg)
        files += 1
        declared += member.size
        _check_quota(
            files=files,
            total=declared,
            max_files=max_files,
            max_bytes=max_bytes,
        )
        target: Path = _member_target(
            name=member.name,
            destination=destination,
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        source: IO[bytes] | None = archive.extractfile(member=member)
        if source is None:
            continue
        with source, target.open(mode="wb") as output:
            written += _copy(
                source=source,
                output=output,
                limit=max_bytes - written,
            )
    return files


def _check_member_kind(*, name: str) -> None:
    """Reject members that carry no file name.

    Args:
        name: Archive member name.

    Raises:
        ArtifactLimitError: When the name is empty.

    """
    if not name:
        msg: str = "Archive member has no name"
        raise ArtifactLimitError(msg)


def _copy(*, source: IO[bytes], output: IO[bytes], limit: int) -> int:
    """Stream one member to disk in bounded chunks.

    Args:
        source: Readable member stream.
        output: Writable file stream.
        limit: Most bytes the member may still write; the real stream
            length is enforced, not the size the archive declared.

    Returns:
        The number of bytes written.

    Raises:
        ArtifactLimitError: When the member streams more than ``limit``.

    """
    total: int = 0
    while chunk := source.read(Constants.chunk_bytes):
        total += len(chunk)
        if total > limit:
            msg: str = "Archive byte quota exceeded"
            raise ArtifactLimitError(msg)
        _ = output.write(chunk)
    return total
