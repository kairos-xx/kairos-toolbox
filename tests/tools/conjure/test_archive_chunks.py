"""Tests for native Conjure archive partitioning and reconstruction."""

from __future__ import annotations

from hashlib import sha256
from io import BufferedReader, StringIO
from json import dumps
from pathlib import Path
from subprocess import CompletedProcess
from tarfile import TarFile
from typing import TYPE_CHECKING, cast
from unittest.mock import patch

import pytest

from tests.tools.conjure.helpers import check, expect
from tools.conjure import qemu_workers
from tools.conjure.archive_chunks import (
    ArchiveMetadata,
    ChunkedArchive,
    ChunkMetadata,
    ChunkReader,
    archive_exists,
    archive_signature,
    chunk_directory,
    materialized_archive,
    opened_archive,
    partition_archive,
    plain_archive,
    resolve_archive,
)
from tools.conjure.qemu_workers import spawn_docker, worker_base, worker_images

if TYPE_CHECKING:
    from tools.conjure.qemu_images import Json


def _source(
    *,
    tmp_path: Path,
    data: bytes = b"abcdefghijklmnopqrstuvwxyz",
) -> Path:
    """Write one complete fake archive.

    Args:
        tmp_path: Isolated test directory.
        data: Archive bytes.

    Returns:
        Written source archive path.

    """
    source: Path = tmp_path / "linux-arm64-docker.tar"
    source.write_bytes(data=data)
    return source


def _partition(*, tmp_path: Path, chunk_size: int = 5) -> ChunkedArchive:
    """Create one test chunk set.

    Args:
        tmp_path: Isolated test directory.
        chunk_size: Maximum chunk size.

    Returns:
        Populated chunk-set manager.

    """
    source: Path = _source(tmp_path=tmp_path)
    manager: ChunkedArchive = ChunkedArchive(
        path=chunk_directory(archive=source),
    )
    _ = manager.partition(source=source, chunk_size=chunk_size)
    return manager


def test_partition_validate_stream_and_materialize(tmp_path: Path) -> None:
    """Chunks preserve exact bytes and support every public access path.

    Args:
        tmp_path: Isolated test directory.

    """
    source: Path = _source(tmp_path=tmp_path)
    original: bytes = source.read_bytes()
    chunks: Path = chunk_directory(archive=source)
    manager: ChunkedArchive = ChunkedArchive(path=chunks)
    metadata: ArchiveMetadata = manager.partition(
        source=source,
        chunk_size=5,
        remove_source=True,
    )
    expect(actual=metadata.chunk_count, expected=6)
    expect(actual=metadata.total_size, expected=len(original))
    expect(actual=metadata.sha256, expected=sha256(data=original).hexdigest())
    check(
        condition=not source.exists(),
        reason="complete archive was retained",
    )
    check(condition=manager.validate(), reason="chunk validation failed")
    check(
        condition=archive_exists(archive=source),
        reason="chunked archive was not resolved",
    )
    expect(actual=resolve_archive(archive=source), expected=chunks)
    expect(actual=plain_archive(path=chunks), expected=source)
    check(
        condition=metadata.sha256 in archive_signature(archive=chunks),
        reason="chunk signature omitted the archive checksum",
    )
    with manager.open() as stream:
        expect(actual=stream.read(), expected=original)
    restored: Path = tmp_path / "restored.tar"
    expect(actual=manager.materialize(destination=restored), expected=restored)
    expect(actual=restored.read_bytes(), expected=original)
    with materialized_archive(archive=chunks) as temporary:
        expect(actual=temporary.read_bytes(), expected=original)
        temporary_path: Path = temporary
    check(
        condition=not temporary_path.exists(),
        reason="temporary reconstructed archive was retained",
    )
    temporary_root: Path = tmp_path / "mounted-chunks"
    with materialized_archive(
        archive=chunks,
        temporary_directory=temporary_root,
    ) as mounted:
        expect(actual=mounted.parent.parent, expected=temporary_root)
        expect(actual=mounted.read_bytes(), expected=original)
    with opened_archive(archive=chunks) as stream:
        expect(actual=stream.read(), expected=original)
    with opened_archive(archive=restored) as stream:
        expect(actual=stream.read(), expected=original)
    expect(
        actual=partition_archive(archive=chunks, chunk_size=5),
        expected=chunks,
    )


def test_partition_rejects_invalid_inputs(tmp_path: Path) -> None:
    """Partitioning rejects missing, empty, conflicting, and invalid inputs.

    Args:
        tmp_path: Isolated test directory.

    """
    missing: Path = tmp_path / "missing.tar"
    manager: ChunkedArchive = ChunkedArchive(path=tmp_path / "chunks")
    with pytest.raises(expected_exception=FileNotFoundError, match="exist"):
        _ = manager.partition(source=missing)
    directory: Path = tmp_path / "directory"
    directory.mkdir()
    with pytest.raises(expected_exception=IsADirectoryError, match="file"):
        _ = manager.partition(source=directory)
    source: Path = _source(tmp_path=tmp_path)
    with pytest.raises(expected_exception=ValueError, match="positive"):
        _ = manager.partition(source=source, chunk_size=0)
    with pytest.raises(expected_exception=ValueError, match="differ"):
        _ = ChunkedArchive(path=source).partition(source=source)
    manager.path.mkdir()
    with pytest.raises(expected_exception=FileExistsError, match="exists"):
        _ = manager.partition(source=source)
    empty: Path = tmp_path / "empty.tar"
    empty.touch()
    with pytest.raises(expected_exception=ValueError, match="metadata"):
        _ = ChunkedArchive(path=tmp_path / "empty.chunks").partition(
            source=empty,
        )


def test_validation_detects_corruption_and_missing_chunks(
    tmp_path: Path,
) -> None:
    """Chunk validation detects content, length, and presence corruption.

    Args:
        tmp_path: Isolated test directory.

    """
    manager: ChunkedArchive = _partition(tmp_path=tmp_path)
    first: Path = manager.path / "chunk-000000"
    first.write_bytes(data=b"xxxxx")
    with pytest.raises(expected_exception=ValueError, match="checksum"):
        _ = manager.validate()
    source: Path = _source(tmp_path=tmp_path)
    _ = manager.partition(source=source, chunk_size=5, replace=True)
    first.write_bytes(data=b"x")
    with pytest.raises(expected_exception=ValueError, match="size"):
        _ = manager.validate()
    _ = manager.partition(source=source, chunk_size=5, replace=True)
    first.unlink()
    with pytest.raises(expected_exception=FileNotFoundError, match="chunk"):
        _ = manager.validate()


def test_reader_reports_incomplete_and_invalid_buffers(tmp_path: Path) -> None:
    """The raw reader fails clearly for truncation and invalid buffers.

    Args:
        tmp_path: Isolated test directory.

    """
    manager: ChunkedArchive = _partition(tmp_path=tmp_path)
    metadata: ArchiveMetadata | None = manager.metadata
    check(condition=metadata is not None, reason="metadata was not loaded")
    chunks: tuple[ChunkMetadata, ...] = (
        () if metadata is None else metadata.chunks
    )
    raw: ChunkReader = ChunkReader(source=manager.path, chunks=chunks)
    with pytest.raises(expected_exception=ValueError, match="writable"):
        _ = raw.readinto(b"readonly")
    raw.close()
    with pytest.raises(expected_exception=ValueError, match="closed"):
        _ = raw.readinto(bytearray(4))
    (manager.path / "chunk-000000").write_bytes(data=b"x")
    with (
        BufferedReader(
            raw=ChunkReader(source=manager.path, chunks=chunks),
        ) as stream,
        pytest.raises(expected_exception=EOFError, match="incomplete"),
    ):
        _ = stream.read()


def test_manifest_and_destination_failures_are_explicit(
    tmp_path: Path,
) -> None:
    """Missing and malformed manifests and destinations fail explicitly.

    Args:
        tmp_path: Isolated test directory.

    """
    absent: ChunkedArchive = ChunkedArchive(path=tmp_path / "absent")
    expect(actual=absent.metadata, expected=None)
    with pytest.raises(expected_exception=FileNotFoundError, match="manifest"):
        _ = absent.validate()
    with pytest.raises(expected_exception=FileNotFoundError, match="manifest"):
        _ = archive_signature(archive=absent.path)
    with (
        pytest.raises(expected_exception=FileNotFoundError, match="manifest"),
        materialized_archive(archive=absent.path),
    ):
        pass
    manager: ChunkedArchive = _partition(tmp_path=tmp_path)
    destination: Path = tmp_path / "existing.tar"
    destination.write_bytes(data=b"old")
    with pytest.raises(expected_exception=FileExistsError, match="exists"):
        _ = manager.materialize(destination=destination)
    _ = manager.materialize(destination=destination, replace=True)
    check(
        condition=destination.stat().st_size > len(b"old"),
        reason="replace failed",
    )
    manifest: Path = manager.path / manager.manifest_name
    manifest.write_text(data="[]", encoding="utf-8")
    malformed: ChunkedArchive = ChunkedArchive(path=manager.path)
    with pytest.raises(expected_exception=TypeError, match="JSON object"):
        _ = malformed.metadata
    manifest.write_text(
        data=dumps(
            obj={
                "format": ChunkedArchive.archive_format,
                "version": ChunkedArchive.archive_version,
                "source": "archive.tar",
                "chunk_size": 5,
                "total_size": 5,
                "sha256": "0" * ChunkedArchive.digest_length,
                "chunks": "invalid",
            },
        ),
        encoding="utf-8",
    )
    malformed = ChunkedArchive(path=manager.path)
    with pytest.raises(expected_exception=TypeError, match="chunks array"):
        _ = malformed.metadata


def test_qemu_base_streams_from_chunks_and_images_lists_them(
    tmp_path: Path,
) -> None:
    """The QEMU runtime extracts and lists a chunk-only compressed archive.

    Args:
        tmp_path: Isolated images root.

    """
    images: Path = tmp_path / "images"
    archives: Path = images / "qemu" / "linux"
    bundle: Path = tmp_path / "linux-arm64-qemu"
    bundle.mkdir()
    (bundle / "manifest.json").write_text(data="{}", encoding="utf-8")
    archive: Path = archives / "linux-arm64-qemu.tar.xz"
    archives.mkdir(parents=True)
    with TarFile.open(name=archive, mode="w:xz") as writer:
        writer.add(name=bundle, arcname=bundle.name)
    chunks: Path = partition_archive(archive=archive, chunk_size=128)
    check(condition=chunks.is_dir(), reason="chunk directory missing")
    base: Path = worker_base(images=images, image="linux-arm64")
    check(
        condition=(base / "manifest.json").is_file(),
        reason="QEMU base was not streamed from chunks",
    )
    output: StringIO = StringIO()
    with patch.object(target=qemu_workers, attribute="stdout", new=output):
        worker_images(images=images)
    check(
        condition="linux-arm64\tqemu\tprepared" in output.getvalue(),
        reason="chunked image was not listed",
    )


def test_docker_load_temporarily_materializes_chunks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Docker receives a temporary complete TAR reconstructed from chunks.

    Args:
        tmp_path: Isolated images root.
        monkeypatch: Docker and readiness dependency replacements.

    """
    images: Path = tmp_path / "images"
    archive: Path = images / "docker" / "linux" / "linux-arm64-docker.tar"
    archive.parent.mkdir(parents=True)
    original: bytes = b"docker-archive-content"
    archive.write_bytes(data=original)
    _ = partition_archive(archive=archive, chunk_size=4)
    public_key: Path = tmp_path / "id_ed25519.pub"
    public_key.write_text(data="ssh-ed25519 test", encoding="utf-8")
    loaded: list[bytes] = []
    load_paths: list[Path] = []

    def fake_run(**kwargs: object) -> CompletedProcess[str]:
        """Emulate Docker inspection, loading, and startup.

        Args:
            **kwargs: Subprocess execution arguments.

        Returns:
            Deterministic Docker command result.

        Raises:
            TypeError: If subprocess arguments are not a list.

        """
        raw_args: object = kwargs.get("args")
        if not isinstance(raw_args, list):
            msg: str = "expected subprocess argument list"
            raise TypeError(msg)
        arguments: list[object] = cast(typ="list[object]", val=raw_args)
        args: list[str] = [str(object=item) for item in arguments]
        return_code: int = 1 if args[1:3] == ["image", "inspect"] else 0
        if args[1:2] == ["load"]:
            load_path: Path = Path(args[args.index("-i") + 1])
            load_paths.append(load_path)
            loaded.append(load_path.read_bytes())
        return CompletedProcess(
            args=args,
            returncode=return_code,
            stdout="container-id",
            stderr="",
        )

    def fake_which(*, cmd: str) -> str:
        """Return a deterministic Docker executable path.

        Args:
            cmd: Requested executable name.

        Returns:
            Synthetic executable path.

        """
        return f"/usr/bin/{cmd}"

    def fake_port() -> int:
        """Return a deterministic forwarded port.

        Returns:
            Synthetic free port.

        """
        return 22022

    def fake_ready(*, port: int, deadline: float) -> bool:
        """Report immediate SSH readiness.

        Args:
            port: Forwarded host port.
            deadline: Readiness deadline.

        Returns:
            ``True``.

        """
        _ = (port, deadline)
        return True

    monkeypatch.setattr(target=qemu_workers, name="run", value=fake_run)
    monkeypatch.setattr(target=qemu_workers, name="which", value=fake_which)
    monkeypatch.setattr(
        target=qemu_workers,
        name="_free_port",
        value=fake_port,
    )
    monkeypatch.setattr(
        target=qemu_workers,
        name="ssh_ready",
        value=fake_ready,
    )
    state: dict[str, Json] = spawn_docker(
        images=images,
        image="linux-arm64",
        name="chunked-docker",
        key=public_key,
    )
    expect(actual=loaded, expected=[original])
    expect(actual=state.get("status"), expected="running")
    check(condition=bool(load_paths), reason="docker load was not called")
    check(
        condition=not load_paths[0].exists(),
        reason="temporary Docker TAR was retained",
    )
