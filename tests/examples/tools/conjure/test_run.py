# Copyright (c) 2026 Project contributors.
"""Tests for the runnable Conjure job-service example."""

from __future__ import annotations

from io import StringIO
from typing import TYPE_CHECKING

from examples.tools.conjure import run
from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from _pytest.monkeypatch import MonkeyPatch


def test_main_serves_jobs_over_loopback(
    monkeypatch: MonkeyPatch,
) -> None:
    """Run the example and verify the submit/read/auth flow.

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
    # Submit succeeds, the job is readable, a scoped-out route refuses
    # and a wrong token is rejected — the whole access path ran.
    check(condition="POST /jobs -> 201" in text, reason=text)
    check(condition="GET /jobs/" in text, reason=text)
    check(condition="'status': 'queued'" in text, reason=text)
    check(condition="(bad token) -> 401" in text, reason=text)
