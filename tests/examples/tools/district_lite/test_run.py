# Copyright (c) 2026 Project contributors.
"""Tests for the runnable District-lite scripted-broker example."""

from __future__ import annotations

from io import StringIO
from typing import TYPE_CHECKING
from zipfile import is_zipfile

from examples.tools.district_lite import run
from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path

    from _pytest.monkeypatch import MonkeyPatch


def test_main_runs_a_job_against_the_scripted_broker(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    """Run the example and verify the run plus the built archive.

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
    check(condition="built client archive" in text, reason=text)
    check(condition="job exit status: 0" in text, reason=text)
    archive: Path = run.Constants.artifacts / "client.pyz"
    check(condition=archive.is_file(), reason="client.pyz missing")
    check(
        condition=is_zipfile(filename=archive),
        reason="client.pyz is not a zip archive",
    )
