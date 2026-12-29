# Copyright (c) 2026 Project contributors.
"""Tests for the runnable Stationer manifest example."""

from __future__ import annotations

from io import StringIO
from typing import TYPE_CHECKING

from examples.tools.stationer import run
from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path

    from _pytest.monkeypatch import MonkeyPatch


def test_main_loads_the_bundled_example_manifest(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    """Run the example and verify the validated build configuration.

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
    check(condition="name:       my_app" in text, reason=text)
    check(condition="com.example.my-app" in text, reason=text)
    check(condition="python:3.13-slim-bookworm" in text, reason=text)
    check(condition="linux/amd64" in text, reason=text)
    check(condition="windows: skipped" in text, reason=text)
    entrypoint: Path = (
        run.Constants.artifacts / "my_app" / "src" / "my_app" / "__main__.py"
    )
    check(condition=entrypoint.is_file(), reason="entrypoint missing")
