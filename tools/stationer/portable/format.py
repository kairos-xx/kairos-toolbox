"""Authenticated Stationer portable backend v2 binary container format."""

from __future__ import annotations

from hashlib import sha256
from json import JSONDecodeError, dumps, loads
from re import Pattern, fullmatch
from re import compile as re_compile
from struct import Struct
from typing import TYPE_CHECKING, Final, cast, final

from tools.stationer.portable.errors import ContainerError
from tools.stationer.portable.models import (
    ContainerResource,
    ResourceKind,
    ResourceMode,
)

if TYPE_CHECKING:
    from pathlib import Path

    from tools.stationer.portable.json_types import JSONObject, JSONValue


@final
class Format:
    """Encode, validate, and decode the v2 resource container.

    Attributes:
        magic: Leading bytes identifying a Stationer portable backend v2
            footer.
        version: Container format version written and required.
        minimum_reader: Oldest format version a reader must support.
        footer: Binary layout of the authenticated trailing footer.
        max_index: Largest accepted index size in bytes.
        max_resources: Largest accepted resource count.

    """

    magic: Final[bytes] = b"STATIONERv2\0\0\0\0\0"
    version: Final[int] = 2
    minimum_reader: Final[int] = 2
    footer: Final[Struct] = Struct(format="<16sIQQ32s")
    max_index: Final[int] = 16 * 1024 * 1024
    max_resources: Final[int] = 256
    _safe_name: Final[Pattern[str]] = re_compile(
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,254}$",
    )

    @classmethod
    def validate_name(cls, *, name: str) -> None:
        """Reject traversal, absolute, control, and ambiguous names.

        Args:
            name: Resource name to validate.

        Raises:
            ContainerError: When the name is unsafe.

        """
        if not cls._safe_name.fullmatch(string=name) or name in {".", ".."}:
            msg: str = f"Unsafe resource name: {name!r}"
            raise ContainerError(msg)

    @classmethod
    def append(
        cls,
        *,
        path: Path,
        resources: tuple[
            tuple[str, ResourceKind, ResourceMode, Path, bool],
            ...,
        ],
        metadata: dict[str, str] | None = None,
    ) -> None:
        """Append deterministic resources, authenticated index, and footer.

        Args:
            path: Existing native artifact to extend in place.
            resources: ``(name, kind, mode, source, executable)`` tuples.
            metadata: Optional application metadata recorded in the index.

        Raises:
            ContainerError: When a name is unsafe or duplicated, the resource
                count or index size exceeds the format limits, or the
                resources do not contain exactly one PYZ.

        """
        if len(resources) > cls.max_resources:
            msg: str = "Too many embedded resources."
            raise ContainerError(msg)
        names: set[str] = set()
        pyz_count: int = 0
        entries: list[dict[str, str | int | bool]] = []
        with path.open(mode="ab") as stream:
            for name, kind, mode, source, executable in resources:
                cls.validate_name(name=name)
                if name in names:
                    msg = f"Duplicate resource name: {name}"
                    raise ContainerError(msg)
                names.add(name)
                pyz_count += int(kind is ResourceKind.PYZ)
                payload: bytes = source.read_bytes()
                offset: int = stream.tell()
                stream.write(payload)
                entries.append(
                    {
                        "executable": executable,
                        "kind": kind.value,
                        "mode": mode.value,
                        "name": name,
                        "offset": offset,
                        "sha256": sha256(data=payload).hexdigest(),
                        "size": len(payload),
                    },
                )
            if pyz_count != 1:
                msg = "Container requires exactly one PYZ resource."
                raise ContainerError(msg)
            index: bytes = dumps(
                obj={
                    "application": metadata or {},
                    "features": [],
                    "format": cls.version,
                    "minimum_reader": cls.minimum_reader,
                    "resources": entries,
                },
                ensure_ascii=True,
                separators=(",", ":"),
                sort_keys=True,
            ).encode()
            if len(index) > cls.max_index:
                msg = "Container index is too large."
                raise ContainerError(msg)
            io: int = stream.tell()
            stream.write(index)
            stream.write(
                cls.footer.pack(
                    cls.magic,
                    cls.version,
                    io,
                    len(index),
                    sha256(data=index).digest(),
                ),
            )

    @classmethod
    def read(
        cls,
        *,
        path: Path,
    ) -> tuple[tuple[ContainerResource, ...], int, int]:
        """Read and strictly authenticate a container index.

        Args:
            path: Native artifact carrying a container.

        Returns:
            The validated resources, the index offset, and the index size.

        Raises:
            ContainerError: When the container is missing, unsupported,
                tampered with, or internally inconsistent.

        """
        size: int = path.stat().st_size
        if size < cls.footer.size:
            msg: str = (
                "File is too small to be a Stationer portable backend "
                "container."
            )
            raise ContainerError(msg)
        index, offset, index_size = cls._index(path=path, size=size)
        decoded: JSONObject = cls._decoded(index=index)
        resources: tuple[ContainerResource, ...] = cls._entries(
            raw=decoded.get("resources"),
            index_offset=offset,
        )
        return resources, offset, index_size

    @classmethod
    def _index(cls, *, path: Path, size: int) -> tuple[bytes, int, int]:
        """Read and authenticate the index; return it with its bounds.

        Args:
            path: Native artifact carrying a container.
            size: Total file size in bytes.

        Returns:
            The raw index bytes, its offset, and its size.

        Raises:
            ContainerError: When the footer is unsupported, the index bounds
                are invalid, or the index digest mismatches.

        """
        with path.open(mode="rb") as stream:
            stream.seek(size - cls.footer.size)
            footer: bytes = stream.read(cls.footer.size)
            magic, version, offset, index_size, digest = cls.footer.unpack(
                footer,
            )
            if magic != cls.magic or version != cls.version:
                msg: str = "Unsupported Stationer portable backend container."
                raise ContainerError(msg)
            limit: int = size - cls.footer.size
            if (
                index_size > cls.max_index
                or offset > limit
                or index_size > limit - offset
            ):
                msg = "Invalid container index bounds."
                raise ContainerError(msg)
            stream.seek(offset)
            index: bytes = stream.read(index_size)
        if sha256(data=index).digest() != digest:
            msg = "Container index SHA-256 mismatch."
            raise ContainerError(msg)
        return index, offset, index_size

    @classmethod
    def _decoded(cls, *, index: bytes) -> JSONObject:
        """Decode the index JSON and enforce reader compatibility.

        Args:
            index: Raw index bytes.

        Returns:
            The decoded index object.

        Raises:
            ContainerError: When the index is not a JSON object or requires
                a newer reader.

        """
        try:
            decoded: JSONValue = cast(
                typ="JSONValue",
                val=loads(s=index.decode(encoding="utf-8")),
            )
        except (UnicodeDecodeError, JSONDecodeError) as error:
            msg: str = "Malformed container index."
            raise ContainerError(msg) from error
        if not isinstance(decoded, dict):
            msg = "Malformed container index."
            raise ContainerError(msg)
        table: JSONObject = decoded
        minimum: JSONValue = table.get("minimum_reader", cls.minimum_reader)
        if not isinstance(minimum, int) or minimum > cls.version:
            msg = "Container requires a newer reader."
            raise ContainerError(msg)
        return table

    @classmethod
    def _entry(
        cls,
        *,
        item: JSONValue,
        index_offset: int,
    ) -> ContainerResource:
        """Validate one decoded resource entry.

        Args:
            item: One decoded resource entry.
            index_offset: Byte offset of the index inside the container.

        Returns:
            The validated resource.

        Raises:
            ContainerError: When the entry is not a table, its fields are
                invalid, or its payload bounds or digest are inconsistent.

        """
        if not isinstance(item, dict):
            msg: str = "Invalid resource entry."
            raise ContainerError(msg)
        entry: JSONObject = item
        try:
            name: str = str(object=entry["name"])
            kind: ResourceKind = ResourceKind(value=str(object=entry["kind"]))
            mode: ResourceMode = ResourceMode(value=str(object=entry["mode"]))
            offset: int = int(str(object=entry["offset"]))
            rsize: int = int(str(object=entry["size"]))
            sha: str = str(object=entry["sha256"])
            executable: bool = bool(entry["executable"])
        except (KeyError, ValueError, TypeError) as error:
            msg = "Invalid resource fields."
            raise ContainerError(msg) from error
        cls.validate_name(name=name)
        if (
            offset < 0
            or rsize < 0
            or offset > index_offset
            or rsize > index_offset - offset
        ):
            msg = f"Invalid bounds: {name}"
            raise ContainerError(msg)
        if not fullmatch(pattern=r"[0-9a-f]{64}", string=sha):
            msg = f"Invalid SHA-256: {name}"
            raise ContainerError(msg)
        return ContainerResource(
            name=name,
            kind=kind,
            mode=mode,
            offset=offset,
            size=rsize,
            sha256=sha,
            executable=executable,
        )

    @classmethod
    def _entries(
        cls,
        *,
        raw: JSONValue,
        index_offset: int,
    ) -> tuple[ContainerResource, ...]:
        """Validate the complete resource list.

        Args:
            raw: Decoded ``resources`` value.
            index_offset: Byte offset of the index inside the container.

        Returns:
            The validated resources.

        Raises:
            ContainerError: When the list is malformed, names repeat, payload
                spans overlap, or the PYZ count is not exactly one.

        """
        if not isinstance(raw, list):
            msg: str = "Invalid resource list."
            raise ContainerError(msg)
        items: list[JSONValue] = raw
        if len(items) > cls.max_resources:
            msg = "Invalid resource list."
            raise ContainerError(msg)
        result: list[ContainerResource] = []
        names: set[str] = set()
        spans: list[tuple[int, int]] = []
        pyz_count: int = 0
        for item in items:
            resource: ContainerResource = cls._entry(
                item=item,
                index_offset=index_offset,
            )
            if resource.name in names:
                msg = f"Duplicate resource name: {resource.name}"
                raise ContainerError(msg)
            span: tuple[int, int] = (
                resource.offset,
                resource.offset + resource.size,
            )
            if any(span[0] < end and start < span[1] for start, end in spans):
                msg = f"Overlapping resource: {resource.name}"
                raise ContainerError(msg)
            spans.append(span)
            names.add(resource.name)
            pyz_count += int(resource.kind is ResourceKind.PYZ)
            result.append(resource)
        if pyz_count != 1:
            msg = "Container requires exactly one PYZ resource."
            raise ContainerError(msg)
        return tuple(result)
