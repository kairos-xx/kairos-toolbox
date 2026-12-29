# Copyright (c) 2026 Project contributors.
"""The single owner of every path below the build output root.

The output root holds three kinds of folder:

* ``bin/<os>/<arch>/<abi>/<kind>/<name>/`` with ``pyinstaller``,
  ``installer`` and ``pyz`` inside, one cell per platform and project;
* ``bin/pypi/<kind>/<name>/`` with wheels and source distributions;
* ``lib/<kind>/<name>/<version>/``, the frozen snapshot of one release.

``<kind>`` is ``tools`` or ``plugins``. Scratch folders (``.work``,
``.partition``) stay directly under the root and are never part of a
release.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal, final

if TYPE_CHECKING:
    from pathlib import Path
type Kind = Literal["tools", "plugins"]


@final
class Constants:
    """Group the fixed folder names.

    Attributes:
        bin_name: Folder holding installers and distributions.
        lib_name: Folder holding frozen release snapshots.
        pypi_name: Folder under ``bin`` holding Python distributions.
        plugins_directory: Repository directory that marks a plugin.

    """

    bin_name: Final[str] = "bin"
    lib_name: Final[str] = "lib"
    pypi_name: Final[str] = "pypi"
    plugins_directory: Final[str] = "plugins"


@dataclass(frozen=True, slots=True, kw_only=True)
class Cell:
    """Identify one project on one platform.

    Attributes:
        platform_name: ``linux``, ``macos`` or ``windows``.
        architecture: Canonical architecture folder name.
        abi: ``glibc``, ``musl`` or ``native``.
        kind: ``tools`` or ``plugins``.
        name: Project name.

    """

    platform_name: str
    architecture: str
    abi: str
    kind: Kind
    name: str


def bin_root(*, root: Path) -> Path:
    """Return the folder holding every platform cell and ``pypi``.

    Args:
        root: Build output root.

    Returns:
        ``<root>/bin``.

    """
    return root / Constants.bin_name


def pypi_root(*, root: Path) -> Path:
    """Return the folder holding every Python distribution.

    Args:
        root: Build output root.

    Returns:
        ``<root>/bin/pypi``.

    """
    return bin_root(root=root) / Constants.pypi_name


def bin_cell(*, root: Path, cell: Cell) -> Path:
    """Return the folder of one project on one platform.

    Args:
        root: Build output root.
        cell: Platform, architecture, ABI, kind and project.

    Returns:
        ``<root>/bin/<os>/<arch>/<abi>/<kind>/<name>``.

    """
    return (
        bin_root(root=root)
        / cell.platform_name
        / cell.architecture
        / cell.abi
        / cell.kind
        / cell.name
    )


def pypi_cell(*, root: Path, kind: Kind, name: str) -> Path:
    """Return the folder of one project's Python distributions.

    Args:
        root: Build output root.
        kind: ``tools`` or ``plugins``.
        name: Project name.

    Returns:
        ``<root>/bin/pypi/<kind>/<name>``.

    """
    return pypi_root(root=root) / kind / name


def lib_snapshot(*, root: Path, kind: Kind, name: str, version: str) -> Path:
    """Return the folder of one frozen release.

    Args:
        root: Build output root.
        kind: ``tools`` or ``plugins``.
        name: Project name.
        version: Released version.

    Returns:
        ``<root>/lib/<kind>/<name>/<version>``.

    """
    return root / Constants.lib_name / kind / name / version


def kind_of(*, project_path: Path) -> Kind:
    """Tell a plugin from a tool by where the project lives.

    Args:
        project_path: Project directory, absolute or relative to the
            repository root.

    Returns:
        ``plugins`` for projects directly under a ``plugins`` directory,
        otherwise ``tools``.

    """
    return (
        "plugins"
        if project_path.parent.name == Constants.plugins_directory
        else "tools"
    )
