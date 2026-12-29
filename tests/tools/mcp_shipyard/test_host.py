"""Exercise a standalone application through the shared MCP host."""

from io import BytesIO
from json import dumps, loads

import pytest
from mcp_shipyard.models import JsonObject, JsonValue, RpcError, ServerIdentity
from mcp_shipyard.payloads import decode
from mcp_shipyard.pipelines import PipelineRequest, PipelineTool
from mcp_shipyard.server import McpServer, RequestEvent
from mcp_shipyard.stdio import serve
from mcp_shipyard.tools import ToolRegistry, ToolSpec

from tests.tools.stationer.helpers import check, expect


class CatalogPipeline:
    """Stand in for a separately owned pipeline engine."""

    @staticmethod
    def execute(*, request: PipelineRequest[str]) -> JsonObject:
        """Return application data unrelated to linting or terminals.

        Args:
            request: Authorized catalog pipeline request.

        Returns:
            Catalog result with its pipeline identity.

        """
        return {
            "catalog": request.payload.get("catalog"),
            "pipeline": request.pipeline,
            "owner": request.principal,
        }


def allowed(*, principal: str, scope: str) -> bool:
    """Apply the sample application's own access model.

    Args:
        principal: Sample identity.
        scope: Required capability.

    Returns:
        Whether catalog access is allowed.

    """
    return principal == "catalog-reader" and scope == "catalog:read"


def host(*, events: list[RequestEvent[str]]) -> McpServer[str]:
    """Compose an unrelated application without importing an MCP consumer.

    Args:
        events: In-memory observation sink.

    Returns:
        Ready catalog MCP host.

    """
    registry: ToolRegistry[str] = ToolRegistry(authorize=allowed)
    registry.register(
        spec=ToolSpec(
            name="catalog_lookup",
            description="Read a catalog",
            scope="catalog:read",
            properties={"catalog": {"type": "string"}},
        ),
        handler=PipelineTool(
            pipeline="catalog-index",
            executor=CatalogPipeline(),
        ),
    )
    return McpServer(
        identity=ServerIdentity(name="catalog-mcp", version="2.0"),
        tools=registry.descriptors,
        call=registry.invoke,
        observe=events.append,
    )


def test_independent_tools_pipeline_and_observation() -> None:
    """An arbitrary tool set can use the host and an external pipeline."""
    events: list[RequestEvent[str]] = []
    server: McpServer[str] = host(events=events)
    body: bytes = dumps(
        obj={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "catalog_lookup",
                "arguments": {"catalog": "a"},
            },
        },
    ).encode()
    reply, status = server.handle(body=body, principal="catalog-reader")
    expect(actual=status, expected=200)
    check(condition=reply is not None, reason="missing tool response")
    expect(actual=events[0].method, expected="tools/call")
    check(
        condition='"catalog-index"' in dumps(obj=reply),
        reason="pipeline adapter was not invoked",
    )
    refused, _ = server.handle(body=body, principal="stranger")
    check(
        condition='"isError": true' in dumps(obj=refused),
        reason="unauthorized tool executed",
    )
    expect(actual=events[-1].status, expected="denied")


@pytest.mark.parametrize("body", [b"{", b"[]", b"{}", b"null"])
def test_malformed_payloads_are_protocol_failures(body: bytes) -> None:
    """Malformed messages never reach an application tool.

    Args:
        body: Hostile request body.

    """
    with pytest.raises(expected_exception=RpcError):
        _ = decode(body=body)


def test_negotiation_notifications_and_stdio() -> None:
    """Preserve protocol identity and transport framing independently."""
    events: list[RequestEvent[str]] = []
    server: McpServer[str] = host(events=events)
    reader: BytesIO = BytesIO(
        initial_bytes=(
            b'\n{"jsonrpc":"2.0","method":"notifications/initialized"}\n'
            b'{"jsonrpc":"2.0","id":1,"method":"initialize"}\n'
            b'{"jsonrpc":"2.0","id":2,"method":"tools/list"}\n'
        ),
    )
    writer: BytesIO = BytesIO()
    expect(
        actual=serve(
            server=server,
            principal="catalog-reader",
            reader=reader,
            writer=writer,
        ),
        expected=0,
    )
    replies: list[JsonValue] = [
        loads(s=line) for line in writer.getvalue().splitlines()
    ]
    expect(actual=len(replies), expected=2)
    check(
        condition="catalog-mcp" in dumps(obj=replies[0]),
        reason="server identity was hard-coded",
    )
    check(
        condition="catalog_lookup" in dumps(obj=replies[1]),
        reason="tool discovery was application-specific",
    )
    expect(actual=reader.closed, expected=False)
    expect(actual=writer.closed, expected=False)


@pytest.mark.parametrize(
    ("method", "params"),
    [
        ("unknown", {}),
        ("ping", []),
        ("tools/call", {"name": "missing"}),
    ],
)
def test_protocol_errors_are_observed(
    method: str,
    params: JsonValue,
) -> None:
    """Unknown methods and malformed tool calls never execute pipelines.

    Args:
        method: Invalid method or call.
        params: Malformed or unknown parameters.

    """
    events: list[RequestEvent[str]] = []
    server: McpServer[str] = host(events=events)
    reply, status = server.handle(
        body=dumps(
            obj={
                "jsonrpc": "2.0",
                "id": 1,
                "method": method,
                "params": params,
            },
        ).encode(),
        principal="catalog-reader",
    )
    expect(actual=status, expected=200)
    check(condition='"error"' in dumps(obj=reply), reason="missing RPC error")
    expect(actual=events[0].status, expected="error")


def test_rejected_identity_bad_json_and_ping() -> None:
    """Handle unauthorized and malformed requests before application code."""
    server: McpServer[str] = host(events=[])
    _, status = server.handle(body=b"{", principal="catalog-reader")
    expect(actual=status, expected=400)
    ping: bytes = b'{"jsonrpc":"2.0","id":1,"method":"ping"}'
    _, status = server.handle(body=ping, principal=None)
    expect(actual=status, expected=401)
    reply, status = server.handle(body=ping, principal="catalog-reader")
    expect(actual=status, expected=200)
    check(condition='"result": {}' in dumps(obj=reply), reason="ping failed")
    with pytest.raises(expected_exception=ValueError, match="identity"):
        _ = ServerIdentity(name="", version="1")


def test_stdio_bounds_drain_one_message_and_recover() -> None:
    """An oversized frame cannot turn its remainder into another request."""
    server: McpServer[str] = host(events=[])
    reader: BytesIO = BytesIO(
        initial_bytes=(
            b"x" * 256 + b'\n{"jsonrpc":"2.0","id":1,"method":"ping"}\n'
        ),
    )
    writer: BytesIO = BytesIO()
    _ = serve(
        server=server,
        principal="catalog-reader",
        reader=reader,
        writer=writer,
        max_request_bytes=64,
    )
    expect(actual=len(writer.getvalue().splitlines()), expected=2)
    with pytest.raises(expected_exception=ValueError, match="positive"):
        _ = serve(
            server=server,
            principal="catalog-reader",
            reader=reader,
            writer=writer,
            max_request_bytes=0,
        )


def test_duplicate_registration_and_safe_application_errors() -> None:
    """Registration rejects collisions and encodes only declared errors."""
    registry: ToolRegistry[str] = ToolRegistry(
        authorize=allowed,
        errors=(ValueError,),
    )

    def fail(*, principal: str, arguments: JsonObject) -> JsonObject:
        """Inject one explicitly safe application failure.

        Args:
            principal: Authorized sample identity.
            arguments: Tool arguments.

        Returns:
            No result; raises the application failure.

        Raises:
            ValueError: Always, to exercise tool-error encoding.

        """
        del principal, arguments
        msg: str = "Catalog is unavailable"
        raise ValueError(msg)

    spec: ToolSpec = ToolSpec(
        name="broken",
        description="Fail safely",
        scope="catalog:read",
        properties={},
    )
    registry.register(spec=spec, handler=fail)
    with pytest.raises(expected_exception=ValueError, match="unique"):
        registry.register(spec=spec, handler=fail)
    expect(
        actual=registry.invoke(
            params={"name": "broken"},
            principal="catalog-reader",
        ).status,
        expected="error",
    )
