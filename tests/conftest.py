# Copyright (c) 2026 Project contributors.
"""Point pytest at the workspace root and share path helpers."""

from __future__ import annotations

from dataclasses import dataclass
from importlib import import_module
from importlib.util import find_spec
from inspect import stack
from os import chdir, environ
from pathlib import Path
from sys import path
from typing import TYPE_CHECKING, Final, final

import pytest

if TYPE_CHECKING:
    from importlib.machinery import ModuleSpec
from tests.tools.hermetic import (
    add_real_machine_option,
    register_real_machine_marker,
    skip_real_machine_tests,
)

pytest_plugins: Final[tuple[str, ...]] = ("pytester",)


@final
class Constants:
    """Group module-level constants.

    Attributes:
        ambient_prefixes: Grouped module constant.

    """

    ambient_prefixes: Final[tuple[str, ...]] = (
        "AI_AGENT",
        "CLAUDE",
        "CODEX_",
        "CURSOR_",
        "DEVIN_",
        "DISTRICT_",
        "TERM_PROGRAM",
        "VSCODE_",
        "__CFBundleIdentifier",
    )


@dataclass(frozen=True)
class SiblingTree:
    """Group the mirrored workspace paths for one test file.

    Attributes:
        project: Project directory mirrored at the workspace root.
        installer: Project ``install.py`` mirrored at the workspace root.

    """

    project: Path
    installer: Path


def sibling_tree() -> SiblingTree:
    """Return the caller's project paths mirrored at the workspace root.

    Returns:
        Mirrored project and installer paths.

    Raises:
        ValueError: When no ancestor named ``tests`` exists.

    """
    current: Path = Path(stack()[1].filename).resolve().parent
    try:
        tests: Path = next(
            parent
            for parent in (current, *current.parents)
            if parent.name == "tests"
        )
    except StopIteration as error:
        msg: str = f"No ancestor named 'tests' found for {current}."
        raise ValueError(msg) from error
    project: Path = tests.parent / current.relative_to(tests)
    return SiblingTree(project=project, installer=project / "install.py")


if str(object=(root := Path(__file__).resolve().parent.parent)) not in path:
    path.insert(0, str(object=root))
tools_root: Path = root / "tools"
if str(object=tools_root) not in path:
    path.insert(0, str(object=tools_root))


def _prewarm_pyside_signatures() -> None:
    """Run shiboken's embedded signature modules inside site-packages.

    ``import shiboken6`` executes embedded ``shibokensupport`` code objects
    whose ``co_filename`` values are bare relative names (``pyscript``,
    ``signature_bootstrap.py``, ``shibokensupport/...``). Coverage
    absolutizes them against the working directory; recorded at the
    repository root they become ``<root>/pyscript`` — files that do not
    exist and that the coverage report cannot read. Importing once from
    inside ``site-packages`` makes the phantom paths resolve below a
    directory the coverage configuration already omits.
    """
    spec: ModuleSpec | None = find_spec(name="shiboken6")
    if spec is None or not spec.submodule_search_locations:
        return
    site_packages: Path = Path(
        next(iter(spec.submodule_search_locations)),
    ).parent
    previous: Path = Path.cwd()
    try:
        chdir(path=site_packages)
        _ = import_module(name="shiboken6")
    finally:
        chdir(path=previous)


_prewarm_pyside_signatures()


@pytest.fixture(autouse=True)
def hermetic_agent_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hide the host agent, editor and District identity from every test.

    Tests are routinely run from inside Claude Code, Devin or Cursor, whose
    exported markers would otherwise change detection results.

    Args:
        monkeypatch: Monkeypatch.

    """
    for name in tuple(environ):
        if name.startswith(Constants.ambient_prefixes):
            monkeypatch.delenv(name=name, raising=False)


@pytest.fixture(autouse=True)
def hermetic_conjure_user_settings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep every test away from the real ``~/.conjure/settings.toml``.

    Args:
        tmp_path: Pytest temporary directory.
        monkeypatch: Monkeypatch.

    """
    monkeypatch.setattr(
        target="tools.conjure.settings.Constants.default_user_settings",
        name=tmp_path / "no-user-settings.toml",
    )


def pytest_addoption(parser: pytest.Parser) -> None:
    """Add the opt-in flag for tests that touch the real machine.

    Args:
        parser: Pytest argument parser.

    """
    add_real_machine_option(parser=parser)


def pytest_configure(config: pytest.Config) -> None:
    """Declare the ``real_machine`` marker.

    Args:
        config: Pytest configuration.

    """
    register_real_machine_marker(config=config)


def pytest_collection_modifyitems(
    config: pytest.Config,
    items: list[pytest.Item],
) -> None:
    """Skip ``real_machine`` tests unless ``--real-machine`` was given.

    Args:
        config: Pytest configuration.
        items: Collected tests.

    """
    skip_real_machine_tests(config=config, items=items)
