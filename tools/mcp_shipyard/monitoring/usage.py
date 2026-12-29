# Copyright (c) 2026 Project contributors.
"""Measure the resources one MCP call uses.

CPU time is taken from the serving thread, so concurrent calls on other
threads do not inflate it. Child-process CPU and resident memory are
process-wide: they show what the call's subprocesses and the server cost
while it ran, which is approximate when several calls overlap. Child CPU is
reported by the OS on Linux only and is zero elsewhere.
"""

from __future__ import annotations

from dataclasses import dataclass
from time import thread_time
from typing import final

from psutil import AccessDenied, NoSuchProcess, Process, ZombieProcess


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class UsageMark:
    """Counters read when a call started.

    Attributes:
        thread_cpu: CPU seconds the serving thread had used.
        children_cpu: CPU seconds finished child processes had used.

    """

    thread_cpu: float
    children_cpu: float


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Usage:
    """What one call used.

    Attributes:
        cpu_seconds: CPU time of the serving thread.
        children_cpu_seconds: CPU time of children that finished meanwhile.
        rss_bytes: Resident memory of the process after the call.

    """

    cpu_seconds: float = 0.0
    children_cpu_seconds: float = 0.0
    rss_bytes: int = 0


@final
class UsageMeter:
    """Read process counters around a call."""

    def __init__(self) -> None:
        """Attach the meter to the current process."""
        self._process: Process = Process()

    def begin(self) -> UsageMark:
        """Read the counters before a call.

        Returns:
            The starting marks.

        """
        return UsageMark(
            thread_cpu=thread_time(),
            children_cpu=self._children(),
        )

    def finish(self, *, mark: UsageMark) -> Usage:
        """Read the counters after a call.

        Args:
            mark: Marks taken by :meth:`begin`.

        Returns:
            The call's usage; zeros for anything the OS would not report.

        """
        try:
            rss: int = self._process.memory_info().rss
        except (AccessDenied, NoSuchProcess, ZombieProcess):
            rss = 0
        return Usage(
            cpu_seconds=max(thread_time() - mark.thread_cpu, 0.0),
            children_cpu_seconds=max(
                self._children() - mark.children_cpu,
                0.0,
            ),
            rss_bytes=rss,
        )

    def _children(self) -> float:
        """Read the CPU seconds finished children have used.

        Returns:
            User plus system seconds, or zero when unavailable.

        """
        try:
            children: float = (
                self._process.cpu_times().children_user
                + self._process.cpu_times().children_system
            )
        except (AccessDenied, NoSuchProcess, ZombieProcess):
            return 0.0
        return children
