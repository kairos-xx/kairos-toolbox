# Copyright (c) 2026 Project contributors.
"""Tests for the dependency-free terminal dashboard."""

from __future__ import annotations

from district.models import SessionEntry
from district.monitoring import SessionSnapshot
from district.resources import ResourceSnapshot
from district.tui import DashboardRow, WatchTui

from .helpers import check, expect


def _entry() -> SessionEntry:
    """Build a dashboard session.

    Returns:
        Dashboard session.

    """
    return SessionEntry(
        id="abc123",
        command="district abc123",
        session="shared-abc123",
        agent="claude",
        cwd="/workspace/project",
        workspace="/workspace/project",
        surface="terminal",
    )


def test_render_rows_and_empty() -> None:
    """Render populated and empty dashboard frames."""
    snapshot: SessionSnapshot = SessionSnapshot(
        id="abc123",
        state="RUNNING",
        clients=1,
        current_command="python -m pytest",
        output="one\ntwo",
        age_seconds=7,
        reconnectable=True,
    )
    resources: ResourceSnapshot = ResourceSnapshot(
        processes=(),
        cpu_percent=12.5,
        rss_bytes=1048576,
        vms_bytes=2097152,
        read_bytes=1048576,
        write_bytes=2097152,
        connections=(),
        listening_ports=(8765,),
        partial=False,
    )
    frame: str = WatchTui.render(
        rows=(
            DashboardRow(
                entry=_entry(),
                snapshot=snapshot,
                resources=resources,
            ),
        ),
    )
    check(condition="claude" in frame, reason="agent rendered")
    check(condition="8765" in frame, reason="port rendered")
    check(condition="two" in frame, reason="output rendered")
    check(
        condition="No observable sessions." in WatchTui.render(rows=()),
        reason="empty state rendered",
    )


def test_once_and_noninteractive_run() -> None:
    """Capture an empty frame and use the non-interactive run path."""
    dashboard: WatchTui = WatchTui(fetch=lambda: ())
    check(
        condition="No observable sessions." in dashboard.once(),
        reason="once renders empty state",
    )
    expect(actual=dashboard.run(), expected=0)


def test_render_pins_bottom_bar_and_bounds_height() -> None:
    """Pin the tmux-style bar on the bottom row without overflowing height."""
    snapshot: SessionSnapshot = SessionSnapshot(
        id="abc123",
        state="THINKING",
        clients=1,
        current_command="python -m pytest",
        output="",
        age_seconds=42,
        reconnectable=False,
    )
    history: tuple[str, ...] = tuple(
        f"10:00:{index:02d}  $ echo {index}" for index in range(30)
    )
    frame: str = WatchTui.render(
        rows=(
            DashboardRow(
                entry=_entry(),
                snapshot=snapshot,
                resources=ResourceSnapshot(
                    processes=(),
                    cpu_percent=0.0,
                    rss_bytes=0,
                    vms_bytes=0,
                    read_bytes=0,
                    write_bytes=0,
                    connections=(),
                    listening_ports=(),
                    partial=False,
                ),
            ),
        ),
        history=history,
        viewport=(96, 14),
    )
    lines: list[str] = frame.splitlines()
    expect(actual=len(lines), expected=14)
    check(
        condition=lines[0].startswith("AGENT"),
        reason="header stays visible at top row",
    )
    check(
        condition="j/k or ↑/↓ select · Ctrl+K stop · r refresh · q quit"
        in lines[-1],
        reason="control bar is pinned to bottom row",
    )
    check(
        condition="DISTRICT" in lines[-1] and "abc123" in lines[-1],
        reason="bottom bar carries the district status frame",
    )
