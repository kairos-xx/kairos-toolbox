# Copyright (c) 2026 Project contributors.
"""Focused coverage for deterministic web and API helpers."""

from __future__ import annotations

from json import loads
from typing import TYPE_CHECKING

import pytest
from district.web import WebDashboard
from district.web_api import ApiRoutes
from fastapi import HTTPException, Response

from .helpers import check, expect

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


def test_dashboard_payload_and_origin_helpers() -> None:
    """Verify viewer filtering, origins, console paths and fixed ports."""
    source: str = (
        '{"sessions":[{"id":"s1"},{"id":"s2","state":"RUNNING",'
        '"cpuPercent":1.5,"rssBytes":100,"processCount":1,'
        '"clients":1}],"events":[1],"commands":[2]}'
    )
    payload: dict[str, object] = loads(
        s=WebDashboard.viewer_payload(payload=source, session_id="s2"),
    )
    expect(
        actual=payload["sessions"],
        expected=[
            {
                "id": "s2",
                "state": "RUNNING",
                "cpuPercent": 1.5,
                "rssBytes": 100,
                "processCount": 1,
                "clients": 1,
            },
        ],
    )
    expect(actual=payload["events"], expected=[])
    expect(actual=payload["commands"], expected=[])
    empty: dict[str, object] = loads(
        s=WebDashboard.viewer_payload(payload="[]", session_id="s1"),
    )
    expect(actual=empty["sessions"], expected=[])
    expect(
        actual=WebDashboard.port(host="127.0.0.1", requested=8123),
        expected=8123,
    )
    check(
        condition=WebDashboard.port(host="127.0.0.1", requested=0) > 0,
        reason="ephemeral port resolves",
    )
    check(
        condition=WebDashboard.same_origin(headers={"host": "example.test"}),
        reason="missing origin is same-origin",
    )
    check(
        condition=WebDashboard.same_origin(
            headers={"host": "example.test", "origin": "https://example.test"},
        ),
        reason="matching origin passes",
    )
    check(
        condition=not WebDashboard.same_origin(
            headers={"host": "example.test", "origin": "https://other.test"},
        ),
        reason="cross-site origin fails",
    )
    expect(
        actual=WebDashboard.console_destination(session_id="a b"),
        expected="/console?session=a+b&readonly=1",
    )
    expect(
        actual=WebDashboard.console_destination(
            session_id="s1",
            readonly=False,
        ),
        expected="/console?session=s1",
    )
    expect(
        actual=WebDashboard.health_check(url="https://example.test"),
        expected=False,
    )
    expect(actual=WebDashboard.health_check(url="http://[bad"), expected=False)
    lan_address: Callable[..., object] = vars(WebDashboard)["_lan_address"]
    expect(actual=lan_address(lan=False), expected=None)
    totals: dict[str, object] = vars(WebDashboard)["_totals"](
        sessions=[
            {
                "state": "RUNNING",
                "cpuPercent": 1.25,
                "rssBytes": 100,
                "processCount": 2,
                "clients": 1,
            },
            {
                "state": "IDLE",
                "cpuPercent": 2.25,
                "rssBytes": 200,
                "processCount": 3,
                "clients": 0,
            },
        ],
    )
    expect(actual=totals["sessions"], expected=2)
    expect(actual=totals["active"], expected=1)
    expect(actual=totals["idle"], expected=1)
    expect(actual=totals["cpuPercent"], expected=3.5)
    expect(actual=totals["rssBytes"], expected=300)
    private: Callable[..., Response] = vars(WebDashboard)["_private"]
    response: Response = private(response=Response())
    expect(actual=response.headers["Cache-Control"], expected="no-store")
    expect(actual=response.headers["Referrer-Policy"], expected="no-referrer")


def test_api_value_object_root_and_broker_helpers(tmp_path: Path) -> None:
    """API helper validation covers valid and malformed policy inputs.

    Args:
        tmp_path: Scratch policy root.

    """
    resolved_roots: Callable[..., tuple[Path, ...]] = vars(ApiRoutes)[
        "_resolved_roots"
    ]
    expect(actual=resolved_roots(value=None), expected=())
    expect(actual=resolved_roots(value=[1]), expected=())
    roots: tuple[Path, ...] = resolved_roots(value=[str(object=tmp_path)])
    expect(actual=roots, expected=(tmp_path.resolve(),))
    values_of: Callable[..., dict[str, str]] = vars(ApiRoutes)["_values"]
    expect(actual=values_of(body={}), expected={})
    expect(
        actual=values_of(body={"values": {"a": 1, "b": None}}),
        expected={"a": "1", "b": ""},
    )
    with pytest.raises(expected_exception=HTTPException):
        _ = values_of(body={"values": []})
    object_of: Callable[..., dict[str, object]] = vars(ApiRoutes)["_object"]
    expect(actual=object_of(body={}, name="policy"), expected={})
    with pytest.raises(expected_exception=HTTPException):
        _ = object_of(body={"policy": []}, name="policy")
    child: Path = tmp_path / "child.txt"
    child.write_text(data="hello", encoding="utf-8")
    broker_command: Callable[..., tuple[int, str, str]] = vars(ApiRoutes)[
        "_broker_command"
    ]
    expect(
        actual=broker_command(arguments=("pwd",), cwd=tmp_path, roots=roots)[
            0
        ],
        expected=0,
    )
    expect(
        actual=broker_command(
            arguments=("cat", "child.txt"),
            cwd=tmp_path,
            roots=roots,
        ),
        expected=(0, "hello", ""),
    )
    expect(
        actual=broker_command(arguments=("ls",), cwd=tmp_path, roots=roots)[0],
        expected=0,
    )
    expect(
        actual=broker_command(
            arguments=("stat", "child.txt"),
            cwd=tmp_path,
            roots=roots,
        )[0],
        expected=0,
    )
    expect(
        actual=broker_command(
            arguments=("cat", "../outside"),
            cwd=tmp_path,
            roots=roots,
        )[0],
        expected=2,
    )
