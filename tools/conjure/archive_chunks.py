"""Partition immutable Conjure archives into verified fixed-size chunks."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from io import BufferedReader, RawIOBase
from json import dumps, loads
from pathlib import Path
from shutil import copytree, rmtree
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, ClassVar, cast, final

if TYPE_CHECKING:
    from _hashlib import HASH
    from collections.abc import Buffer, Callable, Generator
    from os import stat_result
type ManifestValue = (
    bool | int | str | list[ManifestValue] | dict[str, ManifestValue] | None
)


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class ChunkMetadata:
    """Describe one archive chunk.

    Attributes:
        name: Sequential chunk filename.
        size: Chunk size in bytes.
        sha256: SHA-256 checksum of the chunk.

    """

    name: str
    size: int
    sha256: str


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class ArchiveMetadata:
    """Describe one partitioned archive file.

    Attributes:
        format: Chunk-set format identifier.
        version: Manifest schema version.
        source: Original archive filename.
        chunk_size: Maximum chunk size in bytes.
        total_size: Original archive size in bytes.
        sha256: SHA-256 checksum of the complete archive.
        chunks: Ordered chunk metadata.

    """

    format: str
    version: int
    source: str
    chunk_size: int
    total_size: int
    sha256: str
    chunks: tuple[ChunkMetadata, ...]

    @property
    def chunk_count(self) -> int:
        """Return the number of archive chunks.

        Returns:
            Number of chunks.

        """
        return len(self.chunks)


@final
class ChunkReader(RawIOBase):
    """Expose ordered chunk files as one readable archive stream.

    Attributes:
        supports_reading: Stable readable-stream capability.

    """

    supports_reading: ClassVar[bool] = True
    _chunks: tuple[ChunkMetadata, ...]
    _file: BufferedReader | None
    _index: int
    _position: int
    _source: Path
    _view_factory: Callable[[Buffer], memoryview]

    def __init__(
        self,
        *,
        source: Path,
        chunks: tuple[ChunkMetadata, ...],
        view_factory: Callable[[Buffer], memoryview] = memoryview,
    ) -> None:
        """Initialize a streaming chunk reader.

        Args:
            source: Directory containing chunk files.
            chunks: Ordered chunk metadata.
            view_factory: Buffer-to-memory-view adapter.

        """
        super().__init__()
        self._source = source
        self._chunks = chunks
        self._index = 0
        self._position = 0
        self._file = None
        self._view_factory = view_factory

    def readable(self) -> bool:
        """Return whether the stream supports reading.

        Returns:
            ``True`` for this reader.

        """
        return self.supports_reading

    def readinto(self, buffer: Buffer, /) -> int:
        """Read continuously across archive chunk boundaries.

        Args:
            buffer: Writable buffer receiving archive bytes.

        Returns:
            Number of bytes read, or zero at end of stream.

        Raises:
            ValueError: If the stream is closed or buffer is readonly.
            EOFError: If a chunk is shorter than its declared size.

        """
        if self.closed:
            msg: str = "Cannot read from a closed chunk stream"
            raise ValueError(msg)
        view: memoryview = self._view_factory(buffer).cast(format="B")
        if view.readonly:
            msg = "Destination buffer must be writable"
            raise ValueError(msg)
        while self._index < len(self._chunks):
            chunk: ChunkMetadata = self._chunks[self._index]
            if self._file is None:
                self._file = (self._source / chunk.name).open(mode="rb")
                self._position = 0
            if self._position == chunk.size:
                self._file.close()
                self._file = None
                self._index += 1
                continue
            reader: BufferedReader = self._file
            size: int = reader.readinto(
                view[: min(len(view), chunk.size - self._position)],
            )
            if size:
                self._position += size
                return size
            if not view:
                return 0
            msg = f"Archive chunk is incomplete: {chunk.name}"
            raise EOFError(msg)
        return 0

    def close(self) -> None:
        """Close the current chunk and reader."""
        if not self.closed:
            try:
                if self._file is not None:
                    self._file.close()
                    self._file = None
            finally:
                super().close()


@final
class ChunkedArchive:
    """Create, inspect, validate, and reconstruct partitioned archives.

    Attributes:
        manifest_name: Chunk-set manifest filename.
        archive_format: Stable chunk-set format identifier.
        archive_version: Supported manifest version.
        default_chunk_size: Default maximum chunk size in bytes.
        buffer_size: Streaming validation and reconstruction buffer size.
        digest_length: Required SHA-256 hexadecimal digest length.
        path: Directory containing or receiving archive chunks.

    """

    manifest_name: ClassVar[str] = "manifest.json"
    archive_format: ClassVar[str] = "conjure-archive-chunks"
    archive_version: ClassVar[int] = 1
    default_chunk_size: ClassVar[int] = 64 * 1024 * 1024
    buffer_size: ClassVar[int] = 1024 * 1024
    digest_length: ClassVar[int] = 64
    _metadata: ArchiveMetadata | None
    path: Path

    def __init__(self, *, path: Path) -> None:
        """Initialize a chunk-set manager.

        Args:
            path: Directory containing or receiving archive chunks.

        """
        self.path = path
        self._metadata = None

    @property
    def metadata(self) -> ArchiveMetadata | None:
        """Load and return immutable chunk-set metadata.

        Returns:
            Archive metadata, or ``None`` when no manifest exists.

        Raises:
            TypeError: If manifest fields have invalid types.
            ValueError: If manifest structure is inconsistent.

        """
        if self._metadata is not None:
            return self._metadata
        manifest: Path = self.path / self.manifest_name
        if not manifest.is_file():
            return None
        decoded_value: ManifestValue = cast(
            typ="ManifestValue",
            val=loads(s=manifest.read_text(encoding="utf-8")),
        )
        if not isinstance(decoded_value, dict):
            msg: str = "Archive manifest must contain a JSON object"
            raise TypeError(msg)
        fields: dict[str, ManifestValue] = decoded_value
        raw_chunks: ManifestValue = fields.get("chunks")
        if not isinstance(raw_chunks, list):
            msg = "Archive manifest must contain a chunks array"
            raise TypeError(msg)
        entries: list[ManifestValue] = raw_chunks
        chunks: list[ChunkMetadata] = []
        for raw_entry in entries:
            if not isinstance(raw_entry, dict):
                msg = "Invalid archive chunk metadata"
                raise TypeError(msg)
            entry: dict[str, ManifestValue] = raw_entry
            chunks.append(
                ChunkMetadata(
                    name=self._field(data=entry, name="name", expected=str),
                    size=self._field(data=entry, name="size", expected=int),
                    sha256=self._field(
                        data=entry,
                        name="sha256",
                        expected=str,
                    ),
                ),
            )
        metadata: ArchiveMetadata = ArchiveMetadata(
            format=self._field(data=fields, name="format", expected=str),
            version=self._field(data=fields, name="version", expected=int),
            source=self._field(data=fields, name="source", expected=str),
            chunk_size=self._field(
                data=fields,
                name="chunk_size",
                expected=int,
            ),
            total_size=self._field(
                data=fields,
                name="total_size",
                expected=int,
            ),
            sha256=self._field(data=fields, name="sha256", expected=str),
            chunks=tuple(chunks),
        )
        self._validate_metadata(metadata=metadata)
        self._metadata = metadata
        return metadata

    def partition(
        self,
        *,
        source: Path,
        chunk_size: int = default_chunk_size,
        replace: bool = False,
        remove_source: bool = False,
        temporary_directory: Path | None = None,
    ) -> ArchiveMetadata:
        """Partition one existing archive file without recompressing it.

        Args:
            source: Complete QEMU or Docker archive file.
            chunk_size: Maximum chunk size in bytes.
            replace: Replace an existing chunk set.
            remove_source: Remove the complete archive after success.
            temporary_directory: Directory used to stage generated chunks.

        Returns:
            Immutable metadata for the generated chunks.

        Raises:
            FileNotFoundError: If the source archive is absent.
            IsADirectoryError: If the source is not a regular file.
            FileExistsError: If the destination exists without replacement.
            ValueError: If the chunk size or paths are invalid.

        """
        if not source.exists():
            msg: str = f"Archive does not exist: {source}"
            raise FileNotFoundError(msg)
        if not source.is_file():
            msg = f"Archive must be a file: {source}"
            raise IsADirectoryError(msg)
        if chunk_size <= 0:
            msg = "Chunk size must be positive"
            raise ValueError(msg)
        if source.resolve() == self.path.resolve():
            msg = "Chunk directory must differ from the source archive"
            raise ValueError(msg)
        if self.path.exists() and not replace:
            msg = f"Chunk destination already exists: {self.path}"
            raise FileExistsError(msg)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        metadata: ArchiveMetadata
        temporary_root: Path = (
            self.path.parent
            if temporary_directory is None
            else temporary_directory.expanduser().resolve()
        )
        temporary_root.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(
            prefix=f".{self.path.name}-",
            dir=temporary_root,
        ) as temporary_text:
            staging: Path = Path(temporary_text) / self.path.name
            staging.mkdir()
            chunks: list[ChunkMetadata] = []
            complete_digest: HASH = sha256()
            total_size: int = 0
            with source.open(mode="rb") as archive:
                index: int = 0
                while data := archive.read(chunk_size):
                    name: str = f"chunk-{index:06d}"
                    (staging / name).write_bytes(data=data)
                    chunks.append(
                        ChunkMetadata(
                            name=name,
                            size=len(data),
                            sha256=sha256(data=data).hexdigest(),
                        ),
                    )
                    complete_digest.update(data)
                    total_size += len(data)
                    index += 1
            metadata = ArchiveMetadata(
                format=self.archive_format,
                version=self.archive_version,
                source=source.name,
                chunk_size=chunk_size,
                total_size=total_size,
                sha256=complete_digest.hexdigest(),
                chunks=tuple(chunks),
            )
            self._validate_metadata(metadata=metadata)
            (staging / self.manifest_name).write_text(
                data=dumps(
                    obj={
                        "format": metadata.format,
                        "version": metadata.version,
                        "source": metadata.source,
                        "chunk_size": metadata.chunk_size,
                        "total_size": metadata.total_size,
                        "sha256": metadata.sha256,
                        "chunks": [
                            {
                                "name": chunk.name,
                                "size": chunk.size,
                                "sha256": chunk.sha256,
                            }
                            for chunk in metadata.chunks
                        ],
                    },
                    indent=2,
                    sort_keys=True,
                )
                + "\n",
                encoding="utf-8",
            )
            self._commit_staging(staging=staging)
        self._metadata = metadata
        if remove_source:
            source.unlink()
        return metadata

    def validate(self) -> bool:
        """Verify chunk names, sizes, ordering, and checksums.

        Returns:
            ``True`` when the complete archive is valid.

        Raises:
            FileNotFoundError: If the manifest or a chunk is missing.
            ValueError: If sizes, ordering, or checksums are invalid.

        """
        metadata: ArchiveMetadata | None = self.metadata
        if metadata is None:
            msg: str = f"Archive manifest not found: {self.path}"
            raise FileNotFoundError(msg)
        complete_digest: HASH = sha256()
        total_size: int = sum(
            self._validate_chunk(
                directory=self.path,
                metadata=metadata,
                chunk=chunk,
                index=index,
                complete_digest=complete_digest,
            )
            for index, chunk in enumerate(iterable=metadata.chunks)
        )
        if total_size != metadata.total_size:
            msg = "Archive total size does not match manifest"
            raise ValueError(msg)
        if complete_digest.hexdigest() != metadata.sha256:
            msg = "Archive checksum does not match manifest"
            raise ValueError(msg)
        return True

    def open(self, *, verify: bool = True) -> BufferedReader:
        """Open the ordered chunks as one buffered binary stream.

        Args:
            verify: Validate every chunk before opening the stream.

        Returns:
            Buffered reader over the complete archive bytes.

        Raises:
            FileNotFoundError: If the manifest is absent.
            ValueError: If verification fails.

        """
        metadata: ArchiveMetadata | None = self.metadata
        if metadata is None:
            msg: str = f"Archive manifest not found: {self.path}"
            raise FileNotFoundError(msg)
        if verify:
            self.validate()
        return BufferedReader(
            raw=ChunkReader(source=self.path, chunks=metadata.chunks),
            buffer_size=self.buffer_size,
        )

    def materialize(
        self,
        *,
        destination: Path,
        replace: bool = False,
        verify: bool = True,
    ) -> Path:
        """Reconstruct the original archive file atomically.

        Args:
            destination: Complete archive file to write.
            replace: Replace an existing destination file.
            verify: Validate chunks before reconstruction.

        Returns:
            Reconstructed archive path.

        Raises:
            FileExistsError: If the destination exists without replacement.
            FileNotFoundError: If chunk metadata is absent.
            ValueError: If chunk verification fails.

        """
        if destination.exists() and not replace:
            msg: str = f"Archive destination already exists: {destination}"
            raise FileExistsError(msg)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary: Path = destination.with_name(
            name=destination.name + ".partial",
        )
        temporary.unlink(missing_ok=True)
        try:
            with (
                self.open(verify=verify) as source,
                temporary.open(mode="xb") as output,
            ):
                while data := source.read(self.buffer_size):
                    _ = output.write(data)
            _ = temporary.replace(target=destination)
        finally:
            temporary.unlink(missing_ok=True)
        return destination

    @classmethod
    def _validate_metadata(cls, *, metadata: ArchiveMetadata) -> None:
        """Validate manifest structure without reading chunk contents.

        Args:
            metadata: Parsed archive metadata.

        Raises:
            ValueError: If metadata is unsupported or inconsistent.

        """
        source: Path = Path(metadata.source)
        if metadata.format != cls.archive_format:
            msg: str = f"Unsupported archive format: {metadata.format}"
            raise ValueError(msg)
        if metadata.version != cls.archive_version:
            msg = f"Unsupported archive version: {metadata.version}"
            raise ValueError(msg)
        if (
            metadata.chunk_size <= 0
            or metadata.total_size <= 0
            or not metadata.chunks
            or source.name != metadata.source
            or metadata.source in {"", ".", ".."}
            or "\\" in metadata.source
            or "/" in metadata.source
            or len(metadata.sha256) != cls.digest_length
        ):
            msg = "Invalid archive metadata"
            raise ValueError(msg)

    @classmethod
    def _validate_chunk(
        cls,
        *,
        directory: Path,
        metadata: ArchiveMetadata,
        chunk: ChunkMetadata,
        index: int,
        complete_digest: HASH,
    ) -> int:
        """Validate one chunk and extend the complete archive checksum.

        Args:
            directory: Chunk-set directory.
            metadata: Owning archive metadata.
            chunk: Chunk metadata to validate.
            index: Zero-based chunk position.
            complete_digest: Mutable complete-archive checksum.

        Returns:
            Validated chunk size.

        Raises:
            FileNotFoundError: If the chunk file is missing.
            ValueError: If ordering, size, or checksum is invalid.

        """
        if chunk.name != f"chunk-{index:06d}":
            msg: str = f"Invalid chunk order: {chunk.name}"
            raise ValueError(msg)
        if (
            chunk.size <= 0
            or chunk.size > metadata.chunk_size
            or (
                index < metadata.chunk_count - 1
                and chunk.size != metadata.chunk_size
            )
        ):
            msg = f"Invalid chunk size: {chunk.name}"
            raise ValueError(msg)
        path: Path = directory / chunk.name
        if not path.is_file():
            msg = f"Missing archive chunk: {path}"
            raise FileNotFoundError(msg)
        digest: HASH = sha256()
        size: int = 0
        with path.open(mode="rb") as chunk_file:
            while data := chunk_file.read(cls.buffer_size):
                digest.update(data)
                complete_digest.update(data)
                size += len(data)
        if size != chunk.size:
            msg = f"Invalid chunk size: {path}"
            raise ValueError(msg)
        if digest.hexdigest() != chunk.sha256:
            msg = f"Invalid chunk checksum: {path}"
            raise ValueError(msg)
        return size

    @staticmethod
    def _field[T: (str, int)](
        *,
        data: dict[str, ManifestValue],
        name: str,
        expected: type[T],
    ) -> T:
        """Read one strictly typed manifest field.

        Args:
            data: Validated manifest mapping.
            name: Field name.
            expected: Required field type.

        Returns:
            Validated field value.

        Raises:
            TypeError: If the field is missing or has the wrong type.

        """
        value: ManifestValue = data.get(name)
        if not isinstance(value, expected) or type(value) is not expected:
            msg: str = f"Invalid manifest field: {name}"
            raise TypeError(msg)
        return value

    def _commit_staging(self, *, staging: Path) -> None:
        """Copy a temporary chunk set beside its destination and commit it.

        Args:
            staging: Complete generated chunk directory.

        """
        if self.path.is_dir():
            rmtree(path=self.path)
        elif self.path.exists():
            self.path.unlink()
        destination_staging: Path = self.path.with_name(
            name=self.path.name + ".partial",
        )
        if destination_staging.is_dir():
            rmtree(path=destination_staging)
        elif destination_staging.exists():
            destination_staging.unlink()
        _ = copytree(src=staging, dst=destination_staging)
        _ = destination_staging.replace(target=self.path)


def chunk_directory(*, archive: Path) -> Path:
    """Return the canonical chunk directory for one archive path.

    Args:
        archive: Complete archive path.

    Returns:
        Sibling path with the ``.chunks`` suffix.

    """
    return archive.with_name(name=archive.name + ".chunks")


def plain_archive(*, path: Path) -> Path:
    """Return the complete archive path represented by a chunk directory.

    Args:
        path: Complete archive or ``.chunks`` directory path.

    Returns:
        Corresponding complete archive path.

    """
    return (
        path.with_name(name=path.name.removesuffix(".chunks"))
        if path.name.endswith(".chunks")
        else path
    )


def resolve_archive(*, archive: Path) -> Path:
    """Resolve an existing complete archive or its chunk directory.

    Args:
        archive: Preferred complete archive path.

    Returns:
        Existing complete file, existing chunk directory, or the input path.

    """
    if archive.is_file():
        return archive
    chunks: Path = chunk_directory(archive=archive)
    return chunks if chunks.is_dir() else archive


def archive_exists(*, archive: Path) -> bool:
    """Return whether a complete or partitioned archive exists.

    Args:
        archive: Preferred complete archive path.

    Returns:
        ``True`` for a complete file or manifested chunk directory.

    """
    resolved: Path = resolve_archive(archive=archive)
    return resolved.is_file() or (
        resolved.is_dir()
        and (resolved / ChunkedArchive.manifest_name).is_file()
    )


def partition_archive(
    *,
    archive: Path,
    chunk_size: int,
    replace: bool = False,
    remove_source: bool = True,
    temporary_directory: Path | None = None,
) -> Path:
    """Partition one archive or reuse an existing verified chunk set.

    Args:
        archive: Complete archive file or existing chunk directory.
        chunk_size: Maximum chunk size in bytes.
        replace: Replace an existing chunk set.
        remove_source: Remove the complete file after success.
        temporary_directory: Directory used while constructing the chunk set.

    Returns:
        Verified chunk-directory path.

    """
    if archive.is_dir():
        _ = ChunkedArchive(path=archive).validate()
        return archive
    destination: Path = chunk_directory(archive=archive)
    _ = ChunkedArchive(path=destination).partition(
        source=archive,
        chunk_size=chunk_size,
        replace=replace,
        remove_source=remove_source,
        temporary_directory=temporary_directory,
    )
    return destination


def archive_signature(*, archive: Path) -> str:
    """Return a stable cache signature for an archive representation.

    Args:
        archive: Complete archive or chunk-directory path.

    Returns:
        Path, size, timestamp, and checksum identity string.

    Raises:
        FileNotFoundError: If the archive representation is absent.

    """
    if archive.is_file():
        stat: stat_result = archive.stat()
        return f"{archive.resolve()}:{stat.st_size}:{stat.st_mtime_ns}"
    manager: ChunkedArchive = ChunkedArchive(path=archive)
    metadata: ArchiveMetadata | None = manager.metadata
    if metadata is None:
        msg: str = f"Archive manifest not found: {archive}"
        raise FileNotFoundError(msg)
    manifest_stat: stat_result = (archive / manager.manifest_name).stat()
    return (
        f"{archive.resolve()}:{metadata.total_size}:"
        f"{manifest_stat.st_mtime_ns}:{metadata.sha256}"
    )


@contextmanager
def opened_archive(
    *,
    archive: Path,
    verify: bool = True,
) -> Generator[BufferedReader]:
    """Open a complete or partitioned archive as one binary stream.

    Args:
        archive: Complete archive or chunk-directory path.
        verify: Validate a chunk set before streaming it.

    Yields:
        Buffered archive stream.

    """
    if archive.is_file():
        with archive.open(mode="rb") as stream:
            yield stream
        return
    with ChunkedArchive(path=archive).open(verify=verify) as stream:
        yield stream


@contextmanager
def materialized_archive(
    *,
    archive: Path,
    temporary_directory: Path | None = None,
) -> Generator[Path]:
    """Yield a complete archive path, reconstructing chunks temporarily.

    Args:
        archive: Complete archive or chunk-directory path.
        temporary_directory: Root for temporary archive reconstruction.

    Yields:
        Complete archive file suitable for tools requiring a filename.

    Raises:
        FileNotFoundError: If a chunk-set manifest is absent.

    """
    if archive.is_file():
        yield archive
        return
    manager: ChunkedArchive = ChunkedArchive(path=archive)
    metadata: ArchiveMetadata | None = manager.metadata
    if metadata is None:
        msg: str = f"Archive manifest not found: {archive}"
        raise FileNotFoundError(msg)
    temporary_root: Path | None = (
        None
        if temporary_directory is None
        else temporary_directory.expanduser().resolve()
    )
    if temporary_root is not None:
        temporary_root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(
        prefix="conjure-archive-",
        dir=temporary_root,
    ) as temporary_text:
        destination: Path = Path(temporary_text) / metadata.source
        _ = manager.materialize(destination=destination)
        yield destination
