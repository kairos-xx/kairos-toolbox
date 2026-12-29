"""Collect and package a job's output without trusting the container.

A container's output directory is untrusted: it may hold links, device files,
huge files or paths that try to leave the destination. The container is asked
for a tar stream, and every member is checked as it arrives, before anything
is written, against file-count and byte quotas. Each retained file gets a
SHA-256 digest, and the ZIP builder verifies those digests again so a file
replaced after collection is never packaged.
"""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path, PurePosixPath
from shutil import rmtree
from subprocess import DEVNULL, PIPE, Popen
from tarfile import ReadError, TarError
from tarfile import open as tar_open
from tempfile import mkdtemp
from typing import TYPE_CHECKING, BinaryIO, Final, cast, final
from zipfile import ZIP_DEFLATED, ZipFile

if TYPE_CHECKING:
    from _hashlib import HASH
    from tarfile import TarFile, TarInfo


class ArtifactLimitError(ValueError):
    """Raised when untrusted output breaks a path, count or size rule."""


@final
class Constants:
    """Fixed values of artifact collection.

    Attributes:
        chunk_bytes: Largest read from a member at a time.
        wait_seconds: Longest wait for Docker to finish after the stream ends.
        source_directory: Container directory that holds the output.
        stage_prefix: Prefix of the temporary staging directory.

    """

    chunk_bytes: Final[int] = 65536
    wait_seconds: Final[int] = 30
    source_directory: Final[str] = "/workspace/artifacts/."
    stage_prefix: Final[str] = "artifact-stage-"


type Manifest = list[dict[str, str | int]]


def safe_member_path(*, name: str) -> PurePosixPath:
    """Reject archive paths that could escape the destination.

    Args:
        name: Untrusted archive member name.

    Returns:
        The member's path, guaranteed relative and free of ``..``.

    Raises:
        ArtifactLimitError: When the name is absolute, climbs out of the
            root, uses a backslash or contains a NUL byte.

    """
    path: PurePosixPath = PurePosixPath(name)
    if (
        path.is_absolute()
        or ".." in path.parts
        or "\\" in name
        or "\x00" in name
    ):
        msg: str = "Unsafe artifact member path"
        raise ArtifactLimitError(msg)
    return path


def copy_container_artifacts(
    *,
    docker_command: tuple[str, ...],
    container_id: str,
    root: Path,
    max_files: int,
    max_bytes: int,
) -> Manifest:
    """Stream a container's output into a quota-checked directory.

    The tree is built in a sibling staging directory and only renamed over
    ``root`` once the whole stream has been accepted, so a rejected output
    never leaves partial files behind.

    Args:
        docker_command: Docker executable and context arguments.
        container_id: Container to copy from.
        root: Destination directory, replaced on success.
        max_files: Most regular files accepted.
        max_bytes: Most cumulative bytes accepted.

    Returns:
        Path, size and SHA-256 of every retained file.

    Raises:
        ArtifactLimitError: When a member is unsafe, not a regular file, a
            duplicate, or breaks a quota.
        RuntimeError: When Docker reports a failed transfer or its pipe is
            missing.

    """
    root.parent.mkdir(parents=True, exist_ok=True)
    staging: Path = Path(
        mkdtemp(prefix=Constants.stage_prefix, dir=root.parent),
    )
    process: Popen[bytes] = Popen(
        args=[
            *docker_command,
            "cp",
            f"{container_id}:{Constants.source_directory}",
            "-",
        ],
        stdout=PIPE,
        stderr=DEVNULL,
    )
    try:
        source: BinaryIO | None = cast(
            typ="BinaryIO | None",
            val=process.stdout,
        )
        if source is None:
            msg: str = "Docker artifact output pipe is missing"
            raise RuntimeError(msg)
        manifest: Manifest = _extract(
            source=source,
            staging=staging,
            max_files=max_files,
            max_bytes=max_bytes,
        )
        if process.wait(timeout=Constants.wait_seconds) != 0:
            msg = "Docker artifact collection failed"
            raise RuntimeError(msg)
        if root.exists():
            rmtree(path=root)
        _ = staging.rename(target=root)
        return manifest
    finally:
        if process.poll() is None:
            process.kill()
            _ = process.wait()
        if process.stdout is not None:
            process.stdout.close()
        if staging.exists():
            rmtree(path=staging)


def build_artifact_zip(
    *,
    root: Path,
    manifest: Manifest,
    destination: Path,
) -> None:
    """Package manifest-approved files, re-verifying each one.

    Args:
        root: Directory the artifacts were collected into.
        manifest: Approved paths, sizes and digests.
        destination: ZIP file to write, outside ``root``.

    Raises:
        ArtifactLimitError: When an approved file was removed, replaced by a
            link or a directory, moved outside ``root``, or no longer matches
            its size and digest.

    """
    resolved_root: Path = root.resolve()
    with ZipFile(
        file=destination,
        mode="w",
        compression=ZIP_DEFLATED,
    ) as output:
        for item in manifest:
            name: str = str(object=item["path"])
            target: Path = root.joinpath(*safe_member_path(name=name).parts)
            if (
                not target.is_file()
                or target.is_symlink()
                or not target.resolve().is_relative_to(resolved_root)
            ):
                msg: str = "Artifact was removed or is no longer safe"
                raise ArtifactLimitError(msg)
            if (
                target.stat().st_size != item["size"]
                or sha256(data=target.read_bytes()).hexdigest()
                != item["sha256"]
            ):
                msg = "Artifact checksum mismatch"
                raise ArtifactLimitError(msg)
            output.write(filename=target, arcname=name)


def _extract(
    *,
    source: BinaryIO,
    staging: Path,
    max_files: int,
    max_bytes: int,
) -> Manifest:
    """Validate a tar stream member by member and write what is accepted.

    Args:
        source: Readable tar stream.
        staging: Empty directory that receives the files.
        max_files: Most regular files accepted.
        max_bytes: Most cumulative bytes accepted.

    Returns:
        Path, size and SHA-256 of every written file.

    Raises:
        ArtifactLimitError: On any unsafe member, exceeded quota, or a
            corrupt or truncated archive.
        ReadError: When a member's data cannot be read.

    """
    manifest: Manifest = []
    total: int = 0
    archive: TarFile
    try:
        with tar_open(fileobj=source, mode="r|*") as archive:
            member: TarInfo
            for member in archive:
                relative: PurePosixPath = safe_member_path(name=member.name)
                if str(object=relative) in {"", "."}:
                    continue
                destination: Path = staging.joinpath(*relative.parts)
                if member.isdir():
                    destination.mkdir(parents=True, exist_ok=True)
                    continue
                if not member.isfile():
                    msg: str = "Artifact archive contains a non-regular member"
                    raise ArtifactLimitError(msg)
                if (
                    len(manifest) >= max_files
                    or member.size < 0
                    or total + member.size > max_bytes
                    or destination.exists()
                ):
                    msg = "Artifact count, size, or uniqueness limit exceeded"
                    raise ArtifactLimitError(msg)
                stream: BinaryIO | None = cast(
                    typ="BinaryIO | None",
                    val=archive.extractfile(member=member),
                )
                if stream is None:
                    msg = "Artifact stream member is unreadable"
                    raise ReadError(msg)
                destination.parent.mkdir(parents=True, exist_ok=True)
                digest, copied = _write_member(
                    stream=stream,
                    destination=destination,
                    declared=member.size,
                    allowance=max_bytes - total,
                )
                total += copied
                manifest.append(
                    {
                        "path": relative.as_posix(),
                        "size": copied,
                        "sha256": digest,
                    },
                )
    except TarError as error:
        msg = "Artifact archive is corrupt or truncated"
        raise ArtifactLimitError(msg) from error
    return manifest


def _write_member(
    *,
    stream: BinaryIO,
    destination: Path,
    declared: int,
    allowance: int,
) -> tuple[str, int]:
    """Copy one member to disk, never writing past its declared size.

    Args:
        stream: Readable member data.
        destination: File to create; it must not already exist.
        declared: Size the tar header claims.
        allowance: Bytes still available under the total quota.

    Returns:
        The SHA-256 digest and the number of bytes written.

    Raises:
        ArtifactLimitError: When the data is longer or shorter than the
            header says, or the quota would be exceeded.

    """
    digest: HASH = sha256()
    copied: int = 0
    with destination.open(mode="xb") as output, stream:
        while chunk := stream.read(
            min(Constants.chunk_bytes, allowance - copied + 1),
        ):
            copied += len(chunk)
            if copied > declared or copied > allowance:
                msg: str = "Artifact stream exceeded its quota"
                raise ArtifactLimitError(msg)
            digest.update(chunk)
            _ = output.write(chunk)
    if copied != declared:
        msg = "Artifact member size does not match its contents"
        raise ArtifactLimitError(msg)
    return digest.hexdigest(), copied
