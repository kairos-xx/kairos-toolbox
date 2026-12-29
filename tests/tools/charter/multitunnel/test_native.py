# Copyright (c) 2026 MultiTunnel contributors.
"""Validate native process allowlisting.

Validate native process allowlisting, time budgets, and non-shell
execution.
"""

from __future__ import annotations

from asyncio import sleep
from subprocess import DEVNULL, CompletedProcess
from typing import Final

import pytest

from tools.charter.multitunnel import native

from .support import expect


class Constants:
    """Expected native process test results.

    Attributes:
        failure_exit_code: Simulated nonzero native process status.

    """

    failure_exit_code: Final[int] = 3


def test_reject_unapproved_native_commands(
    *,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Prevent arbitrary process commands.

    Prevent arbitrary process commands, unsuitable timeouts, or relative
    executables.

    Args:
        monkeypatch: Deterministic executable-resolution fixture.

    """
    with pytest.raises(
        expected_exception=ValueError,
        match="Unapproved native executable",
    ):
        _ = native.run_native(args=("shell", "--version"))
    with pytest.raises(expected_exception=ValueError, match="invalid timeout"):
        _ = native.run_native(args=("docker", "ps"), timeout=0)

    def missing(*, cmd: str) -> None:
        """Simulate an approved but unavailable native executable.

        Args:
            cmd: Requested executable name.

        """
        expect(
            condition=cmd == "docker",
            expression="expected executable resolution",
        )

    monkeypatch.setattr(target=native, name="which", value=missing)
    with pytest.raises(
        expected_exception=FileNotFoundError,
        match="Native executable not found",
    ):
        _ = native.run_native(args=("docker", "ps"))

    def relative(*, cmd: str) -> str:
        """Return a deliberately unsafe relative command path.

        Args:
            cmd: Requested approved binary name.

        Returns:
            Relative path that must be rejected.

        """
        expect(condition=cmd == "docker", expression="approved lookup only")
        return "relative/docker"

    monkeypatch.setattr(target=native, name="which", value=relative)
    with pytest.raises(
        expected_exception=FileNotFoundError,
        match="Native executable not found",
    ):
        _ = native.run_native(args=("docker", "ps"))


def test_capture_bounded_native_output(
    *,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Validate decoded process output.

    Validate decoded process output, exit status and approved argument
    vectors.

    Args:
        monkeypatch: Native subprocess fixtures.

    """

    def executable(*, cmd: str) -> str:
        """Return the expected absolute mock executable.

        Args:
            cmd: Allowed command basename.

        Returns:
            Absolute expected command location.

        """
        expect(
            condition=cmd == "systemctl",
            expression="systemd executable only",
        )
        return "/usr/bin/systemctl"

    async def process(
        *,
        command: tuple[str, ...],
        stdin: int,
        check: bool,
    ) -> CompletedProcess[bytes]:
        """Simulate native execution without creating child processes.

        Args:
            command: Fully qualified executable and arguments.
            stdin: Native standard-input disposition.
            check: Whether nonzero status raises.

        Returns:
            Fixed error status with encoded diagnostics.

        """
        expect(
            condition=command == ("/usr/bin/systemctl", "--version")
            and stdin == DEVNULL
            and not check,
            expression="safe native spawn options",
        )
        return CompletedProcess(
            args=command,
            returncode=3,
            stdout=b"status \xff",
            stderr=b"failure",
        )

    monkeypatch.setattr(target=native, name="which", value=executable)
    monkeypatch.setattr(target=native, name="run_process", value=process)
    result: CompletedProcess[str] = native.run_native(
        args=("systemctl", "--version"),
    )
    expect(
        condition=result.returncode == Constants.failure_exit_code
        and result.stdout == "status \ufffd"
        and result.stderr == "failure",
        expression=(
            "decoded native output retained without failing on nonzero exit"
        ),
    )


def test_bound_native_command_duration(
    *,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stop stalled native process invocations at their configured deadline.

    Args:
        monkeypatch: Deterministic slow process fixtures.

    """

    def executable(*, cmd: str) -> str:
        """Resolve the single test executor.

        Args:
            cmd: Approved executable name.

        Returns:
            Absolute expected program location.

        """
        expect(condition=cmd == "docker", expression="only Docker allowed")
        return "/usr/bin/docker"

    async def stalled(
        *,
        command: tuple[str, ...],
        stdin: int,
        check: bool,
    ) -> CompletedProcess[bytes]:
        """Delay long enough for a cooperative cancellation.

        Args:
            command: Approved executor arguments.
            stdin: Input mode.
            check: Exit validation choice.

        Returns:
            Unreachable successful process response.

        """
        _ = (command, stdin, check)
        await sleep(delay=0.1)
        return CompletedProcess(
            args=command,
            returncode=0,
            stdout=b"",
            stderr=b"",
        )

    monkeypatch.setattr(target=native, name="which", value=executable)
    monkeypatch.setattr(target=native, name="run_process", value=stalled)
    with pytest.raises(expected_exception=TimeoutError):
        _ = native.run_native(args=("docker", "ps"), timeout=0.001)
