# Copyright (c) 2026 Project contributors.
"""Tests for the runnable District activity-store example."""

from __future__ import annotations

from io import StringIO
from typing import TYPE_CHECKING

from examples.tools.district import run
from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path

    from _pytest.monkeypatch import MonkeyPatch


def test_main_writes_and_queries_activity_samples(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    """Run the example and verify store write plus tree/series reads.

    Args:
        tmp_path: Private directory standing in for artifacts.
        monkeypatch: Redirects artifacts and stdout.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    buffer: StringIO = StringIO()
    monkeypatch.setattr(
        target=run.Constants,
        name="artifacts",
        value=tmp_path,
    )
    monkeypatch.setattr(target=run, name="stdout", value=buffer)
    status: int = run.main()
    text: str = buffer.getvalue()
    expect(actual=status, expected=0)
    check(condition="wrote 5 samples" in text, reason=text)
    check(condition="tree(): 1 process" in text, reason=text)
    check(condition="state=exited" in text, reason=text)
    check(condition="series(cpu): 5 bucket" in text, reason=text)
    check(
        condition=(run.Constants.artifacts / "activity.db").is_file(),
        reason="activity.db missing",
    )
