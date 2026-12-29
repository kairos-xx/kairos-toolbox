# Copyright (c) 2026 Project contributors.
"""Dependency-free terminal dashboard for live agent activity."""

from __future__ import annotations

from dataclasses import dataclass
from importlib import import_module
from os import name as os_name
from re import Pattern
from re import compile as compile_pattern
from select import select
from shutil import get_terminal_size
from sys import stdin, stdout
from time import sleep
from typing import TYPE_CHECKING, Final, final

from .identity import IdentityStore
from .monitoring import Monitor, SessionSnapshot
from .resources import ResourceCollector, ResourceSnapshot

if TYPE_CHECKING:
    from collections.abc import Callable
    from os import terminal_size
    from types import ModuleType

    from .models import SessionEntry
    from .storage import DistrictDatabase


@final
class Constants:
    """Group module-level constants.

    Attributes:
        default_columns: Grouped module constant.
        default_lines: Grouped module constant.
        minimum_lines: Grouped module constant.
        ansi_escape: Grouped module constant.

    """

    default_columns: Final[int] = 88
    default_lines: Final[int] = 24
    minimum_lines: Final[int] = 6
    ansi_escape: Final[Pattern[str]] = compile_pattern(
        pattern="\\x1b\\[[0-9;]*m",
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class DashboardRow:
    """Rendered state for one observable session.

    Attributes:
        entry: Entry.
        snapshot: Snapshot.
        resources: Resources.

    """

    entry: SessionEntry
    snapshot: SessionSnapshot
    resources: ResourceSnapshot | None = None


type RowSignature = tuple[
    str,
    str,
    str,
    str,
    str,
    str,
    str,
    str,
    int,
    tuple[int, ...],
]
type FrameSignature = tuple[
    int,
    int,
    int,
    bool,
    int,
    tuple[str, ...],
    tuple[RowSignature, ...],
]


class WatchTui:
    """Render and navigate a read-only multi-agent dashboard.

    Attributes:
        refresh_seconds: Refresh seconds.
        alternate_screen_enter: ANSI sequence entering the alternate screen.
        alternate_screen_exit: ANSI sequence leaving the alternate screen.
        frame_reset: ANSI sequence clearing the frame before redrawing.

    """

    refresh_seconds: Final[float] = 0.5
    alternate_screen_enter: Final[str] = "\x1b[?1049h\x1b[?25l"
    alternate_screen_exit: Final[str] = "\x1b[?25h\x1b[?1049l"
    frame_reset: Final[str] = "\x1b[H\x1b[J"

    def __init__(
        self,
        *,
        fetch: Callable[[], tuple[SessionEntry, ...]],
        history: tuple[str, ...] = (),
        observer_database: DistrictDatabase | None = None,
        kill: Callable[[str], None] | None = None,
        observer_lease_seconds: float = 15.0,
    ) -> None:
        """Initialize with a session provider.

        Args:
            fetch: Fetch.
            history: Durable command lines to preload.
            observer_database: Presence-lease store.
            kill: District lifecycle kill callback.
            observer_lease_seconds: Presence heartbeat lifetime.

        """
        self._fetch: Callable[[], tuple[SessionEntry, ...]] = fetch
        self._selected: int = 0
        self._history: tuple[str, ...] = history
        self._observer_database: DistrictDatabase | None = observer_database
        self._kill: Callable[[str], None] | None = kill
        self._observer: str = IdentityStore.new_id()
        self._entries: tuple[SessionEntry, ...] = ()
        self._confirming: bool = False
        self._other_observers: int = 0
        self._observer_lease_seconds: float = observer_lease_seconds
        self._signature: FrameSignature | None = None

    @classmethod
    def render(
        cls,
        *,
        rows: tuple[DashboardRow, ...],
        selected: int = 0,
        history: tuple[str, ...] = (),
        confirmation: str = "",
        viewport: tuple[int, int] | None = None,
    ) -> str:
        """Return one complete dashboard frame.

        Args:
            rows: Rows.
            selected: Selected.
            history: Durable command lines to preload.
            confirmation: Optional destructive action bar.
            viewport: Optional ``(columns, lines)`` terminal size.

        Returns:
            The resulting value.

        """
        terminal_columns: int | None = (
            viewport[0] if viewport is not None else None
        )
        terminal_lines: int | None = (
            viewport[1] if viewport is not None else None
        )
        width: int = (
            max(40, terminal_columns)
            if terminal_columns is not None
            else Constants.default_columns
        )
        top_lines: list[str] = [
            (
                "AGENT         STATE        TIME    SURFACE      PROJECT      "
                "COMMAND"
            ),
            "─" * min(Constants.default_columns, width),
        ]
        len_project: int = 20
        len_command: int = 24
        for index, row in enumerate(iterable=rows):
            entry: SessionEntry = row.entry
            snapshot: SessionSnapshot = row.snapshot
            marker: str = ">" if index == selected else " "
            agent: str = entry.agent or entry.initiator or "unknown"
            project: str = entry.workspace or entry.cwd
            if len(project) > len_project:
                project = "…" + project[-(len_project - 1) :]
            command: str = snapshot.current_command or "—"
            if len(command) > len_command:
                command = command[: len_command - 1] + "…"
            top_lines.append(
                f"{marker}{agent:<13} {snapshot.state:<12} {
                    snapshot.age_seconds:>5}s  {entry.surface:<12} {
                    project:<20} {command}",
            )
            row_resources: ResourceSnapshot = (
                row.resources or ResourceCollector.empty()
            )
            ports: str = ",".join(
                str(object=value) for value in row_resources.listening_ports
            )
            top_lines.append(
                f"  CPU {row_resources.cpu_percent:.1f}% · RSS {
                    row_resources.rss_bytes / 1048576:.1f} MiB · IO ↓{
                    row_resources.read_bytes / 1048576:.1f}/↑{
                    row_resources.write_bytes / 1048576:.1f} MiB · PROC "
                f"{row_resources.process_count} · PORTS {ports or '—'}",
            )
        body_lines: list[str] = []
        selected_row: DashboardRow | None = (
            rows[min(selected, len(rows) - 1)] if rows else None
        )
        if selected_row is not None:
            top_lines.extend(
                (
                    "",
                    "─" * min(Constants.default_columns, width),
                    f"{
                        selected_row.entry.agent
                        or selected_row.entry.initiator
                    } · {selected_row.entry.id} · {
                        selected_row.snapshot.state
                    }",
                ),
            )
            resources: ResourceSnapshot = (
                selected_row.resources or ResourceCollector.empty()
            )
            if resources.processes:
                body_lines.append("Processes:")
                body_lines.extend(
                    f"  {process.pid:>7} ← {process.parent_pid:<7} {
                        process.cpu_percent:>5.1f}% {
                        process.rss_bytes / 1048576:>7.1f} MiB {process.name}"
                    for process in resources.processes[:12]
                )
            if selected_row.snapshot.output:
                body_lines.extend(
                    selected_row.snapshot.output.splitlines()[-20:],
                )
            if history:
                flattened_history: list[str] = [
                    single_line
                    for block in history[-20:]
                    for single_line in block.splitlines()
                ]
                body_lines.extend(("", "Recent command history:"))
                body_lines.extend(flattened_history)
        else:
            top_lines.append("No observable sessions.")
        footer: str = cls._status_bar(
            selected_row=selected_row,
            confirmation=confirmation,
            width=width,
        )
        if terminal_lines is None:
            return "\n".join((*top_lines, *body_lines, "", footer))
        height: int = max(Constants.minimum_lines, terminal_lines)
        clipped_top: list[str] = [
            cls._clip_line(line=line, width=width)
            for line in top_lines[: max(1, height - 1)]
        ]
        available_body: int = max(0, height - len(clipped_top) - 1)
        clipped_body: list[str] = []
        if available_body > 0 and body_lines:
            clipped_body = [
                cls._clip_line(line=line, width=width)
                for line in body_lines[-available_body:]
            ]
        padding: tuple[str, ...] = ("",) * max(
            0,
            height - len(clipped_top) - len(clipped_body) - 1,
        )
        return "\n".join((*clipped_top, *clipped_body, *padding, footer))

    @staticmethod
    def key(*, timeout: float) -> str:
        """Read one navigation key without blocking dashboard refresh.

        Args:
            timeout: Timeout.

        Returns:
            The resulting value.

        """
        if os_name == "nt":
            try:
                msvcrt: ModuleType = import_module(name="msvcrt")
            except ImportError:
                sleep(timeout)
                return ""
            deadline: float = timeout
            while deadline > 0:
                if msvcrt.kbhit():
                    first: str = msvcrt.getwch()
                    if first in {"\x00", "à"} and msvcrt.kbhit():
                        second: str = msvcrt.getwch()
                        return {"P": "\x1b[B", "H": "\x1b[A"}.get(
                            second,
                            second,
                        )
                    return first
                sleep(min(0.05, deadline))
                deadline -= 0.05
            return ""
        ready, _, _ = select([stdin], [], [], timeout)
        return stdin.read(1) if ready else ""

    def once(self, *, viewport: tuple[int, int] | None = None) -> str:
        """Capture and render one frame.

        Args:
            viewport: Optional ``(columns, lines)`` terminal size.

        Returns:
            The resulting value.

        """
        rows: tuple[DashboardRow, ...] = self._rows()
        return self.render(
            rows=rows,
            selected=self._selected,
            history=self._history,
            confirmation=self._confirmation(),
            viewport=viewport,
        )

    def run(self) -> int:
        """Run the interactive dashboard until ``q`` is pressed.

        Returns:
            The resulting value.

        """
        if not stdin.isatty() or not stdout.isatty():
            _ = stdout.write(self.once() + "\n")
            return 0
        try:
            _ = stdout.write(self.alternate_screen_enter)
            stdout.flush()
            force: bool = True
            while True:
                rows: tuple[DashboardRow, ...] = self._rows()
                self._renew_observer()
                size: terminal_size = get_terminal_size(
                    fallback=(
                        Constants.default_columns,
                        Constants.default_lines,
                    ),
                )
                signature: FrameSignature = self._frame_signature(
                    rows=rows,
                    lines=size.lines,
                    columns=size.columns,
                )
                if force or signature != self._signature:
                    self._signature = signature
                    frame: str = self.render(
                        rows=rows,
                        selected=self._selected,
                        history=self._history,
                        confirmation=self._confirmation(),
                        viewport=(size.columns, size.lines),
                    )
                    _ = stdout.write(self.frame_reset + frame)
                    stdout.flush()
                key: str = self.key(timeout=self.refresh_seconds)
                force = bool(key)
                if self._handle_key(key=key):
                    return 0
        except KeyboardInterrupt:
            return 0
        finally:
            if self._observer_database is not None:
                self._observer_database.observer_left(token=self._observer)
            _ = stdout.write(self.alternate_screen_exit)
            stdout.flush()

    @staticmethod
    def _status_bar(
        *,
        selected_row: DashboardRow | None,
        confirmation: str,
        width: int,
    ) -> str:
        """Render the bottom tmux-style status bar.

        Args:
            selected_row: Currently selected session row, when present.
            confirmation: Active confirmation message, when confirming.
            width: Target bar width in columns.

        Returns:
            Single-line status bar string.

        """
        controls: str = (
            confirmation
            or "j/k or ↑/↓ select · Ctrl+K stop · r refresh · q quit"
        )
        if selected_row is None:
            left: str = " DISTRICT "
        else:
            agent: str = (
                selected_row.entry.agent
                or selected_row.entry.initiator
                or "user"
            )
            left = (
                f" DISTRICT │ "
                f"{selected_row.entry.id} │ {agent} │ {
                    selected_row.snapshot.state
                } "
            )
        right: str = f" {controls} "
        combined: str = (
            f"{left}{' ' * max(1, width - len(left) - len(right))}{right}"
            if len(left) + len(right) < width
            else f"{left}│{right}"
        )
        return f"\x1b[7m{combined[:width]:<{width}}\x1b[0m"

    @staticmethod
    def _clip_line(*, line: str, width: int) -> str:
        """Bound one line's visible column width without wrapping.

        Args:
            line: Line that may contain ANSI SGR sequences.
            width: Maximum visible characters.

        Returns:
            Single physical line bounded to ``width``.

        """
        plain: str = Constants.ansi_escape.sub(repl="", string=line)
        if len(plain) <= width:
            return line
        return plain[: max(1, width - 1)] + "…"

    def _rows(self) -> tuple[DashboardRow, ...]:
        """Collect current dashboard rows and clamp selection.

        Returns:
            Collected dashboard rows.

        """
        entries: tuple[SessionEntry, ...] = self._fetch()
        self._entries = entries
        rows: tuple[DashboardRow, ...] = tuple(
            DashboardRow(
                entry=entry,
                snapshot=Monitor.snapshot(entry=entry),
                resources=ResourceCollector.collect(entry=entry),
            )
            for entry in entries
        )
        if rows:
            self._selected = min(self._selected, len(rows) - 1)
        else:
            self._selected = 0
        return rows

    def _frame_signature(
        self,
        *,
        rows: tuple[DashboardRow, ...],
        lines: int,
        columns: int,
    ) -> FrameSignature:
        """Build a state signature that ignores 1-second age counter ticks.

        Args:
            rows: Current dashboard rows.
            lines: Terminal height in rows.
            columns: Terminal width in columns.

        Returns:
            Comparable signature tuple.

        """
        return (
            lines,
            columns,
            self._selected,
            self._confirming,
            self._other_observers,
            self._history,
            tuple(
                (
                    row.entry.id,
                    row.entry.agent,
                    row.entry.surface,
                    row.entry.workspace,
                    row.entry.cwd,
                    row.snapshot.state,
                    row.snapshot.current_command,
                    row.snapshot.output,
                    row.resources.process_count
                    if row.resources is not None
                    else 0,
                    row.resources.listening_ports
                    if row.resources is not None
                    else (),
                )
                for row in rows
            ),
        )

    def _confirmation(self) -> str:
        """Return the destructive confirmation bar when active.

        Returns:
            Confirmation text, or empty when not confirming.

        """
        if not self._confirming or not self._entries:
            return ""
        entry: SessionEntry = self._entries[
            min(self._selected, len(self._entries) - 1)
        ]
        count: int = self._other_observers
        observers: str = (
            "No other observers are connected."
            if count == 0
            else (
                f"{count} other "
                f"observer{('s are' if count != 1 else ' is')} connected."
            )
        )
        return (
            f"You are about to kill district "
            f"{entry.id}. {observers} Are you sure? [Y] [N]"
        )

    def _renew_observer(self) -> None:
        """Renew this TUI's lease on the selected session."""
        database: DistrictDatabase | None = self._observer_database
        if database is None or not self._entries:
            return
        entry: SessionEntry = self._entries[
            min(self._selected, len(self._entries) - 1)
        ]
        database.observer_seen(
            token=self._observer,
            session_id=entry.id,
            kind="tui",
        )

    def _begin_kill(self) -> None:
        """Enter confirmation and count every observer except this TUI."""
        if self._kill is None or not self._entries:
            return
        self._renew_observer()
        database: DistrictDatabase | None = self._observer_database
        entry: SessionEntry = self._entries[
            min(self._selected, len(self._entries) - 1)
        ]
        self._other_observers = (
            0
            if database is None
            else database.observer_count(
                session_id=entry.id,
                lease_seconds=self._observer_lease_seconds,
                excluding=self._observer,
            )
        )
        self._confirming = True

    def _confirm_kill(self) -> None:
        """Kill the selected session through District's lifecycle service."""
        if self._kill is None or not self._entries:
            return
        entry: SessionEntry = self._entries[
            min(self._selected, len(self._entries) - 1)
        ]
        self._kill(entry.id)
        self._confirming = False

    def _handle_key(self, *, key: str) -> bool:
        """Apply one dashboard key and return whether to quit.

        Args:
            key: Key input to apply.

        Returns:
            Whether the dashboard should quit.

        """
        if key in {"q", "Q"}:
            return True
        if self._confirming and key in {"y", "Y"}:
            self._confirm_kill()
        elif self._confirming and key in {"n", "N", "\x1b"}:
            self._confirming = False
        elif key == "\x0b":
            self._begin_kill()
        elif key in {"j", "\x1b[B"}:
            self._selected += 1
        elif key in {"k", "\x1b[A"}:
            self._selected = max(0, self._selected - 1)
        return False
