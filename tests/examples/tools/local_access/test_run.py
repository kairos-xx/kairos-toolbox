# Copyright (c) 2026 Project contributors.
"""Tests for the runnable local-access classification example."""

from __future__ import annotations

from io import StringIO
from typing import TYPE_CHECKING

from examples.tools.local_access import run
from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from _pytest.monkeypatch import MonkeyPatch


def test_main_classifies_every_peer_case(
    monkeypatch: MonkeyPatch,
) -> None:
    """Run the example and verify each decision class appears.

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
    # Every decision branch shows up exactly once in the case table.
    for reason in (
        "direct_lan",
        "peer_not_allowed",
        "destination_not_allowed",
        "invalid_peer",
        "missing_peer",
    ):
        check(condition=f"reason={reason}" in text, reason=text)
