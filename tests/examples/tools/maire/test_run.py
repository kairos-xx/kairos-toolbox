# Copyright (c) 2026 Project contributors.
"""Tests for the runnable Maire dry-run install example."""

from __future__ import annotations

from io import StringIO
from typing import TYPE_CHECKING

from examples.tools.maire import run
from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path

    from _pytest.monkeypatch import MonkeyPatch


def test_main_plans_a_reversible_install(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    """Run the example and verify the staged package plus exit status.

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
    check(condition="exit status: 0" in text, reason=text)
    example: Path = run.Constants.artifacts
    check(
        condition=(example / "payload" / "example").is_file(),
        reason="staged payload missing",
    )
    check(
        condition=(example / "install.json").is_file(),
        reason="staged install.json missing",
    )
