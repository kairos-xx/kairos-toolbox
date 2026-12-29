# Copyright (c) 2026 Project contributors.
"""Tests for the runnable Bowman delegation example."""

from __future__ import annotations

from io import StringIO
from json import loads
from typing import TYPE_CHECKING, cast

from examples.tools.bowman import run
from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path

    from _pytest.monkeypatch import MonkeyPatch


def test_main_issues_and_chains_audit_records(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    """Run the example and verify the delegation plus audit chain.

    Args:
        tmp_path: Private directory standing in for artifacts.
        monkeypatch: Redirects artifacts and stdout.

    Raises:
        AssertionError: If the operation cannot complete.
        TypeError: If the audit records are not objects.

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
    check(condition="validate(): accepted" in text, reason=text)
    check(condition="chain intact: True" in text, reason=text)
    check(condition="refused" in text, reason=text)
    audit: Path = run.Constants.artifacts / "audit.jsonl"
    check(condition=audit.is_file(), reason="audit.jsonl missing")
    records: list[object] = [
        loads(s=line)
        for line in audit.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    expect(actual=len(records), expected=3)
    first: object = records[0]
    second: object = records[1]
    if isinstance(first, dict) and isinstance(second, dict):
        expect(
            actual=cast(typ="dict[str,object]", val=second)["previous_hash"],
            expected=cast(typ="dict[str,object]", val=first)["record_hash"],
        )
    else:
        raise TypeError
