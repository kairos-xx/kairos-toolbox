# Copyright (c) 2026 Project contributors.
"""Tests for the authenticated District Activity query routes."""

from __future__ import annotations

from sqlite3 import Connection, connect
from typing import TYPE_CHECKING, Final

from fastapi import HTTPException, Request

from tools.district.activity_api import ActivityRoutes
from tools.district.activity_io import ActivityIoRecorder
from tools.district.activity_model import ProcessKey, ProcessSample
from tools.district.activity_store import ActivityStore

from .helpers import check, expect

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path


class Constants:
    """Group test constants.

    Attributes:
        session: Fixture session identifier.

    """

    session: Final[str] = "e53cf5"


def _routes(*, home: Path) -> tuple[ActivityRoutes, ActivityStore]:
    """Build query routes over a scratch Activity store.

    Args:
        home: Scratch directory for the database.

    Returns:
        Routes bound to a fresh store, and the store.

    """
    store: ActivityStore = ActivityStore(path=home / "activity.db")
    return ActivityRoutes(store=store), store


def _request(*, query: str = "") -> Request:
    """Build one GET request with a raw query string.

    Args:
        query: Raw URL query string.

    Returns:
        A Starlette request.

    """
    return Request(
        scope={
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": [],
            "query_string": query.encode(encoding="ascii"),
        },
    )


def _sample(*, t_ms: int) -> ProcessSample:
    """Build one representative process sample.

    Args:
        t_ms: Observation timestamp.

    Returns:
        Populated process sample.

    """
    process_started: str = "100"
    return ProcessSample(
        key=ProcessKey(
            session_uuid="session-uuid",
            pid=42,
            started_token=process_started,
        ),
        session_id=Constants.session,
        parent_pid=1,
        name="python",
        command="python worker.py",
        t_ms=t_ms,
        cpu_milli=125,
        rss_bytes=4096,
        vms_bytes=8192,
        read_bytes=10,
        write_bytes=20,
        connections=(),
        listening_ports=(),
    )


def _status(*, action: Callable[[], object]) -> int:
    """Return the HTTP status a handler raises, or zero.

    Args:
        action: Zero-argument callable under test.

    Returns:
        The raised status code, or ``0`` when nothing was raised.

    """
    try:
        _ = action()
    except HTTPException as error:
        return error.status_code
    return 0


def test_tree_returns_processes_inside_the_requested_window(
    tmp_path: Path,
) -> None:
    """The tree endpoint reports samples matching the text filter.

    Args:
        tmp_path: Scratch directory.

    """
    routes, store = _routes(home=tmp_path)
    now: int = store.now_ms()
    store.write(samples=(_sample(t_ms=now),))
    body: Mapping[str, object] = routes.tree(
        request=_request(query=f"from={now - 1000}&to={now + 1000}"),
    )
    expect(actual=body["from"], expected=max(0, now - 1000))
    processes: object = body["processes"]
    check(
        condition=isinstance(processes, tuple) and len(processes) == 1,
        reason="the stored process is listed",
    )
    filtered: Mapping[str, object] = routes.tree(
        request=_request(query=f"from={now - 1000}&to={now + 1000}&q=nomatch"),
    )
    rows: object = filtered["processes"]
    check(
        condition=isinstance(rows, tuple) and len(rows) == 0,
        reason="the text filter removes unrelated processes",
    )


def test_series_validates_the_key_and_metric(tmp_path: Path) -> None:
    """Missing keys and unknown metrics are a 400.

    Args:
        tmp_path: Scratch directory.

    """
    routes, store = _routes(home=tmp_path)
    now: int = store.now_ms()
    store.write(samples=(_sample(t_ms=now),))
    expect(
        actual=_status(action=lambda: routes.series(request=_request())),
        expected=400,
    )
    expect(
        actual=_status(
            action=lambda: routes.series(
                request=_request(query="key=k&metric=bogus"),
            ),
        ),
        expected=400,
    )
    expect(
        actual=_status(
            action=lambda: routes.series(
                request=_request(query="key=k&from=x"),
            ),
        ),
        expected=400,
    )
    key: str = _sample(t_ms=now).key.value
    body: Mapping[str, object] = routes.series(
        request=_request(
            query=f"key={key}&metric=memory&from={now - 1000}&to={now + 1000}",
        ),
    )
    expect(actual=body["unit"], expected="bytes")
    expect(actual=body["tier"], expected="sample")


def test_series_reports_each_metric_unit(tmp_path: Path) -> None:
    """CPU, disk and network map to their public units.

    Args:
        tmp_path: Scratch directory.

    """
    routes, store = _routes(home=tmp_path)
    now: int = store.now_ms()
    units: dict[str, str] = {
        "cpu": "permille",
        "memory": "bytes",
        "disk": "bytes",
        "network": "unavailable",
    }
    for metric, unit in units.items():
        body: Mapping[str, object] = routes.series(
            request=_request(
                query=(
                    f"key=k&metric={metric}&from={now - 1000}&to={now + 1000}"
                ),
            ),
        )
        expect(actual=body["unit"], expected=unit)


def test_io_paginates_and_validates_the_cursor(tmp_path: Path) -> None:
    """Bad cursors are a 400 and rows carry a next cursor.

    Args:
        tmp_path: Scratch directory.

    """
    routes, _ = _routes(home=tmp_path)
    expect(
        actual=_status(
            action=lambda: routes.io(
                session=Constants.session,
                request=_request(query="after=x"),
            ),
        ),
        expected=400,
    )
    database: Connection = connect(database=tmp_path / "activity.db")
    _ = database.execute(
        "CREATE TABLE commands(command_id TEXT PRIMARY KEY,session_id TEXT)",
    )
    _ = database.execute(
        "INSERT INTO commands(command_id,session_id) VALUES(?,?)",
        ("command-1", Constants.session),
    )
    ActivityIoRecorder.ensure_schema(database=database)
    ActivityIoRecorder.record(
        database=database,
        command_id="command-1",
        finished_at="2026-10-26T09:00:00+00:00",
        output="ready",
    )
    database.commit()
    database.close()
    page: Mapping[str, object] = routes.io(
        session=Constants.session,
        request=_request(query="after=0&limit=10&from=0&to=9999999999999"),
    )
    rows: object = page["rows"]
    check(
        condition=isinstance(rows, tuple) and len(rows) == 1,
        reason="recorded output is returned",
    )
    empty: Mapping[str, object] = routes.io(
        session=Constants.session,
        request=_request(query="after=5&limit=10"),
    )
    expect(actual=empty["rows"], expected=())
    expect(actual=empty["next"], expected=5)
