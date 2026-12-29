# Copyright (c) 2026 Project contributors.
"""Tests for the runnable Charter registry example."""

from __future__ import annotations

from io import StringIO
from json import loads
from typing import TYPE_CHECKING, cast

from examples.tools.charter import run
from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path

    from _pytest.monkeypatch import MonkeyPatch


def test_main_prunes_the_dead_tunnel_record(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    """Run the example and verify the registry drops dead pids.

    Args:
        tmp_path: Private directory standing in for artifacts.
        monkeypatch: Redirects artifacts and stdout.

    Raises:
        AssertionError: If the operation cannot complete.
        TypeError: If the registry document is not a list.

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
    check(condition="registered 2 records" in text, reason=text)
    check(condition="1 of 2 records survived" in text, reason=text)
    registry: Path = run.Constants.artifacts / "registry.json"
    check(condition=registry.is_file(), reason="registry.json missing")
    document: object = loads(s=registry.read_text(encoding="utf-8"))
    if isinstance(document, list):
        expect(actual=len(cast(typ="list[object]", val=document)), expected=1)
    else:
        raise TypeError
