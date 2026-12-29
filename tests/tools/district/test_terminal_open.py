# Copyright (c) 2026 Project contributors.
"""System-terminal launch selection tests."""

from __future__ import annotations

from typing import TYPE_CHECKING

from district.terminal_open import SystemTerminal

from .helpers import check, expect

if TYPE_CHECKING:
    from collections.abc import Callable

    import pytest


def _platform(*, name: str) -> Callable[[], str]:
    """Return a ``platform.system`` stub for one OS.

    Args:
        name: Operating system name to report.

    Returns:
        Callable returning the name.

    """

    def system() -> str:
        """Return the configured OS name.

        Returns:
            The configured name.

        """
        return name

    return system


def _spawned() -> tuple[list[tuple[str, ...]], object]:
    """Return a ``Popen`` stub recording its argv.

    Returns:
        The argv log and the stub.

    """
    log: list[tuple[str, ...]] = []

    def popen(*, args: tuple[str, ...]) -> object:
        """Record the spawned argv.

        Args:
            args: Command arguments.

        Returns:
            A dummy process handle.

        """
        log.append(args)
        return object()

    return log, popen


def _no_terminal(**_kwargs: object) -> None:
    """Report that no terminal executable exists.

    Args:
        _kwargs: Lookup keyword arguments (ignored).

    """


def _named_terminal(*, path: str) -> object:
    """Return a ``which`` stub resolving only the configured path name.

    Args:
        path: Executable name that resolves.

    Returns:
        A lookup returning the path for that name.

    """

    def which(*, cmd: str) -> str | None:
        """Resolve one executable name.

        Args:
            cmd: Executable name.

        Returns:
            The configured path, or ``None``.

        """
        return path if cmd == path else None

    return which


def test_terminal_opens_on_macos_and_windows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both desktop launchers receive the fixed district command.

    Args:
        monkeypatch: Fixture patching attributes.

    """
    log, popen = _spawned()
    monkeypatch.setattr(
        target="district.terminal_open.system",
        name=_platform(name="Darwin"),
    )
    monkeypatch.setattr(target="district.terminal_open.Popen", name=popen)
    expect(
        actual=SystemTerminal.open(session_id="abc123", arguments=("--qr",)),
        expected=True,
    )
    check(
        condition=(
            log[0][0] == "osascript" and "district abc123 --qr" in log[0][2]
        ),
        reason="Terminal.app runs the fixed command",
    )
    log.clear()
    monkeypatch.setattr(
        target="district.terminal_open.system",
        name=_platform(name="Windows"),
    )
    expect(actual=SystemTerminal.open(session_id="abc123"), expected=True)
    expect(actual=log[0][0], expected="cmd.exe")
    check(
        condition="district abc123" in log[0][-1],
        reason="cmd start runs the fixed command",
    )


def test_terminal_uses_linux_emulator_or_gives_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Linux picks an emulator with the right separator or reports none.

    Args:
        monkeypatch: Fixture patching attributes.

    """
    log, popen = _spawned()
    monkeypatch.setattr(
        target="district.terminal_open.system",
        name=_platform(name="Linux"),
    )
    monkeypatch.setattr(target="district.terminal_open.Popen", name=popen)
    monkeypatch.setattr(
        target="district.terminal_open.which",
        name=_no_terminal,
    )
    expect(actual=SystemTerminal.open(session_id="abc123"), expected=False)
    monkeypatch.setattr(
        target="district.terminal_open.which",
        name=_named_terminal(path="x-terminal-emulator"),
    )
    expect(actual=SystemTerminal.open(session_id="abc123"), expected=True)
    expect(
        actual=log[-1],
        expected=("x-terminal-emulator", "-e", "district", "abc123"),
    )
    monkeypatch.setattr(
        target="district.terminal_open.which",
        name=_named_terminal(path="gnome-terminal"),
    )
    expect(actual=SystemTerminal.open(session_id="abc123"), expected=True)
    expect(
        actual=log[-1],
        expected=("gnome-terminal", "--", "district", "abc123"),
    )
