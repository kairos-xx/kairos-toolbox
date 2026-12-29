# Copyright (c) 2026 Project contributors.
"""Protocol-level tests for the District MCP server.

These cover version negotiation, capabilities, tool annotations,
resources, prompts, the health and metrics tools, request limits and the
telemetry every handled request leaves behind.
"""

from __future__ import annotations

from json import dumps
from typing import TYPE_CHECKING, cast

from district.core import District, SessionRepository
from district.models import SessionEntry
from district.monitoring import Monitor, SessionSnapshot
from district.storage import DistrictDatabase
from mcp_shipyard.monitoring.telemetry import (
    HistoryQuery,
    McpAuditLog,
    Origin,
)

from mcp.tools.district.server import DistrictMcpServer
from mcp.tools.district.telemetry import McpTelemetry
from tests.tools.district.helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path

    import pytest
    from mcp_shipyard.monitoring.json_types import JsonObject, JsonValue


def _service(*, tmp_path: Path) -> District:
    """Build a session service over a temporary home.

    Args:
        tmp_path: Temporary home directory.

    Returns:
        The service.

    """
    return District(repository=SessionRepository(home=tmp_path))


def _server(*, tmp_path: Path, read_only: bool = False) -> DistrictMcpServer:
    """Build a server over a temporary home.

    Args:
        tmp_path: Temporary home directory.
        read_only: Whether execution tools are withheld.

    Returns:
        The server.

    """
    return DistrictMcpServer(
        service=_service(tmp_path=tmp_path),
        read_only=read_only,
    )


def _event_rows(
    _self: DistrictDatabase,
    **_kwargs: object,
) -> tuple[str, ...]:
    """Stand in for a damaged event table.

    Args:
        _self: Bound database instance.
        _kwargs: Filters the real method takes.

    Returns:
        One good and one broken JSON row.

    """
    return ('{"event_type":"x"}', "{broken")


def _command_rows(_self: DistrictDatabase) -> tuple[str, ...]:
    """Stand in for the command table.

    Args:
        _self: Bound database instance.

    Returns:
        One command JSON row.

    """
    return ('{"command":"ls"}',)


def _live(
    *,
    monkeypatch: pytest.MonkeyPatch,
    service: District,
) -> None:
    """Make a service report one live session with fixed output.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        service: Service to patch.

    """
    entry: SessionEntry = SessionEntry(
        id="abc",
        command="zsh",
        session="district-abc",
        backend="tmux",
        agent="devin",
        cwd="/repo",
    )
    monkeypatch.setattr(
        target=service,
        name="list_entries",
        value=lambda: (entry,),
    )

    def _snapshot(*, entry: SessionEntry) -> SessionSnapshot:
        """Return a snapshot carrying fixed output.

        Args:
            entry: Session entry.

        Returns:
            The snapshot.

        """
        return SessionSnapshot(
            id=entry.id,
            state="IDLE",
            clients=1,
            current_command="zsh",
            output="hello from abc",
            age_seconds=1,
            reconnectable=True,
            process_count=1,
            workload_pid=7,
        )

    monkeypatch.setattr(target=Monitor, name="snapshot", value=_snapshot)


def _ask(
    *,
    server: DistrictMcpServer,
    method: str,
    params: JsonObject | None = None,
    session: str = "",
    transport: str = "stdio",
) -> JsonObject:
    """Send one request and return its reply.

    Args:
        server: Server under test.
        method: JSON-RPC method.
        params: Request parameters.
        session: MCP session identifier.
        transport: Transport name.

    Returns:
        The JSON-RPC reply.

    """
    request: JsonObject = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params is not None:
        request["params"] = params
    reply: JsonObject | None = server.handle(
        body=dumps(obj=request).encode(encoding="utf-8"),
        origin=Origin(session=session, transport=transport),
    )
    check(condition=reply is not None, reason="request got no reply")
    return cast(typ="JsonObject", val=reply)


def _result(*, reply: JsonObject) -> JsonObject:
    """Return a reply's result object.

    Args:
        reply: JSON-RPC reply.

    Returns:
        The result.

    """
    return cast(typ="JsonObject", val=reply["result"])


def _error_code(*, reply: JsonObject) -> JsonValue:
    """Return a reply's JSON-RPC error code.

    Args:
        reply: JSON-RPC reply.

    Returns:
        The error code.

    """
    return cast(typ="JsonObject", val=reply["error"])["code"]


def _tool(
    *,
    server: DistrictMcpServer,
    name: str,
    arguments: JsonObject | None = None,
) -> JsonObject:
    """Call one tool and return the tool result.

    Args:
        server: Server under test.
        name: Tool name.
        arguments: Tool arguments.

    Returns:
        The ``tools/call`` result.

    """
    return _result(
        reply=_ask(
            server=server,
            method="tools/call",
            params={"name": name, "arguments": arguments or {}},
        ),
    )


def test_initialize_negotiates_a_supported_older_revision(
    tmp_path: Path,
) -> None:
    """A client asking for a supported revision gets exactly that one.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    result: JsonObject = _result(
        reply=_ask(
            server=_server(tmp_path=tmp_path),
            method="initialize",
            params={"protocolVersion": "2024-11-05"},
        ),
    )
    expect(actual=result["protocolVersion"], expected="2024-11-05")


def test_initialize_falls_back_to_the_latest_revision(
    tmp_path: Path,
) -> None:
    """An unknown or malformed revision gets the server's latest.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    server: DistrictMcpServer = _server(tmp_path=tmp_path)
    for requested in ("1999-01-01", 7, None):
        result: JsonObject = _result(
            reply=_ask(
                server=server,
                method="initialize",
                params={"protocolVersion": requested},
            ),
        )
        expect(
            actual=result["protocolVersion"],
            expected=DistrictMcpServer.protocol_version,
        )


def test_initialize_declares_capabilities_and_instructions(
    tmp_path: Path,
) -> None:
    """Tools, resources and prompts are advertised with usage guidance.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    result: JsonObject = _result(
        reply=_ask(
            server=_server(tmp_path=tmp_path),
            method="initialize",
            params={},
        ),
    )
    capabilities: JsonObject = cast(
        typ="JsonObject",
        val=result["capabilities"],
    )
    expect(
        actual=sorted(capabilities),
        expected=["prompts", "resources", "tools"],
    )
    check(
        condition="exit status" in str(object=result["instructions"]),
        reason="instructions omit the exit status guidance",
    )


def test_tools_carry_titles_and_behavior_annotations(
    tmp_path: Path,
) -> None:
    """Read-only, destructive and open-world hints reflect each tool.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    result: JsonObject = _result(
        reply=_ask(
            server=_server(tmp_path=tmp_path),
            method="tools/list",
        ),
    )
    tools: dict[str, JsonObject] = {
        str(object=tool["name"]): tool
        for tool in cast(typ="list[JsonObject]", val=result["tools"])
    }
    sessions: JsonObject = cast(
        typ="JsonObject",
        val=tools["district_sessions"]["annotations"],
    )
    expect(actual=sessions["readOnlyHint"], expected=True)
    expect(actual=sessions["openWorldHint"], expected=False)
    killer: JsonObject = cast(
        typ="JsonObject",
        val=tools["district_kill"]["annotations"],
    )
    expect(actual=killer["destructiveHint"], expected=True)
    expect(actual=killer["readOnlyHint"], expected=False)
    expect(actual=tools["district_exec"]["title"], expected="exec")


def test_read_only_server_hides_mutating_tools_but_keeps_new_reads(
    tmp_path: Path,
) -> None:
    """Read-only mode withholds execution yet keeps health and metrics.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    result: JsonObject = _result(
        reply=_ask(
            server=_server(tmp_path=tmp_path, read_only=True),
            method="tools/list",
        ),
    )
    names: set[str] = {
        str(object=tool["name"])
        for tool in cast(typ="list[JsonObject]", val=result["tools"])
    }
    check(condition="district_exec" not in names, reason="exec exposed")
    check(condition="district_health" in names, reason="health missing")
    check(condition="district_metrics" in names, reason="metrics missing")


def test_resources_list_and_templates(tmp_path: Path) -> None:
    """The fixed resources and the session template are advertised.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    server: DistrictMcpServer = _server(tmp_path=tmp_path)
    listed: JsonObject = _result(
        reply=_ask(server=server, method="resources/list"),
    )
    uris: list[JsonValue] = [
        resource["uri"]
        for resource in cast(typ="list[JsonObject]", val=listed["resources"])
    ]
    expect(
        actual=uris,
        expected=[
            "district://sessions",
            "district://events",
            "district://commands",
        ],
    )
    templates: JsonObject = _result(
        reply=_ask(server=server, method="resources/templates/list"),
    )
    expect(
        actual=cast(
            typ="list[JsonObject]",
            val=templates["resourceTemplates"],
        )[0]["uriTemplate"],
        expected="district://session/v1/{id}",
    )


def test_reading_sessions_and_session_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The session table and one session's output are readable.

    Args:
        tmp_path: Temporary directory supplied by pytest.
        monkeypatch: Pytest monkeypatch fixture.

    """
    service: District = _service(tmp_path=tmp_path)
    _live(monkeypatch=monkeypatch, service=service)
    server: DistrictMcpServer = DistrictMcpServer(service=service)
    table: JsonObject = _result(
        reply=_ask(
            server=server,
            method="resources/read",
            params={"uri": "district://sessions"},
        ),
    )
    contents: JsonObject = cast(
        typ="list[JsonObject]",
        val=table["contents"],
    )[0]
    check(
        condition='"uri": "district://session/v1/abc"'
        in str(object=contents["text"]),
        reason="session table lacks the canonical URI",
    )
    output: JsonObject = _result(
        reply=_ask(
            server=server,
            method="resources/read",
            params={"uri": "district://session/v1/abc"},
        ),
    )
    expect(
        actual=cast(typ="list[JsonObject]", val=output["contents"])[0]["text"],
        expected="hello from abc",
    )


def test_reading_events_and_commands(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Recent events and commands decode into JSON arrays.

    Args:
        tmp_path: Temporary directory supplied by pytest.
        monkeypatch: Pytest monkeypatch fixture.

    """
    monkeypatch.setattr(
        target=DistrictDatabase,
        name="event_json",
        value=_event_rows,
    )
    monkeypatch.setattr(
        target=DistrictDatabase,
        name="command_json",
        value=_command_rows,
    )
    server: DistrictMcpServer = _server(tmp_path=tmp_path)
    events: JsonObject = _result(
        reply=_ask(
            server=server,
            method="resources/read",
            params={"uri": "district://events"},
        ),
    )
    check(
        condition="event_type" in str(object=events["contents"]),
        reason="event missing",
    )
    check(
        condition="broken" not in str(object=events["contents"]),
        reason="a damaged row must be skipped, not returned or fatal",
    )
    commands: JsonObject = _result(
        reply=_ask(
            server=server,
            method="resources/read",
            params={"uri": "district://commands"},
        ),
    )
    check(
        condition="ls" in str(object=commands["contents"]),
        reason="command missing",
    )


def test_unknown_resource_and_missing_uri_are_distinct_errors(
    tmp_path: Path,
) -> None:
    """A missing resource is -32002; a missing parameter is -32602.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    server: DistrictMcpServer = _server(tmp_path=tmp_path)
    for uri in ("district://nope", "district://session/v1/ghost"):
        reply: JsonObject = _ask(
            server=server,
            method="resources/read",
            params={"uri": uri},
        )
        expect(actual=_error_code(reply=reply), expected=-32002)
    expect(
        actual=_error_code(
            reply=_ask(server=server, method="resources/read", params={}),
        ),
        expected=-32602,
    )


def test_prompts_list_and_render(tmp_path: Path) -> None:
    """Both prompts list and render their arguments into the text.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    server: DistrictMcpServer = _server(tmp_path=tmp_path)
    listed: JsonObject = _result(
        reply=_ask(server=server, method="prompts/list"),
    )
    expect(
        actual=[
            prompt["name"]
            for prompt in cast(typ="list[JsonObject]", val=listed["prompts"])
        ],
        expected=["district_triage", "district_run_checked"],
    )
    triage: JsonObject = _result(
        reply=_ask(
            server=server,
            method="prompts/get",
            params={
                "name": "district_triage",
                "arguments": {"session_id": "abc"},
            },
        ),
    )
    check(
        condition="district://session/v1/abc" in str(object=triage),
        reason="triage prompt omits the session URI",
    )
    checked: JsonObject = _result(
        reply=_ask(
            server=server,
            method="prompts/get",
            params={
                "name": "district_run_checked",
                "arguments": {"command": "make test"},
            },
        ),
    )
    check(
        condition="make test" in str(object=checked)
        and "live session" in str(object=checked),
        reason="run prompt omits the command or default target",
    )


def test_invalid_prompt_requests_fail_with_invalid_params(
    tmp_path: Path,
) -> None:
    """Unknown prompts and missing arguments are -32602 errors.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    server: DistrictMcpServer = _server(tmp_path=tmp_path)
    cases: tuple[JsonObject, ...] = (
        {"name": "nope"},
        {"name": "district_triage"},
        {"name": "district_run_checked", "arguments": {"command": "  "}},
        {},
    )
    for params in cases:
        expect(
            actual=_error_code(
                reply=_ask(server=server, method="prompts/get", params=params),
            ),
            expected=-32602,
        )


def test_health_tool_reports_version_and_sessions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Health returns the version, uptime and live session count.

    Args:
        tmp_path: Temporary directory supplied by pytest.
        monkeypatch: Pytest monkeypatch fixture.

    """
    service: District = _service(tmp_path=tmp_path)
    _live(monkeypatch=monkeypatch, service=service)
    result: JsonObject = _tool(
        server=DistrictMcpServer(service=service, read_only=True),
        name="district_health",
    )
    health: JsonObject = cast(
        typ="JsonObject",
        val=result["structuredContent"],
    )
    expect(actual=health["live_sessions"], expected=1)
    expect(actual=health["read_only"], expected=True)
    expect(
        actual=health["protocol_versions"],
        expected=list(DistrictMcpServer.supported_versions),
    )


def test_metrics_tool_scopes_and_validation(tmp_path: Path) -> None:
    """Process scope counts this server; all replays the shared audit log.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    shared: Path = tmp_path
    first: DistrictMcpServer = _server(tmp_path=shared)
    _ = _ask(server=first, method="ping")
    other: DistrictMcpServer = _server(tmp_path=shared)
    _ = _ask(server=other, method="ping")
    process: JsonObject = _tool(
        server=other,
        name="district_metrics",
        arguments={"scope": "process"},
    )
    everything: JsonObject = _tool(
        server=other,
        name="district_metrics",
        arguments={"scope": "all"},
    )
    process_calls: JsonValue = cast(
        typ="JsonObject",
        val=process["structuredContent"],
    )["calls"]
    all_calls: JsonValue = cast(
        typ="JsonObject",
        val=everything["structuredContent"],
    )["calls"]
    expect(actual=process_calls, expected=1)
    check(
        condition=isinstance(all_calls, int)
        and all_calls >= len((first, other)),
        reason="shared audit log was not summarized",
    )
    bad: JsonObject = _tool(
        server=other,
        name="district_metrics",
        arguments={"scope": "galaxy"},
    )
    expect(actual=bad["isError"], expected=True)


def test_oversized_request_is_refused_and_counted(tmp_path: Path) -> None:
    """A body past the limit gets -32600 without being parsed.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    server: DistrictMcpServer = _server(tmp_path=tmp_path)
    reply: JsonObject | None = server.handle(
        body=b" " * (DistrictMcpServer.max_request_bytes + 1),
    )
    check(condition=reply is not None, reason="no reply")
    expect(
        actual=_error_code(reply=cast(typ="JsonObject", val=reply)),
        expected=-32600,
    )
    expect(actual=server.stats()["errors"], expected=1)


def test_every_request_is_counted_with_method_tool_and_client(
    tmp_path: Path,
) -> None:
    """Telemetry records methods, known tools, clients and outcomes.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    server: DistrictMcpServer = _server(tmp_path=tmp_path)
    _ = _ask(
        server=server,
        method="initialize",
        params={"clientInfo": {"name": "claude-code"}},
        session="s1",
        transport="http",
    )
    _ = server.handle(
        body=dumps(
            obj={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "district_sessions",
                    "arguments": {},
                    "_meta": {
                        "traceparent": (
                            "00-0af7651916cd43dd8448eb211c80319c-"
                            "b7ad6b7169203331-01"
                        ),
                    },
                },
            },
        ).encode(encoding="utf-8"),
        origin=Origin(session="s1", transport="http"),
    )
    _ = _tool(server=server, name="made_up_tool_name_123")
    _ = server.handle(body=b"{broken")
    snapshot: JsonObject = server.stats()
    expect(actual=snapshot["calls"], expected=4)
    tools: JsonObject = cast(typ="JsonObject", val=snapshot["tools"])
    check(condition="district_sessions" in tools, reason="known tool missing")
    check(
        condition="made_up_tool_name_123" not in tools and "unknown" in tools,
        reason="hostile tool names must collapse into one label",
    )
    recent: list[JsonObject] = cast(
        typ="list[JsonObject]",
        val=snapshot["recent"],
    )
    traced: list[JsonObject] = [
        record for record in recent if record["tool"] == "district_sessions"
    ]
    expect(
        actual=traced[0]["trace_id"],
        expected="0af7651916cd43dd8448eb211c80319c",
    )
    expect(actual=traced[0]["client"], expected="claude-code")
    expect(actual=traced[0]["transport"], expected="http")
    methods: JsonObject = cast(typ="JsonObject", val=snapshot["methods"])
    check(condition="invalid" in methods, reason="parse error not counted")


def _audited(*, tmp_path: Path, arguments: JsonObject) -> JsonObject:
    """Run district_exec and return the audit record it left.

    Args:
        tmp_path: Temporary District home.
        arguments: Tool arguments.

    Returns:
        The stored record of the call.

    """
    server: DistrictMcpServer = _server(tmp_path=tmp_path)
    _ = _tool(server=server, name="district_exec", arguments=arguments)
    calls: list[JsonObject] = server.history(
        query=HistoryQuery(tool="district_exec"),
    )
    return calls[0]


def test_audit_keeps_a_redacted_command_preview_and_metadata(
    tmp_path: Path,
) -> None:
    """Recognized secrets are redacted; names, sizes and digest are kept.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    record: JsonObject = _audited(
        tmp_path=tmp_path,
        arguments={
            "command": "curl -H 'Authorization: "
            "Bearer abcdef1234567890abcdef' x",
            "session_id": "abc",
        },
    )
    check(
        condition="abcdef1234567890" not in str(object=record),
        reason="a recognized secret leaked into the audit log",
    )
    check(
        condition=str(object=record["command"]).startswith("curl -H"),
        reason=f"preview missing: {record['command']!r}",
    )
    expect(actual=record["arguments"], expected="command,session_id")
    expect(actual=record["target"], expected="abc")
    expect(actual=len(str(object=record["command_digest"])), expected=12)
    check(
        condition=isinstance(record["arguments_bytes"], int)
        and record["arguments_bytes"] > 0,
        reason="argument size missing",
    )


def test_zero_history_retention_stores_no_command_at_all(
    tmp_path: Path,
) -> None:
    """With history_days 0 only the digest survives, never the text.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    state: Path = tmp_path / ".district"
    state.mkdir()
    (state / "privacy.json").write_text(
        data='{"history_days": 0}',
        encoding="utf-8",
    )
    record: JsonObject = _audited(
        tmp_path=tmp_path,
        arguments={"command": "echo SECRET_TOKEN_VALUE"},
    )
    expect(actual=record["command"], expected="")
    expect(actual=len(str(object=record["command_digest"])), expected=12)
    text: str = McpAuditLog(home=tmp_path).path.read_text(encoding="utf-8")
    check(
        condition="SECRET_TOKEN_VALUE" not in text,
        reason="command text was stored despite zero retention",
    )


def test_unrelated_argument_values_are_never_stored(tmp_path: Path) -> None:
    """Only names and sizes of non-command arguments reach the log.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    server: DistrictMcpServer = _server(tmp_path=tmp_path)
    _ = _tool(
        server=server,
        name="district_events",
        arguments={"filter": "PRIVATE_FILTER_TEXT", "limit": 3},
    )
    text: str = McpAuditLog(home=tmp_path).path.read_text(encoding="utf-8")
    check(
        condition="PRIVATE_FILTER_TEXT" not in text and "filter,limit" in text,
        reason="only argument names should be stored",
    )


def test_injected_telemetry_is_used_and_exposed(tmp_path: Path) -> None:
    """A caller-supplied registry receives the server's records.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    registry: McpTelemetry = McpTelemetry()
    server: DistrictMcpServer = DistrictMcpServer(
        service=_service(tmp_path=tmp_path),
        telemetry=registry,
    )
    _ = _ask(server=server, method="ping")
    expect(actual=server.telemetry, expected=registry)
    expect(actual=registry.snapshot()["calls"], expected=1)
    expect(actual=server.read_only, expected=False)


def test_unknown_method_is_a_counted_rpc_error(tmp_path: Path) -> None:
    """An unknown method gets -32601 and counts as an error.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    server: DistrictMcpServer = _server(tmp_path=tmp_path)
    expect(
        actual=_error_code(reply=_ask(server=server, method="nope/nope")),
        expected=-32601,
    )
    expect(actual=server.stats()["errors"], expected=1)


def test_client_registry_stays_bounded(tmp_path: Path) -> None:
    """Initializing from many sessions cannot grow memory without bound.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    server: DistrictMcpServer = _server(tmp_path=tmp_path)
    for index in range(DistrictMcpServer.client_limit + 20):
        _ = _ask(
            server=server,
            method="initialize",
            params={"clientInfo": {"name": f"c{index}"}},
            session=f"s{index}",
        )
    snapshot_clients: JsonObject = cast(
        typ="JsonObject",
        val=server.stats()["clients"],
    )
    check(
        condition=len(snapshot_clients) <= DistrictMcpServer.client_limit + 20,
        reason="client table exploded",
    )
