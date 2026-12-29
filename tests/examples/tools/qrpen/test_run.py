# Copyright (c) 2026 Project contributors.
"""Tests for the runnable Qrpen terminal-QR example."""

from __future__ import annotations

from io import StringIO
from typing import TYPE_CHECKING

from examples.tools.qrpen import run
from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path

    from _pytest.monkeypatch import MonkeyPatch


def test_main_renders_a_terminal_qr_code(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    """Run the example and verify the code, frame and size report.

    Args:
        tmp_path: Private directory standing in for artifacts.
        monkeypatch: Redirects the example's stdout and artifact root.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    buffer: StringIO = StringIO()
    monkeypatch.setattr(target=run, name="stdout", value=buffer)
    # Isolate the artifact directory per worker — parallel shards must
    # not share the example's real artifacts/ tree.
    monkeypatch.setattr(
        target=run.Constants,
        name="artifacts",
        value=tmp_path,
    )
    status: int = run.main()
    text: str = buffer.getvalue()
    expect(actual=status, expected=0)
    # The encoder reported a version, the framed matrix is present and
    # the pre-render size estimate was printed.
    check(condition="QR version" in text, reason=text)
    check(condition="dark modules" in text, reason=text)
    check(condition="text_size" in text, reason=text)
    check(condition="█" in text, reason=text)
    check(
        condition=(tmp_path / "qr.png").is_file(),
        reason="qr.png missing from the artifact directory",
    )
    check(
        condition=(tmp_path / "qr.svg").is_file(),
        reason="qr.svg missing from the artifact directory",
    )
