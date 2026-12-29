# Copyright (c) 2026 Project contributors.
"""Tests for the District MCP Streamable HTTP transport."""

from __future__ import annotations

from json import dumps
from typing import TYPE_CHECKING, Final, cast, final

from district.core import District, SessionRepository
from district.pairing import PairingAuth, PairingConstants, PairingKind
from district.web import WebDashboard
from fastapi.testclient import TestClient
from mcp_shipyard.monitoring.http import McpSessions

from mcp.tools.district.server import DistrictMcpServer
from tests.tools.district.helpers import check, expect, section

if TYPE_CHECKING:
    from pathlib import Path

    import pytest
    from mcp_shipyard.monitoring.json_types import JsonObject

    from tests.tools.district.helpers import Response


@final
class Constants:
    """Group test constants.

    Attributes:
        key: Fixed signing key.
        json: JSON media type header.
        evil: A foreign origin.
        trace: A W3C trace id.
        min_session_id: Least length of an issued session id.

    """

    key: Final[bytes] = b"m" * PairingConstants.key_bytes
    json: Final[dict[str, str]] = {"content-type": "application/json"}
    evil: Final[str] = "https://evil.example"
    trace: Final[str] = "0af7651916cd43dd8448eb211c80319c"
    min_session_id: Final[int] = 16


def _dashboard(*, home: Path, paired: bool = True) -> WebDashboard:
    """Create a dashboard, with pairing on unless told otherwise.

    Args:
        home: Scratch home directory.
        paired: Whether device pairing is required.

    Returns:
        The dashboard.

    """
    dashboard: WebDashboard = WebDashboard(
        service=District(repository=SessionRepository(home=home)),
        home=home,
    )
    if paired:
        dashboard.auth = PairingAuth(key=Constants.key)
    return dashboard


def _owner(*, dashboard: WebDashboard) -> dict[str, str]:
    """Build bearer headers for an owner session.

    Args:
        dashboard: Dashboard whose key signs the token.

    Returns:
        Request headers carrying an owner bearer token.

    """
    auth: PairingAuth = cast(typ="PairingAuth", val=dashboard.auth)
    token: str = auth.mint(kind=PairingKind.session)
    return {**Constants.json, "authorization": f"Bearer {token}"}


def _rpc(*, method: str, identifier: int | None = 1) -> str:
    """Encode one JSON-RPC request.

    Args:
        method: JSON-RPC method.
        identifier: Request id; omitted for a notification.

    Returns:
        The request body.

    """
    request: JsonObject = {"jsonrpc": "2.0", "method": method}
    if identifier is not None:
        request["id"] = identifier
    return dumps(obj=request)


def _client(*, dashboard: WebDashboard) -> TestClient:
    """Create a test client for a dashboard.

    Args:
        dashboard: Dashboard under test.

    Returns:
        The client.

    """
    return TestClient(app=dashboard.application())


def test_anonymous_requests_are_refused_and_counted(tmp_path: Path) -> None:
    """No credential means 401 with a Bearer challenge, and a metric.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    dashboard: WebDashboard = _dashboard(home=tmp_path)
    reply: Response = _client(dashboard=dashboard).post(
        url="/mcp",
        content=_rpc(method="ping"),
        headers=Constants.json,
    )
    expect(actual=reply.status_code, expected=401)
    check(
        condition="Bearer" in reply.headers["www-authenticate"],
        reason="missing challenge",
    )
    stats: dict[str, object] = (
        _client(dashboard=dashboard)
        .get(
            url="/api/mcp/stats",
            headers=_owner(dashboard=dashboard),
        )
        .json()
    )
    check(
        condition="http/unauthorized" in section(value=stats["methods"]),
        reason="refusal not counted",
    )


def test_forged_and_view_only_credentials_are_refused(
    tmp_path: Path,
) -> None:
    """A forged bearer is 401 and a viewer cookie is 403.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    dashboard: WebDashboard = _dashboard(home=tmp_path)
    client: TestClient = _client(dashboard=dashboard)
    forged: Response = client.post(
        url="/mcp",
        content=_rpc(method="ping"),
        headers={**Constants.json, "authorization": "Bearer forged.token"},
    )
    expect(actual=forged.status_code, expected=401)
    auth: PairingAuth = cast(typ="PairingAuth", val=dashboard.auth)
    client.cookies.set(
        name=PairingConstants.cookie,
        value=auth.mint_viewer(session_id="abc"),
    )
    viewer: Response = client.post(
        url="/mcp",
        content=_rpc(method="ping"),
        headers=Constants.json,
    )
    expect(actual=viewer.status_code, expected=403)


def test_cross_origin_requests_are_refused_even_with_a_valid_token(
    tmp_path: Path,
) -> None:
    """A foreign Origin is 403 regardless of credential.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    dashboard: WebDashboard = _dashboard(home=tmp_path)
    reply: Response = _client(dashboard=dashboard).post(
        url="/mcp",
        content=_rpc(method="ping"),
        headers={**_owner(dashboard=dashboard), "origin": Constants.evil},
    )
    expect(actual=reply.status_code, expected=403)


def test_owner_cookie_and_bearer_both_work(tmp_path: Path) -> None:
    """The signed owner value authenticates as cookie or bearer.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    dashboard: WebDashboard = _dashboard(home=tmp_path)
    client: TestClient = _client(dashboard=dashboard)
    bearer: Response = client.post(
        url="/mcp",
        content=_rpc(method="ping"),
        headers=_owner(dashboard=dashboard),
    )
    expect(actual=bearer.status_code, expected=200)
    expect(actual=bearer.json()["result"], expected={})
    auth: PairingAuth = cast(typ="PairingAuth", val=dashboard.auth)
    client.cookies.set(
        name=PairingConstants.cookie,
        value=auth.mint(kind=PairingKind.session),
    )
    cookie: Response = client.post(
        url="/mcp",
        content=_rpc(method="ping"),
        headers=Constants.json,
    )
    expect(actual=cookie.status_code, expected=200)


def test_initialize_opens_a_session_that_later_calls_can_use(
    tmp_path: Path,
) -> None:
    """The session id is issued once and then required to be known.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    dashboard: WebDashboard = _dashboard(home=tmp_path)
    client: TestClient = _client(dashboard=dashboard)
    headers: dict[str, str] = _owner(dashboard=dashboard)
    opened: Response = client.post(
        url="/mcp",
        content=_rpc(method="initialize"),
        headers=headers,
    )
    expect(actual=opened.status_code, expected=200)
    session: str = opened.headers["mcp-session-id"]
    check(
        condition=len(session) >= Constants.min_session_id,
        reason="session id too short",
    )
    listed: Response = client.post(
        url="/mcp",
        content=_rpc(method="tools/list"),
        headers={**headers, "mcp-session-id": session},
    )
    expect(actual=listed.status_code, expected=200)
    names: list[str] = [
        str(object=section(value=tool)["name"])
        for tool in cast(
            typ="list[object]",
            val=section(value=listed.json()["result"])["tools"],
        )
    ]
    check(condition="district_health" in names, reason="tools missing")
    stranger: Response = client.post(
        url="/mcp",
        content=_rpc(method="tools/list"),
        headers={**headers, "mcp-session-id": "nope"},
    )
    expect(actual=stranger.status_code, expected=404)


def test_delete_ends_a_session(tmp_path: Path) -> None:
    """DELETE closes the session; closing twice is 404.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    dashboard: WebDashboard = _dashboard(home=tmp_path)
    client: TestClient = _client(dashboard=dashboard)
    headers: dict[str, str] = _owner(dashboard=dashboard)
    session: str = client.post(
        url="/mcp",
        content=_rpc(method="initialize"),
        headers=headers,
    ).headers["mcp-session-id"]
    ended: Response = client.delete(
        url="/mcp",
        headers={**headers, "mcp-session-id": session},
    )
    expect(actual=ended.status_code, expected=204)
    again: Response = client.delete(
        url="/mcp",
        headers={**headers, "mcp-session-id": session},
    )
    expect(actual=again.status_code, expected=404)
    used: Response = client.post(
        url="/mcp",
        content=_rpc(method="ping"),
        headers={**headers, "mcp-session-id": session},
    )
    expect(actual=used.status_code, expected=404)


def test_get_is_not_offered(tmp_path: Path) -> None:
    """The server-initiated stream is declined with an Allow header.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    dashboard: WebDashboard = _dashboard(home=tmp_path)
    reply: Response = _client(dashboard=dashboard).get(
        url="/mcp",
        headers=_owner(dashboard=dashboard),
    )
    expect(actual=reply.status_code, expected=405)
    check(condition="POST" in reply.headers["allow"], reason="no Allow")


def test_notifications_are_accepted_without_a_body(tmp_path: Path) -> None:
    """A message with no id is acknowledged with 202.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    dashboard: WebDashboard = _dashboard(home=tmp_path)
    reply: Response = _client(dashboard=dashboard).post(
        url="/mcp",
        content=_rpc(method="notifications/initialized", identifier=None),
        headers=_owner(dashboard=dashboard),
    )
    expect(actual=reply.status_code, expected=202)
    expect(actual=reply.content, expected=b"")


def test_malformed_input_gets_http_400_with_a_jsonrpc_error(
    tmp_path: Path,
) -> None:
    """Unparsable JSON is -32700 over HTTP 400.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    dashboard: WebDashboard = _dashboard(home=tmp_path)
    reply: Response = _client(dashboard=dashboard).post(
        url="/mcp",
        content="{broken",
        headers=_owner(dashboard=dashboard),
    )
    expect(actual=reply.status_code, expected=400)
    expect(
        actual=section(value=reply.json()["error"])["code"],
        expected=-32700,
    )


def test_non_json_bodies_and_bad_versions_are_rejected(
    tmp_path: Path,
) -> None:
    """Content-type and protocol-version headers are enforced.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    dashboard: WebDashboard = _dashboard(home=tmp_path)
    client: TestClient = _client(dashboard=dashboard)
    headers: dict[str, str] = _owner(dashboard=dashboard)
    plain: Response = client.post(
        url="/mcp",
        content=_rpc(method="ping"),
        headers={**headers, "content-type": "text/plain"},
    )
    expect(actual=plain.status_code, expected=415)
    stale: Response = client.post(
        url="/mcp",
        content=_rpc(method="ping"),
        headers={**headers, "mcp-protocol-version": "1999-01-01"},
    )
    expect(actual=stale.status_code, expected=400)
    good: Response = client.post(
        url="/mcp",
        content=_rpc(method="ping"),
        headers={**headers, "mcp-protocol-version": "2025-03-26"},
    )
    expect(actual=good.status_code, expected=200)


def test_oversized_bodies_are_rejected_before_parsing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A declared length past the limit is 413.

    Args:
        tmp_path: Temporary directory supplied by pytest.
        monkeypatch: Pytest monkeypatch fixture.

    """
    monkeypatch.setattr(
        target=DistrictMcpServer,
        name="max_request_bytes",
        value=50,
    )
    dashboard: WebDashboard = _dashboard(home=tmp_path)
    reply: Response = _client(dashboard=dashboard).post(
        url="/mcp",
        content=" " * 51 + _rpc(method="ping"),
        headers=_owner(dashboard=dashboard),
    )
    expect(actual=reply.status_code, expected=413)


def test_tool_calls_run_over_http_and_carry_the_trace(
    tmp_path: Path,
) -> None:
    """A tool call works remotely and its trace id reaches telemetry.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    dashboard: WebDashboard = _dashboard(home=tmp_path)
    client: TestClient = _client(dashboard=dashboard)
    reply: Response = client.post(
        url="/mcp",
        content=dumps(
            obj={
                "jsonrpc": "2.0",
                "id": 9,
                "method": "tools/call",
                "params": {"name": "district_health", "arguments": {}},
            },
        ),
        headers={
            **_owner(dashboard=dashboard),
            "traceparent": f"00-{Constants.trace}-b7ad6b7169203331-01",
        },
    )
    expect(actual=reply.status_code, expected=200)
    structured: dict[str, object] = section(
        value=section(value=reply.json()["result"])["structuredContent"],
    )
    expect(actual=structured["live_sessions"], expected=0)
    stats: dict[str, object] = client.get(
        url="/api/mcp/stats",
        headers=_owner(dashboard=dashboard),
    ).json()
    recent: list[dict[str, object]] = [
        section(value=record)
        for record in cast(typ="list[object]", val=stats["recent"])
        if section(value=record)["tool"] == "district_health"
    ]
    expect(actual=recent[0]["trace_id"], expected=Constants.trace)
    expect(actual=recent[0]["transport"], expected="http")


def test_metrics_and_stats_need_credentials(tmp_path: Path) -> None:
    """Both observability endpoints refuse anonymous callers.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    dashboard: WebDashboard = _dashboard(home=tmp_path)
    client: TestClient = _client(dashboard=dashboard)
    expect(actual=client.get(url="/mcp/metrics").status_code, expected=401)
    expect(
        actual=client.get(url="/api/mcp/stats").status_code,
        expected=401,
    )


def test_metrics_endpoint_serves_prometheus_text(tmp_path: Path) -> None:
    """A scraper with a bearer token receives the exposition format.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    dashboard: WebDashboard = _dashboard(home=tmp_path)
    client: TestClient = _client(dashboard=dashboard)
    headers: dict[str, str] = _owner(dashboard=dashboard)
    _ = client.post(
        url="/mcp",
        content=_rpc(method="ping"),
        headers=headers,
    )
    reply: Response = client.get(url="/mcp/metrics", headers=headers)
    expect(actual=reply.status_code, expected=200)
    check(
        condition="version=0.0.4" in reply.headers["content-type"],
        reason="wrong exposition content type",
    )
    check(
        condition=(
            'district_mcp_requests_total{method="ping",outcome="ok"} 1'
            in reply.text
        ),
        reason="ping not counted",
    )


def test_stats_scopes_and_session_count(tmp_path: Path) -> None:
    """Stats report sessions, read-only mode and the chosen scope.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    dashboard: WebDashboard = _dashboard(home=tmp_path)
    client: TestClient = _client(dashboard=dashboard)
    headers: dict[str, str] = _owner(dashboard=dashboard)
    _ = client.post(
        url="/mcp",
        content=_rpc(method="initialize"),
        headers=headers,
    )
    process: dict[str, object] = client.get(
        url="/api/mcp/stats",
        headers=headers,
    ).json()
    expect(actual=process["scope"], expected="process")
    expect(actual=process["sessions"], expected=1)
    expect(actual=process["read_only"], expected=False)
    shared: dict[str, object] = client.get(
        url="/api/mcp/stats?scope=all",
        headers=headers,
    ).json()
    expect(actual=shared["scope"], expected="all")
    check(
        condition=cast(typ="int", val=shared["calls"]) >= 1,
        reason="audit not summarized",
    )


def test_endpoint_is_open_when_pairing_is_off(tmp_path: Path) -> None:
    """Library use without pairing leaves the endpoint open, like the app.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    dashboard: WebDashboard = _dashboard(home=tmp_path, paired=False)
    reply: Response = _client(dashboard=dashboard).post(
        url="/mcp",
        content=_rpc(method="ping"),
        headers=Constants.json,
    )
    expect(actual=reply.status_code, expected=200)


def test_sessions_expire_when_idle_and_are_capped() -> None:
    """Idle sessions lapse and the table never exceeds its limit."""
    now: list[float] = [0.0]
    table: McpSessions = McpSessions(
        clock=lambda: now[0],
        ttl=10.0,
        limit=3,
    )
    first: str = table.open()
    now[0] = 5.0
    check(condition=table.touch(identifier=first), reason="live session")
    now[0] = 14.0
    check(condition=table.touch(identifier=first), reason="touch renews")
    now[0] = 30.0
    check(
        condition=not table.touch(identifier=first),
        reason="idle session did not expire",
    )
    expect(actual=len(table), expected=0)
    opened: list[str] = [table.open() for _ in range(5)]
    expect(actual=len(table), expected=3)
    check(
        condition=not table.touch(identifier=opened[0]),
        reason="the oldest session should have been evicted",
    )
    check(condition=table.close(identifier=opened[-1]), reason="close")
    check(condition=not table.close(identifier=opened[-1]), reason="twice")


def test_dashboard_page_is_owner_only_and_versioned(tmp_path: Path) -> None:
    """Owners get the page with versioned assets; others are refused.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    dashboard: WebDashboard = _dashboard(home=tmp_path)
    client: TestClient = _client(dashboard=dashboard)
    expect(actual=client.get(url="/mcp/dashboard").status_code, expected=401)
    auth: PairingAuth = cast(typ="PairingAuth", val=dashboard.auth)
    client.cookies.set(
        name=PairingConstants.cookie,
        value=auth.mint_viewer(session_id="abc"),
    )
    viewer: Response = client.get(
        url="/mcp/dashboard",
    )
    expect(actual=viewer.status_code, expected=403)
    client.cookies.set(
        name=PairingConstants.cookie,
        value=auth.mint(kind=PairingKind.session),
    )
    page: Response = client.get(
        url="/mcp/dashboard",
    )
    expect(actual=page.status_code, expected=200)
    check(
        condition='"/monitor-assets/js/mcp/mcp.js?v=' in page.text
        and '"/monitor-assets/css/shell.css?v=' in page.text,
        reason="assets must carry a version",
    )
    check(condition="<h1" in page.text, reason="page has no title")


def test_history_filters_and_untrusted_forwarding(tmp_path: Path) -> None:
    """History filters use socket origin rather than forwarded claims.

    Args:
        tmp_path: Isolated dashboard home.

    """
    dashboard: WebDashboard = _dashboard(home=tmp_path)
    client: TestClient = _client(dashboard=dashboard)
    headers: dict[str, str] = _owner(dashboard=dashboard)
    expect(
        actual=client.get(url="/api/mcp/history").status_code,
        expected=401,
    )
    _ = client.post(
        url="/mcp",
        content=_rpc(method="ping"),
        headers={
            **headers,
            "user-agent": "history-regression",
            "x-forwarded-for": "127.0.0.1",
        },
    )
    history: dict[str, object] = client.get(
        url="/api/mcp/history",
        headers=headers,
    ).json()
    records: list[dict[str, object]] = cast(
        typ="list[dict[str, object]]",
        val=history["calls"],
    )
    record: dict[str, object] = records[0]
    expect(actual=record["peer"], expected="testclient")
    expect(actual=record["forwarded_for"], expected="127.0.0.1")
    expect(actual=record["user_agent"], expected="history-regression")
    check(
        condition=record["origin_kind"] != "loopback",
        reason="forwarded address must not classify the origin",
    )
    filters: dict[str, str] = {
        "tool": "missing",
        "outcome": "tool_error",
        "client": "missing",
        "origin": "loopback",
        "peer": "127.0.0.1",
        "session": "missing",
        "text": "missing",
        "since": "9999-01-01T00:00:00",
    }
    key: str
    value: str
    for key, value in filters.items():
        reply: Response = client.get(
            url="/api/mcp/history",
            headers=headers,
            params={key: value},
        )
        expect(actual=reply.status_code, expected=200)
        expect(actual=reply.json()["count"], expected=0)
    found: Response = client.get(
        url="/api/mcp/history",
        headers=headers,
        params={"text": "history-regression", "limit": "1"},
    )
    expect(actual=found.json()["count"], expected=1)
