# Copyright (c) 2026 Project contributors.
"""Replace a previous District web server and pick a usable port.

A new ``district --web`` run supersedes the one before it. The previous
server is ended only when its recorded identity (pid and start time) is
still live *and* its command line shows it is District. Shells are not
children of the web server, so ending it leaves them running and the
replacement serves the same sessions from the shared database. A port held
by anything else is never touched: the run moves to a free port instead.
"""

from __future__ import annotations

from dataclasses import dataclass
from os import getpid
from pathlib import Path
from socket import AF_INET, SO_REUSEADDR, SOCK_STREAM, SOL_SOCKET, socket
from typing import TYPE_CHECKING, Final, Protocol, final

from psutil import AccessDenied, NoSuchProcess, Process, TimeoutExpired

if TYPE_CHECKING:
    from collections.abc import Iterable


@final
class TakeoverConstants:
    """Group takeover constants.

    Attributes:
        markers: Command-line names that identify a District process.
        grace_seconds: Time a server gets to stop after ``SIGTERM``.
        kill_seconds: Time to wait after a forced kill.
        port_span: Consecutive ports tried after a busy preferred port.

    """

    markers: Final[tuple[str, ...]] = ("district",)
    grace_seconds: Final[float] = 10.0
    kill_seconds: Final[float] = 3.0
    port_span: Final[int] = 50


class ProcessControl(Protocol):
    """Process operations the takeover needs."""

    def command(self, *, pid: int) -> tuple[str, ...]:
        """Read a process command line.

        Args:
            pid: Process id.

        Returns:
            The arguments, empty when the process is gone or unreadable.

        """
        ...

    def stop(self, *, pid: int, grace: float, kill: float) -> bool:
        """End a process and its direct children, politely first.

        Args:
            pid: Process id.
            grace: Seconds to wait after the polite request.
            kill: Seconds to wait after the forced kill.

        Returns:
            ``True`` when the process no longer exists.

        """
        ...


@final
class SystemProcessControl:
    """Inspect and end real processes through ``psutil``."""

    @staticmethod
    def command(*, pid: int) -> tuple[str, ...]:
        """Read a process command line.

        Args:
            pid: Process id.

        Returns:
            The arguments, empty when the process is gone or unreadable.

        """
        try:
            return tuple(Process(pid=pid).cmdline())
        except (NoSuchProcess, AccessDenied):
            return ()

    @staticmethod
    def stop(*, pid: int, grace: float, kill: float) -> bool:
        """End a process and its direct children, politely first.

        Children are only touched when the polite request is ignored, so a
        clean shutdown can close its own tunnel before anything is forced.

        Args:
            pid: Process id.
            grace: Seconds to wait after the polite request.
            kill: Seconds to wait after the forced kill.

        Returns:
            ``True`` when the process no longer exists.

        """
        try:
            process: Process = Process(pid=pid)
            process.terminate()
            try:
                _ = process.wait(timeout=grace)
            except TimeoutExpired:
                children: list[Process] = process.children()
                process.kill()
                for child in children:
                    child.kill()
                _ = process.wait(timeout=kill)
        except NoSuchProcess:
            return True
        except (AccessDenied, TimeoutExpired):
            return False
        return True


@dataclass(frozen=True, slots=True, kw_only=True)
class Retired:
    """Outcome of replacing a previous server.

    Attributes:
        pid: The server that was ended.

    """

    pid: int


@final
class WebTakeover:
    """Retire a previous District web server and find a free port."""

    def __init__(self, *, control: ProcessControl | None = None) -> None:
        """Choose how processes are inspected and ended.

        Args:
            control: Process operations; the real system when omitted.

        """
        self._control: ProcessControl = control or SystemProcessControl()

    @classmethod
    def free_port(cls, *, hosts: tuple[str, ...], preferred: int) -> int:
        """Pick the preferred port, or the nearest free one above it.

        Args:
            hosts: Addresses the server will listen on.
            preferred: First port to try.

        Returns:
            A port that is free on every address; one chosen by the
            operating system when none in range is.

        """
        for port in range(
            max(preferred, 65536 if preferred <= 0 else 0),
            min(preferred + TakeoverConstants.port_span, 65536),
        ):
            if cls.available(hosts=hosts, port=port):
                return port
        with socket(family=AF_INET, type=SOCK_STREAM) as probe:
            probe.bind((hosts[0], 0))
            chosen: tuple[str, int] = probe.getsockname()
            return chosen[1]

    @staticmethod
    def available(*, hosts: Iterable[str], port: int) -> bool:
        """Tell whether a port can be bound on every given address.

        Args:
            hosts: Addresses the server will listen on.
            port: Port to test.

        Returns:
            ``True`` when none of the addresses has a listener on it.

        """
        for host in hosts:
            with socket(family=AF_INET, type=SOCK_STREAM) as probe:
                probe.setsockopt(SOL_SOCKET, SO_REUSEADDR, 1)
                try:
                    probe.bind((host, port))
                except OSError:
                    return False
        return True

    def is_district(self, *, pid: int) -> bool:
        """Tell whether a process is a District program.

        Args:
            pid: Process id.

        Returns:
            ``True`` when a command-line argument names District, such as
            the ``district`` launcher, ``district.pyz`` or ``-m district``.

        """
        return any(
            marker in Path(argument).name.lower() or argument.lower() == marker
            for argument in self._control.command(pid=pid)
            for marker in TakeoverConstants.markers
        )

    def retire(self, *, pid: int) -> Retired | None:
        """End a previous server if, and only if, it really is District.

        Args:
            pid: Process id recorded by the previous server.

        Returns:
            The retirement, or ``None`` when the process is this one, is not
            District, or could not be ended.

        """
        if pid == getpid() or not self.is_district(pid=pid):
            return None
        if not self._control.stop(
            pid=pid,
            grace=TakeoverConstants.grace_seconds,
            kill=TakeoverConstants.kill_seconds,
        ):
            return None
        return Retired(pid=pid)
