# Copyright (c) 2026 Project contributors.
"""Tests for maire's identity and its stationer manifest."""

from __future__ import annotations

from pathlib import Path
from tomllib import loads
from typing import Final, cast, final

from maire import __version__, product
from maire.product import Product

from tests.tools.stationer.helpers import check, expect
from tools.stationer.builder import ProjectTable
from tools.stationer.versioning import Version, read_version


@final
class Constants:
    """Group module-level constants.

    Attributes:
        project: Grouped module constant.
        manifest: Grouped module constant.

    """

    project: Final[Path] = Path(product.__file__).resolve().parent
    manifest: Final[Path] = project / "templates" / "stationer.toml"


def test_version_is_semantic_and_exported() -> None:
    """The product version parses and is the package version."""
    expect(
        actual=str(object=Version.parse(value=Product.version)),
        expected=Product.version,
    )
    expect(actual=__version__, expected=Product.version)


def test_manifest_version_file_yields_the_product_version() -> None:
    """Stationer reads the version from ``product.py``, its single source."""
    table: dict[str, object] = cast(
        typ="dict[str, dict[str, object]]",
        val=loads(Constants.manifest.read_text(encoding="utf-8")),
    )["project"]
    version_file: Path = Constants.project / str(object=table["version_file"])
    expect(
        actual=read_version(text=version_file.read_text(encoding="utf-8")),
        expected=Product.version,
    )


def test_manifest_uses_only_keys_stationer_accepts() -> None:
    """The manifest declares nothing the builder would reject."""
    table: dict[str, object] = cast(
        typ="dict[str, dict[str, object]]",
        val=loads(Constants.manifest.read_text(encoding="utf-8")),
    )["project"]
    unknown: set[str] = set(table) - set(ProjectTable.__annotations__)
    expect(actual=unknown, expected=set[str]())
    expect(actual=table["name"], expected=Product.name)


def test_manifest_entrypoint_exists_and_imports_the_cli() -> None:
    """The frozen entry script exists and targets the installed package."""
    table: dict[str, object] = cast(
        typ="dict[str, dict[str, object]]",
        val=loads(Constants.manifest.read_text(encoding="utf-8")),
    )["project"]
    entry: Path = Constants.project / str(object=table["entrypoint"])
    check(condition=entry.is_file(), reason=f"missing entry script {entry}")
    check(
        condition="from maire.cli import main"
        in entry.read_text(encoding="utf-8"),
        reason="the entry script must import the installed package",
    )
