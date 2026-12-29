# Copyright (c) 2026 Project contributors.
"""Test Stationer portable backend container format."""

from __future__ import annotations

from typing import TYPE_CHECKING

from tools.stationer.portable.container import Container
from tools.stationer.portable.format import Format
from tools.stationer.portable.models import ResourceKind, ResourceMode

from .helpers import expect

if TYPE_CHECKING:
    from pathlib import Path


def test_container_roundtrip(tmp_path: Path) -> None:
    """Resources can be appended, verified, and extracted.

    Args:
        tmp_path: Scratch directory.

    """
    artifact: Path = tmp_path / "app"
    artifact.write_bytes(data=b"NATIVE")
    resource: Path = tmp_path / "app.pyz"
    resource.write_bytes(data=b"PK\x03\x04payload")
    Format.append(
        path=artifact,
        resources=(
            (
                "application.pyz",
                ResourceKind.PYZ,
                ResourceMode.CACHE,
                resource,
                False,
            ),
        ),
    )
    container: Container = Container.open(path=artifact)
    container.verify()
    generated: tuple[Path, ...] = container.extract(
        destination=tmp_path / "out",
    )
    expect(actual=generated[0].read_bytes(), expected=resource.read_bytes())
