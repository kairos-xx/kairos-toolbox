# Copyright (c) 2026 Project contributors.
"""Tests for the runnable Persienne popup-config example."""

from __future__ import annotations

from io import StringIO
from typing import TYPE_CHECKING

from examples.tools.persienne import run
from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from _pytest.monkeypatch import MonkeyPatch


def test_main_describes_the_demo_popup_without_a_display(
    monkeypatch: MonkeyPatch,
) -> None:
    """Run the example and verify config fields plus template names.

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
    # The demo document's fields and all three native helper templates
    # are described — with no Tk window attempted.
    check(condition="corner:" in text, reason=text)
    check(condition="geometry:" in text, reason=text)
    for template in ("linux.tsh", "macos.tjs", "windows.tps1"):
        check(condition=template in text, reason=text)
    check(condition="no window opened" in text, reason=text)
