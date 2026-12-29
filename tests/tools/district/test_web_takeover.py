# Copyright (c) 2026 Project contributors.
"""Tests for replacing a previous District web server."""

from __future__ import annotations

from os import getpid
from socket import AF_INET, SOCK_STREAM, socket
from subprocess import PIPE, Popen
from sys import executable
from textwrap import dedent
from typing import final

from tools.district.web_takeover import SystemProcessControl, WebTakeover

from .helpers import check, expect, present


@final
class FakeControl:
    """Process control with scripted command lines."""

    def __init__(self, *, commands: dict[int, tuple[str, ...]]) -> None:
        """Record the scripted processes.

        Args:
            commands: Command line by pid.

        """
        self.commands: dict[int, tuple[str, ...]] = commands
        self.stopped: list[int] = []
        self.succeeds: bool = True

    def command(self, *, pid: int) -> tuple[str, ...]:
        """Return the scripted command line.

        Args:
            pid: Process id.

        Returns:
            The arguments, empty for unknown pids.

        """
        return self.commands.get(pid, ())

    def stop(self, *, pid: int, grace: float, kill: float) -> bool:
        """Record a stop request.

        Args:
            pid: Process id.
            grace: Ignored.
            kill: Ignored.

        Returns:
            The scripted outcome.

        """
        del grace, kill
        self.stopped.append(pid)
        return self.succeeds


def test_only_a_district_process_is_ended() -> None:
    """A foreign process holding the port is never touched."""
    control: FakeControl = FakeControl(
        commands={
            10: ("python", "/opt/district.pyz", "--web"),
            11: ("python", "-m", "http.server"),
        },
    )
    takeover: WebTakeover = WebTakeover(control=control)
    expect(actual=takeover.retire(pid=11), expected=None)
    check(
        condition=takeover.retire(pid=10) is not None,
        reason="a district server must be retired",
    )
    expect(actual=control.stopped, expected=[10])


def test_this_process_and_unreadable_ones_are_left_alone() -> None:
    """The caller itself and processes without a command line survive."""
    control: FakeControl = FakeControl(commands={getpid(): ("district",)})
    takeover: WebTakeover = WebTakeover(control=control)
    expect(actual=takeover.retire(pid=getpid()), expected=None)
    expect(actual=takeover.retire(pid=999_999), expected=None)
    expect(actual=control.stopped, expected=[])


def test_a_server_that_refuses_to_stop_is_not_reported_retired() -> None:
    """A failed stop leaves the caller to reuse the old server."""
    control: FakeControl = FakeControl(commands={10: ("district",)})
    control.succeeds = False
    expect(actual=WebTakeover(control=control).retire(pid=10), expected=None)


def test_a_busy_port_moves_to_the_next_free_one() -> None:
    """The preferred port is skipped when something else listens on it."""
    with socket(family=AF_INET, type=SOCK_STREAM) as holder:
        holder.bind(("127.0.0.1", 0))
        holder.listen()
        busy: int = holder.getsockname()[1]
        chosen: int = WebTakeover.free_port(
            hosts=("127.0.0.1",),
            preferred=busy,
        )
    check(condition=chosen != busy, reason="a busy port must be skipped")
    check(condition=chosen > 0, reason="a free port must be chosen")


def test_no_preference_lets_the_system_choose() -> None:
    """A zero preference yields an operating-system assigned port."""
    check(
        condition=WebTakeover.free_port(hosts=("127.0.0.1",), preferred=0) > 0,
        reason="the system must assign a free port",
    )


def test_the_system_control_reads_and_ends_a_real_process() -> None:
    """The default control sees a real process through ``psutil``."""
    child: Popen[bytes] = Popen(
        args=[executable, "-c", "import time; time.sleep(60)", "district"],
    )
    try:
        control: SystemProcessControl = SystemProcessControl()
        command: tuple[str, ...] = control.command(pid=child.pid)
        check(
            condition="district" in command,
            reason="the child arguments must be visible",
        )
        expect(
            actual=control.stop(pid=child.pid, grace=5.0, kill=1.0),
            expected=True,
        )
    finally:
        child.kill()


def test_the_system_control_kills_a_process_ignoring_term() -> None:
    """A server that ignores ``SIGTERM`` is killed with its children."""
    child: Popen[bytes] = Popen(
        args=[
            executable,
            "-c",
            dedent(
                text="""\
    import signal, sys, time
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    sys.stdout.write('ready\\n')
    sys.stdout.flush()
    time.sleep(60)""",
            ),
        ],
        stdout=PIPE,
    )
    try:
        _ = present(value=child.stdout).readline()
        control: SystemProcessControl = SystemProcessControl()
        expect(
            actual=control.stop(pid=child.pid, grace=0.05, kill=5.0),
            expected=True,
        )
    finally:
        child.kill()


def test_stopping_a_gone_process_is_already_retired() -> None:
    """A pid that no longer exists counts as retired."""
    child: Popen[bytes] = Popen(args=[executable, "-c", "pass"])
    _ = child.wait()
    control: SystemProcessControl = SystemProcessControl()
    expect(
        actual=control.stop(pid=child.pid, grace=0.1, kill=0.1),
        expected=True,
    )
