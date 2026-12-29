"""Tests for bounded collection and packaging of job artifacts."""

from __future__ import annotations

from hashlib import sha256
from io import BytesIO
from tarfile import DIRTYPE, SYMTYPE, TarInfo
from tarfile import open as tar_open
from typing import TYPE_CHECKING
from zipfile import ZipFile

import pytest

from tools.conjure.job_artifacts import (
    ArtifactLimitError,
    Manifest,
    build_artifact_zip,
    copy_container_artifacts,
    safe_member_path,
)

from .helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path


def _tar(
    *,
    directory: Path,
    members: list[TarInfo | tuple[str, bytes]],
) -> Path:
    """Write a tar archive made of regular files and prepared members.

    Args:
        directory: Directory that receives the archive.
        members: ``(name, data)`` pairs or ready-made headers.

    Returns:
        The archive path.

    """
    path: Path = directory / "out.tar"
    with tar_open(name=path, mode="w") as archive:
        for member in members:
            if isinstance(member, TarInfo):
                archive.addfile(tarinfo=member)
                continue
            name, data = member
            header: TarInfo = TarInfo(name=name)
            header.size = len(data)
            archive.addfile(
                tarinfo=header,
                fileobj=BytesIO(initial_bytes=data),
            )
    return path


def _docker(*, directory: Path, archive: Path, status: int = 0) -> Path:
    """Write a stand-in ``docker`` that streams an archive and logs its call.

    Args:
        directory: Directory that receives the script.
        archive: Tar file the script prints.
        status: Exit status of the script.

    Returns:
        The executable script path.

    """
    script: Path = directory / "docker"
    script.write_text(
        data=(
            "#!/bin/sh\n"
            f'echo "$@" > {directory}/args.txt\n'
            f"cat {archive}\n"
            f"exit {status}\n"
        ),
        encoding="utf-8",
    )
    script.chmod(mode=0o755)
    return script


def _collect(
    *,
    tmp_path: Path,
    members: list[TarInfo | tuple[str, bytes]],
    max_files: int = 10,
    max_bytes: int = 1000,
    status: int = 0,
) -> tuple[Manifest, Path]:
    """Collect an archive through the fake docker.

    Args:
        tmp_path: Isolated workspace.
        members: Archive contents.
        max_files: File-count quota.
        max_bytes: Byte quota.
        status: Exit status of the fake docker.

    Returns:
        The manifest and the destination root.

    """
    archive: Path = _tar(directory=tmp_path, members=members)
    script: Path = _docker(directory=tmp_path, archive=archive, status=status)
    root: Path = tmp_path / "jobs" / "artifacts"
    manifest: Manifest = copy_container_artifacts(
        docker_command=(str(object=script),),
        container_id="abc123",
        root=root,
        max_files=max_files,
        max_bytes=max_bytes,
    )
    return manifest, root


def test_files_are_collected_with_digests(tmp_path: Path) -> None:
    """Regular files land under the root with their size and SHA-256.

    Args:
        tmp_path: Isolated workspace.

    """
    manifest, root = _collect(
        tmp_path=tmp_path,
        members=[("a.txt", b"hello"), ("sub/b.bin", b"\x00\x01")],
    )
    expect(
        actual=sorted(item["path"] for item in manifest),
        expected=["a.txt", "sub/b.bin"],
    )
    expect(actual=(root / "a.txt").read_bytes(), expected=b"hello")
    first: dict[str, str | int] = next(
        item for item in manifest if item["path"] == "a.txt"
    )
    expect(actual=first["size"], expected=5)
    expect(actual=first["sha256"], expected=sha256(data=b"hello").hexdigest())


def test_docker_is_asked_for_the_output_directory(tmp_path: Path) -> None:
    """The copy command targets the artifacts directory and streams to stdout.

    Args:
        tmp_path: Isolated workspace.

    """
    _ = _collect(tmp_path=tmp_path, members=[("a", b"x")])
    expect(
        actual=(tmp_path / "args.txt").read_text(encoding="utf-8").strip(),
        expected="cp abc123:/workspace/artifacts/. -",
    )


def test_an_existing_root_is_replaced(tmp_path: Path) -> None:
    """A previous collection never mixes with the new one.

    Args:
        tmp_path: Isolated workspace.

    """
    root: Path = tmp_path / "jobs" / "artifacts"
    root.mkdir(parents=True)
    (root / "old.txt").write_text(data="old", encoding="utf-8")
    _ = _collect(tmp_path=tmp_path, members=[("new.txt", b"new")])
    check(condition=not (root / "old.txt").exists(), reason="old file kept")
    check(condition=(root / "new.txt").is_file(), reason="new file missing")


@pytest.mark.parametrize(
    argnames="name",
    argvalues=["../escape", "/abs", "a/../../b", "back\\slash", "nul\x00name"],
)
def test_unsafe_member_names_are_rejected(name: str) -> None:
    """Names that could leave the root are refused outright.

    Args:
        name: Hostile member name.

    """
    with pytest.raises(expected_exception=ArtifactLimitError, match="Unsafe"):
        _ = safe_member_path(name=name)


def test_traversal_never_writes_outside_the_root(tmp_path: Path) -> None:
    """A hostile archive is rejected and nothing escapes or stays behind.

    Args:
        tmp_path: Isolated workspace.

    """
    with pytest.raises(expected_exception=ArtifactLimitError, match="Unsafe"):
        _ = _collect(
            tmp_path=tmp_path,
            members=[("ok.txt", b"fine"), ("../evil.txt", b"bad")],
        )
    check(condition=not (tmp_path / "evil.txt").exists(), reason="escaped")
    check(
        condition=not (tmp_path / "jobs" / "artifacts").exists(),
        reason="a rejected collection left a tree behind",
    )
    check(
        condition=not any(
            path.name.startswith("artifact-stage-")
            for path in (tmp_path / "jobs").iterdir()
        ),
        reason="staging directory was left behind",
    )


def test_links_are_not_regular_files(tmp_path: Path) -> None:
    """Symbolic links in the output are refused.

    Args:
        tmp_path: Isolated workspace.

    """
    link: TarInfo = TarInfo(name="link")
    link.type = SYMTYPE
    link.linkname = "/etc/passwd"
    with pytest.raises(
        expected_exception=ArtifactLimitError,
        match="non-regular",
    ):
        _ = _collect(tmp_path=tmp_path, members=[link])


def test_directories_are_kept(tmp_path: Path) -> None:
    """Empty directories in the output are recreated.

    Args:
        tmp_path: Isolated workspace.

    """
    folder: TarInfo = TarInfo(name="empty")
    folder.type = DIRTYPE
    _, root = _collect(tmp_path=tmp_path, members=[folder, ("f", b"1")])
    check(condition=(root / "empty").is_dir(), reason="directory missing")


def test_the_file_count_quota_is_enforced(tmp_path: Path) -> None:
    """One file more than allowed fails the whole collection.

    Args:
        tmp_path: Isolated workspace.

    """
    with pytest.raises(expected_exception=ArtifactLimitError, match="limit"):
        _ = _collect(
            tmp_path=tmp_path,
            members=[("a", b"1"), ("b", b"2"), ("c", b"3")],
            max_files=2,
        )


def test_the_byte_quota_is_enforced_across_files(tmp_path: Path) -> None:
    """Cumulative size, not just one file, counts toward the quota.

    Args:
        tmp_path: Isolated workspace.

    """
    with pytest.raises(expected_exception=ArtifactLimitError, match="limit"):
        _ = _collect(
            tmp_path=tmp_path,
            members=[("a", b"x" * 60), ("b", b"y" * 60)],
            max_bytes=100,
        )


def test_duplicate_members_are_rejected(tmp_path: Path) -> None:
    """The same path twice cannot overwrite an earlier file.

    Args:
        tmp_path: Isolated workspace.

    """
    with pytest.raises(expected_exception=ArtifactLimitError, match="limit"):
        _ = _collect(
            tmp_path=tmp_path,
            members=[("a", b"first"), ("a", b"second")],
        )


def test_a_failing_docker_fails_the_collection(tmp_path: Path) -> None:
    """A non-zero exit from Docker is an error, even with a valid stream.

    Args:
        tmp_path: Isolated workspace.

    """
    with pytest.raises(
        expected_exception=RuntimeError,
        match="collection failed",
    ):
        _ = _collect(tmp_path=tmp_path, members=[("a", b"1")], status=1)
    check(
        condition=not (tmp_path / "jobs" / "artifacts").exists(),
        reason="a failed transfer was kept",
    )


def test_zip_contains_exactly_the_manifest(tmp_path: Path) -> None:
    """The archive holds every approved file and nothing else.

    Args:
        tmp_path: Isolated workspace.

    """
    manifest, root = _collect(
        tmp_path=tmp_path,
        members=[("a.txt", b"hello"), ("d/b.txt", b"world")],
    )
    (root / "unlisted.txt").write_text(data="x", encoding="utf-8")
    target: Path = tmp_path / "all.zip"
    build_artifact_zip(root=root, manifest=manifest, destination=target)
    with ZipFile(file=target) as archive:
        expect(
            actual=sorted(archive.namelist()),
            expected=["a.txt", "d/b.txt"],
        )
        expect(actual=archive.read(name="a.txt"), expected=b"hello")


def test_zip_refuses_a_tampered_file(tmp_path: Path) -> None:
    """A file changed after collection is never packaged.

    Args:
        tmp_path: Isolated workspace.

    """
    manifest, root = _collect(tmp_path=tmp_path, members=[("a.txt", b"hello")])
    (root / "a.txt").write_bytes(data=b"HELLO")
    with pytest.raises(
        expected_exception=ArtifactLimitError,
        match="checksum",
    ):
        build_artifact_zip(
            root=root,
            manifest=manifest,
            destination=tmp_path / "all.zip",
        )


def test_zip_refuses_a_link_that_replaced_a_file(tmp_path: Path) -> None:
    """A symlink swapped in for an approved file is not followed.

    Args:
        tmp_path: Isolated workspace.

    """
    manifest, root = _collect(tmp_path=tmp_path, members=[("a.txt", b"hello")])
    secret: Path = tmp_path / "secret.txt"
    secret.write_bytes(data=b"hello")
    (root / "a.txt").unlink()
    (root / "a.txt").symlink_to(target=secret)
    with pytest.raises(
        expected_exception=ArtifactLimitError,
        match="no longer safe",
    ):
        build_artifact_zip(
            root=root,
            manifest=manifest,
            destination=tmp_path / "all.zip",
        )


def test_zip_refuses_a_removed_file(tmp_path: Path) -> None:
    """A missing approved file stops packaging.

    Args:
        tmp_path: Isolated workspace.

    """
    manifest, root = _collect(tmp_path=tmp_path, members=[("a.txt", b"hello")])
    (root / "a.txt").unlink()
    with pytest.raises(
        expected_exception=ArtifactLimitError,
        match="no longer safe",
    ):
        build_artifact_zip(
            root=root,
            manifest=manifest,
            destination=tmp_path / "all.zip",
        )


@pytest.mark.parametrize(argnames="stream", argvalues=[b"", b"garbage" * 100])
def test_a_corrupt_stream_is_a_clean_failure(
    tmp_path: Path,
    stream: bytes,
) -> None:
    """Non-tar bytes fail as an artifact error, never a raw tar error.

    Args:
        tmp_path: Isolated workspace.
        stream: Bytes the fake docker prints.

    """
    bad: Path = tmp_path / "out.tar"
    bad.write_bytes(data=stream)
    script: Path = _docker(directory=tmp_path, archive=bad)
    with pytest.raises(expected_exception=ArtifactLimitError, match="corrupt"):
        _ = copy_container_artifacts(
            docker_command=(str(object=script),),
            container_id="abc",
            root=tmp_path / "jobs" / "artifacts",
            max_files=5,
            max_bytes=100,
        )
    check(
        condition=not (tmp_path / "jobs" / "artifacts").exists(),
        reason="a corrupt stream left output behind",
    )
