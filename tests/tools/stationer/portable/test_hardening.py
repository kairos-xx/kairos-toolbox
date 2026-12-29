# Copyright (c) 2026 Project contributors.
"""Production hardening tests."""

from __future__ import annotations

from typing import TYPE_CHECKING

from tools.stationer.portable.cache import Cache
from tools.stationer.portable.container import Container
from tools.stationer.portable.errors import ContainerError
from tools.stationer.portable.format import Format
from tools.stationer.portable.models import ResourceKind, ResourceMode

from .helpers import check

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def _artifact(tmp_path: Path) -> Path:
    """Write a minimal but authentic container.

    Args:
        tmp_path: Scratch directory.

    Returns:
        The artifact path.

    """
    artifact: Path = tmp_path / "app"
    artifact.write_bytes(data=b"NATIVE")
    pyz: Path = tmp_path / "payload.pyz"
    pyz.write_bytes(data=b"PK\x03\x04payload")
    Format.append(
        path=artifact,
        resources=(
            (
                "application.pyz",
                ResourceKind.PYZ,
                ResourceMode.CACHE,
                pyz,
                False,
            ),
        ),
        metadata={"name": "Demo"},
    )
    return artifact


def test_rejects_unsafe_name(tmp_path: Path) -> None:
    """A traversal resource name is rejected while appending.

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
                    "../evil",
                    ResourceKind.PYZ,
                    ResourceMode.CACHE,
                    payload,
                    False,
                ),
            ),
        )
    except ContainerError:
        raised = True
    check(condition=raised, reason="unsafe resource names must be rejected")


def test_rejects_duplicate_names(tmp_path: Path) -> None:
    """Duplicate resource names are rejected while appending.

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
                ("same", ResourceKind.PYZ, ResourceMode.CACHE, payload, False),
                (
                    "same",
                    ResourceKind.FILE,
                    ResourceMode.CACHE,
                    payload,
                    False,
                ),
            ),
        )
    except ContainerError:
        raised = True
    check(condition=raised, reason="duplicate resource names must be rejected")


def test_rejects_missing_pyz(tmp_path: Path) -> None:
    """A container without a PYZ resource is rejected while appending.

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
                    "file",
                    ResourceKind.FILE,
                    ResourceMode.CACHE,
                    payload,
                    False,
                ),
            ),
        )
    except ContainerError:
        raised = True
    check(condition=raised, reason="containers require exactly one PYZ")


def test_index_tampering_detected(tmp_path: Path) -> None:
    """Editing the index breaks its authenticated digest.

    Args:
        tmp_path: Scratch directory.

    """
    artifact: Path = _artifact(tmp_path=tmp_path)
    data: bytearray = bytearray(artifact.read_bytes())
    data[-Format.footer.size - 1] ^= 1
    artifact.write_bytes(data=data)
    try:
        Container.open(path=artifact)
    except ContainerError as error:
        check(
            condition="index SHA-256" in str(object=error),
            reason="index tampering should report a digest mismatch",
        )
    else:
        check(condition=False, reason="index tampering must be detected")


def test_payload_tampering_detected(tmp_path: Path) -> None:
    """Editing a payload fails verification against its digest.

    Args:
        tmp_path: Scratch directory.

    """
    artifact: Path = _artifact(tmp_path=tmp_path)
    container: Container = Container.open(path=artifact)
    data: bytearray = bytearray(artifact.read_bytes())
    data[container.resources[0].offset] ^= 1
    artifact.write_bytes(data=data)
    try:
        Container.open(path=artifact).verify()
    except ContainerError as error:
        check(
            condition="SHA-256" in str(object=error),
            reason="payload tampering should report a digest mismatch",
        )
    else:
        check(condition=False, reason="payload tampering must be detected")


def test_extract_unknown_resource(tmp_path: Path) -> None:
    """Extracting an absent resource name is rejected.

    Args:
        tmp_path: Scratch directory.

    """
    try:
        Container.open(path=_artifact(tmp_path=tmp_path)).extract(
            destination=tmp_path / "out",
            name="missing",
        )
    except ContainerError as error:
        check(
            condition="Unknown resource" in str(object=error),
            reason="unknown resources should be named in the error",
        )
    else:
        check(condition=False, reason="unknown resources must be rejected")


def test_cache_path_and_clean(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The cache root follows XDG and clean removes it.

    Args:
        tmp_path: Scratch directory.
        monkeypatch: Fixture patching attributes.

    """
    monkeypatch.setattr(
        target="tools.stationer.portable.cache.platform",
        name="linux",
    )
    monkeypatch.setenv(name="XDG_CACHE_HOME", value=str(object=tmp_path))
    path: Path = Cache.root(name="demo")
    path.mkdir()
    (path / "x").write_text(data="x", encoding="utf-8")
    Cache.clean(name="demo")
    check(
        condition=not path.exists(),
        reason="cleaning should remove the cache directory",
    )
