# Copyright (c) 2026 Project contributors.
"""Run every tool test against a throwaway machine."""

from __future__ import annotations

from pathlib import Path
from shutil import rmtree
from tempfile import mkdtemp
from typing import TYPE_CHECKING, cast

import pytest

from tests.tools.hermetic import CommandGuard, Constants, create_sandbox

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping


@pytest.fixture(scope="session")
def command_guard() -> CommandGuard:
    """Install the process-wide guard once.

    Returns:
        The guard, armed.

    """
    guard: CommandGuard = CommandGuard()
    guard.install()
    return guard


@pytest.fixture(autouse=True)
def sandbox_machine(
    request: pytest.FixtureRequest,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
    command_guard: CommandGuard,
) -> Iterator[Path]:
    """Point the home, config and ``PATH`` at a fresh temporary tree.

    Tests marked ``real_machine`` keep the sandboxed home but may start
    real commands, because the guard is disarmed for them.

    Args:
        request: Pytest request for the running test.
        tmp_path_factory: Pytest factory for unique temporary directories.
        monkeypatch: Monkeypatch.
        command_guard: Process-wide command guard.

    Yields:
        Root of the throwaway machine.

    """
    # Unix socket paths are limited to ~100 bytes, and pytest's own temporary
    # tree is deeper than that, so POSIX sandboxes live in a short directory.
    short: bool = Constants.short_base.is_dir()
    root: Path = (
        Path(mkdtemp(prefix="m-", dir=Constants.short_base))
        if short
        else tmp_path_factory.mktemp(basename="machine")
    )
    variables: Mapping[str, str] = create_sandbox(root=root)
    for name, value in variables.items():
        monkeypatch.setenv(name=name, value=value)
    monkeypatch.setattr(target="tempfile.tempdir", name=variables["TMPDIR"])
    node: pytest.Item = cast(typ="pytest.Item", val=request.node)
    if node.get_closest_marker(name=Constants.marker) is not None:
        command_guard.disarm()
    else:
        command_guard.arm()
    yield root
    command_guard.arm()
    if short:
        rmtree(path=root, ignore_errors=True)
