"""Verify bounded terminal frames and complete transport writes."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from tests.tools.conjure.helpers import expect
from tools.conjure.mcp_terminal import ProcessTerminal


def test_terminal_completes_partial_writes_and_closes_once() -> None:
    """Preserve a complete frame when the transport accepts partial writes."""
    process: MagicMock = MagicMock()
    process.stdin.write.side_effect = [2, 3]
    with patch(
        target="tools.conjure.mcp_terminal.Popen",
        return_value=process,
    ):
        channel: ProcessTerminal = ProcessTerminal(argv=("unused",))
        channel.write(data=b"hello")
        expect(
            actual=[
                call.args[0] for call in process.stdin.write.call_args_list
            ],
            expected=[b"hello", b"llo"],
        )
        channel.close()
        channel.close()
        process.wait.assert_called_once()
        process.stdin.close.assert_called_once()
        process.stdout.close.assert_called_once()


@pytest.mark.parametrize("written", [0, -1])
def test_terminal_refuses_zero_progress(written: int) -> None:
    """Refuse broken streams instead of losing bytes or spinning indefinitely.

    Args:
        written: Non-progress result supplied by the transport.

    """
    process: MagicMock = MagicMock()
    process.stdin.write.return_value = written
    with patch(
        target="tools.conjure.mcp_terminal.Popen",
        return_value=process,
    ):
        channel: ProcessTerminal = ProcessTerminal(argv=("unused",))
        try:
            with pytest.raises(expected_exception=OSError, match="complete"):
                channel.write(data=b"hello")
            with pytest.raises(expected_exception=ValueError, match="limit"):
                channel.write(data=b"x" * 65537)
            with pytest.raises(expected_exception=ValueError, match="limit"):
                _ = channel.read(maximum=65537)
        finally:
            channel.close()
        expect(actual=channel.read(), expected=b"")
        with pytest.raises(expected_exception=ValueError, match="unavailable"):
            channel.write(data=b"closed")
