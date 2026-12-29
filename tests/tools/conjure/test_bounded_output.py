"""Exercise output limits and control-process cancellation without Docker."""

from __future__ import annotations

from hashlib import sha256
from sys import executable
from typing import TYPE_CHECKING

import pytest

from tests.tools.conjure.helpers import expect
from tools.conjure.bounded_output import capture

if TYPE_CHECKING:
    from tools.conjure.models import CommandResult


def test_capture_preserves_nonzero_exit() -> None:
    """A guest failure remains a failure rather than a successful capture."""
    result: CommandResult = capture(
        argv=(executable, "-c", "import sys; print('failed'); sys.exit(7)"),
        timeout_seconds=5.0,
        max_bytes=1024,
    )
    expect(actual=result.return_code, expected=7)
    expect(actual=result.stdout.strip(), expected="failed")


def test_output_budget_kills_the_control_process() -> None:
    """An output flood cannot grow the broker's capture buffer indefinitely."""
    with pytest.raises(expected_exception=RuntimeError, match="output budget"):
        _ = capture(
            argv=(executable, "-c", "print('x' * 100000)"),
            timeout_seconds=5.0,
            max_bytes=128,
        )


def test_deadline_kills_the_control_process() -> None:
    """A silent backend process cannot keep the capture alive forever."""
    with pytest.raises(expected_exception=RuntimeError, match="deadline"):
        _ = capture(
            argv=(executable, "-c", "from time import sleep; sleep(10)"),
            timeout_seconds=0.05,
            max_bytes=128,
        )


def test_invalid_limits_fail_before_process_creation() -> None:
    """Unbounded and non-finite timeouts are rejected."""
    with pytest.raises(expected_exception=ValueError, match="positive"):
        _ = capture(
            argv=(executable,),
            timeout_seconds=float("inf"),
            max_bytes=1,
        )


def test_control_input_is_bounded_and_kept_out_of_arguments() -> None:
    """Keep private control input on stdin, outside process arguments."""
    script: str = (
        "from sys import stdin;from hashlib import sha256;"
        "print(sha256(stdin.buffer.read()).hexdigest())"
    )
    data: bytes = b"private-control-input" * 4096
    result: CommandResult = capture(
        argv=(executable, "-c", script),
        timeout_seconds=5,
        max_bytes=128,
        input_bytes=data,
    )
    expect(actual=result.return_code, expected=0)
    expect(actual=result.command, expected=(executable, "-c", script))
    expect(
        actual=result.stdout.strip(),
        expected=sha256(data=data).hexdigest(),
    )
    with pytest.raises(expected_exception=ValueError, match="input exceeded"):
        _ = capture(
            argv=(executable,),
            timeout_seconds=5,
            max_bytes=128,
            input_bytes=b"x" * (1024 * 1024 + 1),
        )
