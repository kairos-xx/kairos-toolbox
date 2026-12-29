# Copyright (c) 2026 Project contributors.
"""Tests for injected interpreter and editor discovery."""

from __future__ import annotations

from typing import TYPE_CHECKING

from maire.discovery import (
    Editor,
    Environment,
    Interpreter,
    discover_editors,
    discover_interpreters,
)

from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path


def _environment(
    *,
    home: Path,
    path_entries: tuple[Path, ...] = (),
    variables: Mapping[str, str] | None = None,
) -> Environment:
    """Build a Linux discovery environment.

    Args:
        home: Injected user home.
        path_entries: Injected command-search directories.
        variables: Injected environment variables.

    Returns:
        Test environment.

    """
    return Environment(
        home=home,
        path_entries=path_entries,
        system="linux",
        variables={} if variables is None else variables,
    )


def _touch(*, path: Path) -> Path:
    """Create an empty executable candidate.

    Args:
        path: Candidate to create.

    Returns:
        The same path.

    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data=b"")
    return path


def test_discovers_path_uv_pyenv_and_conda_layouts(tmp_path: Path) -> None:
    """All supported interpreter layouts feed one ordered result.

    Args:
        tmp_path: Pytest temporary directory.

    """
    home: Path = tmp_path / "home"
    path_python: Path = _touch(path=tmp_path / "bin" / "python3")
    uv_python: Path = _touch(
        path=(
            home / ".local/share/uv/python/cpython-3.14.1-linux/bin/python3"
        ),
    )
    pyenv_python: Path = _touch(
        path=home / ".pyenv/versions/3.13.8/bin/python",
    )
    conda_prefix: Path = home / "miniconda3/envs/build"
    conda_python: Path = _touch(path=conda_prefix / "bin/python")
    versions: dict[Path, tuple[int, int, int]] = {
        path_python: (3, 13, 7),
        uv_python: (3, 14, 1),
        pyenv_python: (3, 13, 8),
        conda_python: (3, 13, 9),
    }

    def probe(path: Path) -> tuple[int, int, int] | None:
        """Return the fixture version for one candidate.

        Args:
            path: Candidate path.

        Returns:
            Version from the fixture, if any.

        """
        return versions.get(path)

    found: tuple[Interpreter, ...] = discover_interpreters(
        environment=_environment(
            home=home,
            path_entries=(path_python.parent,),
            variables={"CONDA_PREFIX": str(object=conda_prefix)},
        ),
        probe=probe,
    )
    expect(
        actual=tuple(item.version for item in found),
        expected=((3, 14, 1), (3, 13, 9), (3, 13, 8), (3, 13, 7)),
    )
    expect(
        actual={item.source for item in found},
        expected={"path", "uv", "pyenv", "conda"},
    )


def test_rejects_python_312_and_deduplicates_paths(tmp_path: Path) -> None:
    """Only Python 3.13+ appears and first-source ownership is stable.

    Args:
        tmp_path: Pytest temporary directory.

    """
    home: Path = tmp_path / "home"
    conda_prefix: Path = home / "miniconda3"
    shared: Path = _touch(path=conda_prefix / "bin/python")
    old: Path = _touch(path=tmp_path / "bin" / "python3")

    def probe(path: Path) -> tuple[int, int, int] | None:
        """Return a supported or unsupported fixture version.

        Args:
            path: Candidate path.

        Returns:
            Fixture version, if known.

        """
        return {shared: (3, 13, 4), old: (3, 12, 10)}.get(path)

    found: tuple[Interpreter, ...] = discover_interpreters(
        environment=_environment(
            home=home,
            path_entries=(old.parent, shared.parent),
            variables={"CONDA_PREFIX": str(object=conda_prefix)},
        ),
        probe=probe,
    )
    expect(actual=len(found), expected=1)
    expect(actual=found[0].path, expected=shared)
    expect(actual=found[0].source, expected="path")


def test_discovers_editors_by_command_or_extension_directory(
    tmp_path: Path,
) -> None:
    """A known CLI or an existing product directory detects an editor.

    Args:
        tmp_path: Pytest temporary directory.

    """
    home: Path = tmp_path / "home"
    _ = _touch(path=tmp_path / "bin" / "cursor")
    (home / ".vscode").mkdir(parents=True)
    found: tuple[Editor, ...] = discover_editors(
        environment=_environment(home=home, path_entries=(tmp_path / "bin",)),
    )
    expect(
        actual=tuple(editor.identifier for editor in found),
        expected=("code", "cursor"),
    )
    code: Editor = found[0]
    cursor: Editor = found[1]
    expect(actual=code.command, expected=None)
    expect(actual=code.extensions, expected=home / ".vscode/extensions")
    expect(actual=cursor.command, expected=str(object=tmp_path / "bin/cursor"))
    check(
        condition=cursor.extensions is not None,
        reason="known editor must retain its extension destination",
    )


def test_environment_copies_external_mappings(tmp_path: Path) -> None:
    """Later mutation cannot change an injected environment snapshot.

    Args:
        tmp_path: Pytest temporary directory.

    """
    variables: dict[str, str] = {"CONDA_PREFIX": "/one"}
    environment: Environment = _environment(home=tmp_path, variables=variables)
    variables["CONDA_PREFIX"] = "/two"
    expect(actual=environment.variables["CONDA_PREFIX"], expected="/one")
