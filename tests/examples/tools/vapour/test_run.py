# Copyright (c) 2026 Project contributors.
"""Tests for the runnable Vapour progress-board example."""

from __future__ import annotations

from io import StringIO
from typing import TYPE_CHECKING

from examples.tools.vapour import run
from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from _pytest.monkeypatch import MonkeyPatch


def test_main_renders_three_dashboard_snapshots(
    monkeypatch: MonkeyPatch,
) -> None:
    """Run the example and verify the start/mid/done frames.

    Args:
        monkeypatch: Redirects the example's stdout.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    buffer: StringIO = StringIO()
    monkeypatch.setattr(target=run, name="stdout", value=buffer)
    status: int = run.main()
    text: str = buffer.getvalue()
    expect(actual=status, expected=0)
    # Three snapshots were rendered: an empty batch, a mid-flight one
    # and a finished one — each with an aggregate TOTAL row.
    for marker in ("tick 0", "tick 1", "tick 2", "TOTAL"):
        check(condition=marker in text, reason=text)
    check(condition="0.00%" in text, reason=text)
    check(condition="42.50%" in text, reason=text)
    check(condition="100.00%" in text, reason=text)
