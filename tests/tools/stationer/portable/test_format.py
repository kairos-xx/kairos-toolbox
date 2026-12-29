# Copyright (c) 2026 Project contributors.
"""Exercise the container format's rejection and bounds-checking paths."""

from __future__ import annotations

from hashlib import sha256
from json import dumps
from typing import TYPE_CHECKING, Final, final

from tools.stationer.portable.errors import ContainerError
from tools.stationer.portable.format import Format
from tools.stationer.portable.models import ResourceKind, ResourceMode

from .helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path

    from tools.stationer.portable.json_types import JSONValue


@final
class Constants:
    """Group test constants.

    Attributes:
        over_limit: Resource count exceeding the format maximum.
        entry_count: Entries written into the standard crafted index.
        payload_size: Bytes of payload preceding crafted indexes.

    """

    over_limit: Final[int] = Format.max_resources + 1
    entry_count: Final[int] = 2
    payload_size: Final[int] = 20


def _artifact(*, tmp_path: Path, index: bytes) -> Path:
    """Write a file carrying a crafted index and authentic footer.

    Args:
        tmp_path: Scratch directory.
        index: Raw index bytes.

    Returns:
        The artifact path.

    """
    artifact: Path = tmp_path / "app"
    payload: bytes = b"P" * Constants.payload_size
    artifact.write_bytes(
        data=payload
        + index
        + Format.footer.pack(
            Format.magic,
            Format.version,
            len(payload),
            len(index),
            sha256(data=index).digest(),
        ),
    )
    return artifact


def _index(*, resources: JSONValue, **extra: JSONValue) -> bytes:
    """Serialize a crafted index object.

    Args:
        resources: Raw ``resources`` value.
        extra: Additional index keys.

    Returns:
        The encoded index.

    """
    return dumps(
        obj={"format": Format.version, "resources": resources, **extra},
    ).encode()


def _rejected(*, tmp_path: Path, index: bytes) -> str:
    """Return the rejection reason for a crafted artifact.

    Args:
        tmp_path: Scratch directory.
        index: Raw index bytes.

    Returns:
        The ContainerError message, empty when the read succeeds.

    """
    try:
        Format.read(path=_artifact(tmp_path=tmp_path, index=index))
    except ContainerError as error:
        return str(object=error)
    return ""


def _entry(
    *,
    name: str,
    kind: str = "file",
    offset: int = 0,
    size: int = 5,
    sha256_text: str = "0" * 64,
) -> dict[str, str | int | bool]:
    """Build one crafted resource entry.

    Args:
        name: Resource name.
        kind: Resource kind.
        offset: Payload offset.
        size: Payload size.
        sha256_text: Hex digest text.

    Returns:
        The index entry.

    """
    return {
        "executable": False,
        "kind": kind,
        "mode": "cache",
        "name": name,
        "offset": offset,
        "sha256": sha256_text,
        "size": size,
    }


def test_append_rejects_too_many_resources(tmp_path: Path) -> None:
    """Appending beyond the resource limit fails fast.

    Args:
        tmp_path: Scratch directory.

    """
    artifact: Path = tmp_path / "app"
    artifact.write_bytes(data=b"N")
    payload: Path = tmp_path / "p"
    payload.write_bytes(data=b"x")
    raised: bool = False
    try:
        Format.append(
            path=artifact,
            resources=tuple(
                (
                    f"r{i}",
                    ResourceKind.FILE,
                    ResourceMode.CACHE,
                    payload,
                    False,
                )
                for i in range(Constants.over_limit)
            ),
        )
    except ContainerError:
        raised = True
    check(condition=raised, reason="oversized resource sets must fail")


def test_append_rejects_oversized_index(tmp_path: Path) -> None:
    """Metadata that inflates the index past its limit is rejected.

    Args:
        tmp_path: Scratch directory.

    """
    artifact: Path = tmp_path / "app"
    artifact.write_bytes(data=b"N")
    payload: Path = tmp_path / "p"
    payload.write_bytes(data=b"x")
    raised: bool = False
    try:
        Format.append(
            path=artifact,
            resources=(
                (
                    "application.pyz",
                    ResourceKind.PYZ,
                    ResourceMode.CACHE,
                    payload,
                    False,
                ),
            ),
            metadata={"name": "x" * Format.max_index},
        )
    except ContainerError:
        raised = True
    check(condition=raised, reason="oversized indexes must fail")


def test_read_rejects_missing_and_foreign_containers(tmp_path: Path) -> None:
    """Tiny files and foreign footers are rejected before the index.

    Args:
        tmp_path: Scratch directory.

    """
    artifact: Path = tmp_path / "app"
    artifact.write_bytes(data=b"tiny")
    raised: bool = False
    try:
        Format.read(path=artifact)
    except ContainerError:
        raised = True
    check(condition=raised, reason="tiny files must be rejected")
    artifact.write_bytes(
        data=b"P" * Constants.payload_size
        + Format.footer.pack(b"NOT-PORTABLE-MAGIC", 99, 0, 0, b"0" * 32),
    )
    raised = False
    try:
        Format.read(path=artifact)
    except ContainerError:
        raised = True
    check(condition=raised, reason="foreign footers must be rejected")


def test_read_rejects_out_of_bounds_index(tmp_path: Path) -> None:
    """Index bounds beyond the payload region are rejected.

    Args:
        tmp_path: Scratch directory.

    """
    artifact: Path = tmp_path / "app"
    artifact.write_bytes(
        data=b"P" * Constants.payload_size
        + Format.footer.pack(
            Format.magic,
            Format.version,
            0,
            Constants.payload_size + 1,
            b"0" * 32,
        ),
    )
    raised: bool = False
    try:
        Format.read(path=artifact)
    except ContainerError:
        raised = True
    check(condition=raised, reason="out-of-bounds indexes must be rejected")


def test_read_rejects_malformed_indexes(tmp_path: Path) -> None:
    """Undecodable, non-object, and incompatible indexes are rejected.

    Args:
        tmp_path: Scratch directory.

    """
    for index in (b"not json{", b"[1,2]"):
        check(
            condition="Malformed" in _rejected(tmp_path=tmp_path, index=index),
            reason="malformed indexes must be rejected",
        )
    check(
        condition="newer reader"
        in _rejected(
            tmp_path=tmp_path,
            index=_index(resources=[], minimum_reader=Format.version + 1),
        ),
        reason="incompatible indexes must be rejected",
    )


def test_read_rejects_malformed_resource_lists(tmp_path: Path) -> None:
    """Non-list, oversized, and duplicated resource lists are rejected.

    Args:
        tmp_path: Scratch directory.

    """
    for resources in (
        "x",
        [_entry(name=f"r{i}") for i in range(Constants.over_limit)],
        [_entry(name="same"), _entry(name="same")],
    ):
        message: str = _rejected(
            tmp_path=tmp_path,
            index=_index(resources=resources),
        )
        check(condition=bool(message), reason="bad resource lists must fail")


def test_read_rejects_malformed_entries(tmp_path: Path) -> None:
    """Non-table, incomplete, and out-of-bounds entries are rejected.

    Args:
        tmp_path: Scratch directory.

    """
    for resources in (
        [1],
        [{"name": "x"}],
        [_entry(name="a", kind="pyz", offset=Constants.payload_size + 1)],
        [_entry(name="a", kind="pyz", sha256_text="not-hex")],
    ):
        message: str = _rejected(
            tmp_path=tmp_path,
            index=_index(resources=resources),
        )
        check(condition=bool(message), reason="malformed entries must fail")


def test_read_rejects_overlap_and_missing_pyz(tmp_path: Path) -> None:
    """Overlapping spans and absent PYZ resources are rejected.

    Args:
        tmp_path: Scratch directory.

    """
    overlapping: str = _rejected(
        tmp_path=tmp_path,
        index=_index(
            resources=[
                _entry(name="a", offset=0, size=10),
                _entry(name="b", offset=5, size=10),
            ],
        ),
    )
    check(
        condition="Overlapping" in overlapping,
        reason="overlapping spans must be rejected",
    )
    missing: str = _rejected(
        tmp_path=tmp_path,
        index=_index(resources=[_entry(name="a", offset=0, size=5)]),
    )
    check(
        condition="exactly one PYZ" in missing,
        reason="containers require exactly one PYZ",
    )


def test_read_accepts_crafted_container(tmp_path: Path) -> None:
    """A crafted but internally consistent container reads back.

    Args:
        tmp_path: Scratch directory.

    """
    entries: list[dict[str, str | int | bool]] = [
        _entry(name="application.pyz", kind="pyz", offset=0, size=5),
        _entry(name="data", offset=5, size=5),
    ]
    resources, offset, index_size = Format.read(
        path=_artifact(tmp_path=tmp_path, index=_index(resources=entries)),
    )
    expect(actual=len(resources), expected=Constants.entry_count)
    expect(actual=offset, expected=Constants.payload_size)
    check(condition=index_size > 0, reason="the index size should be reported")
