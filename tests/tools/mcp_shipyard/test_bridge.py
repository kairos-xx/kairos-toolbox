"""Verify bounded bridge transport and credential isolation over loopback."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib import import_module
from io import BytesIO, StringIO, TextIOWrapper
from json import dumps, loads
from threading import Thread
from typing import TYPE_CHECKING, ClassVar, override
from unittest.mock import MagicMock

import pytest
from mcp_shipyard.bridge import Constants, HttpBridge

from tests.tools.stationer.helpers import expect

if TYPE_CHECKING:
    from collections.abc import Iterator
    from types import ModuleType

    from mcp_shipyard.models import JsonObject


class Endpoint(BaseHTTPRequestHandler):
    """Record requests and provide controlled native MCP responses.

    Attributes:
        requests: Headers captured from each controlled request.

    """

    requests: ClassVar[list[dict[str, str]]] = []

    def __getattr__(self, name: str) -> object:
        """Resolve the native HTTP dispatch name to its Python handler.

        Args:
            name: Missing native handler attribute.

        Returns:
            The POST handler, or the inherited attribute for other names.

        Raises:
            AttributeError: When inherited lookup cannot resolve the name.

        """
        if name == "do_POST":
            return self.do_post
        return getattr(super(), name)

    def do_post(self) -> None:
        """Return JSON, SSE, notification or redirect fixtures."""
        self.requests.append(dict(self.headers.items()))
        size: int = int(self.headers.get("Content-Length", "0"))
        payload: dict[str, str | int] = loads(s=self.rfile.read(size))
        if self.path == "/redirect":
            self.send_response(code=302)
            self.send_header(keyword="Location", value="/stolen")
            self.end_headers()
            return
        if "id" not in payload:
            self.send_response(code=202)
            self.end_headers()
            return
        response: bytes = dumps(
            obj={
                "jsonrpc": "2.0",
                "id": payload["id"],
                "result": {"protocolVersion": "2025-03-26"},
            },
        ).encode()
        if self.path == "/array":
            response = b"[]"
        elif self.path == "/invalid":
            response = b"{"
        elif self.path == "/wrong-id":
            response = b'{"id":99}'
        elif self.path == "/bad-version":
            response = b'{"id":1,"result":{"protocolVersion":"bad"}}'
        elif self.path == "/empty":
            self.send_response(code=204)
            self.end_headers()
            return
        self.send_response(code=200)
        self.send_header(
            keyword="Mcp-Session-Id",
            value="bad session"
            if self.path == "/bad-session"
            else "session-1",
        )
        self.send_header(
            keyword="Content-Type",
            value="text/event-stream"
            if self.path == "/sse"
            else "application/json",
        )
        self.end_headers()
        _ = self.wfile.write(
            b"data: " + response + b"\n\n"
            if self.path == "/sse"
            else response,
        )

    @override
    def log_message(self, format: str, *args: str | int) -> None:
        """Keep controlled fixture data outside stderr.

        Args:
            format: Unused native log pattern.
            args: Unused native log values.

        """
        del format, args


@pytest.fixture
def endpoint() -> Iterator[str]:
    """Own a local HTTP server with bounded shutdown.

    Yields:
        Ephemeral loopback URL.

    """
    Endpoint.requests = []
    server: HTTPServer = HTTPServer(
        server_address=("127.0.0.1", 0),
        RequestHandlerClass=Endpoint,
    )
    worker: Thread = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


@pytest.mark.parametrize("path", ["/json", "/sse"])
def test_bridge_sessions(
    endpoint: str,
    path: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep sessions and bearer credentials on their selected destination.

    Args:
        endpoint: Controlled loopback service.
        path: JSON or SSE fixture.
        monkeypatch: Temporary token environment.

    """
    variable: str = "SHIPYARD_TEST_TOKEN"
    monkeypatch.setenv(name=variable, value="fixture-secret")
    bridge: HttpBridge = HttpBridge(
        url=endpoint + path,
        token_env=variable,
    )
    result: JsonObject | None = bridge.call(
        body=b'{"id":1,"method":"initialize"}',
    )
    expect(actual=result["id"] if result else None, expected=1)
    expect(
        actual=bridge.call(body=b'{"method":"notifications/initialized"}'),
        expected=None,
    )
    expect(
        actual=Endpoint.requests[-1]["Mcp-Session-Id"],
        expected="session-1",
    )
    expect(
        actual=Endpoint.requests[-1]["Authorization"],
        expected="Bearer fixture-secret",
    )
    expect(
        actual=Endpoint.requests[-1]["MCP-Protocol-Version"],
        expected="2025-03-26",
    )


def test_bridge_refuses_redirect(endpoint: str) -> None:
    """Refuse redirects before any second destination receives a request.

    Args:
        endpoint: Controlled loopback service.

    """
    with pytest.raises(expected_exception=OSError, match="rejected"):
        _ = HttpBridge(url=endpoint + "/redirect").call(body=b'{"id":1}')
    expect(actual=len(Endpoint.requests), expected=1)


@pytest.mark.parametrize("timeout", [0, -1, float("inf"), float("nan")])
def test_bridge_deadline(timeout: float) -> None:
    """Reject invalid deadlines before creating transport resources.

    Args:
        timeout: Invalid network timeout.

    """
    with pytest.raises(expected_exception=ValueError, match="finite"):
        _ = HttpBridge(url="http://127.0.0.1/mcp", timeout=timeout)


def test_bridge_input_limits() -> None:
    """Reject malformed, nonobject and oversized frames before networking."""
    bridge: HttpBridge = HttpBridge(url="http://127.0.0.1/mcp")
    with pytest.raises(expected_exception=TypeError):
        _ = bridge.call(body=b"[]")
    with pytest.raises(expected_exception=ValueError, match="byte limit"):
        _ = bridge.call(body=b"x" * (Constants.bytes_limit + 1))
    with pytest.raises(expected_exception=ValueError, match="property name"):
        _ = bridge.call(body=b"{")


def test_handler_inherited_lookup() -> None:
    """Preserve inherited data attributes and native missing-name behavior."""
    handler: Endpoint = object.__new__(Endpoint)
    expect(
        actual=handler.__getattr__(name="server_version"),
        expected=BaseHTTPRequestHandler.server_version,
    )
    expect(
        actual=handler.__getattr__(name="do_POST"),
        expected=handler.do_post,
    )
    with pytest.raises(expected_exception=AttributeError, match="absent"):
        _ = handler.__getattr__(name="absent")


@pytest.mark.parametrize(
    "path",
    [
        "/array",
        "/invalid",
        "/wrong-id",
        "/empty",
        "/bad-version",
        "/bad-session",
    ],
)
def test_bridge_invalid_remote(endpoint: str, path: str) -> None:
    """Reject malformed remote headers, identifiers and protocol objects.

    Args:
        endpoint: Controlled loopback service.
        path: Invalid remote response fixture.

    """
    with pytest.raises(
        expected_exception=ValueError,
        match=r"object|property|identifier|response|version|session",
    ):
        _ = HttpBridge(url=endpoint + path).call(
            body=b'{"id":1,"method":"initialize"}',
        )


@pytest.mark.parametrize(
    "body",
    [b'{"id":42}\n', b'{"method":"notification"}\n', b"{\n"],
)
def test_bridge_failure_correlation(
    body: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Preserve request IDs and avoid unsolicited notification responses.

    Args:
        body: Native client frame.
        monkeypatch: Owned native streams and failed transport boundary.

    """
    module: ModuleType = import_module(name="mcp_shipyard.bridge")
    runtime: ModuleType = import_module(name="sys")
    output: StringIO = StringIO()
    reader: TextIOWrapper = TextIOWrapper(buffer=BytesIO(initial_bytes=body))
    bridge: MagicMock = MagicMock()
    bridge.call.side_effect = OSError("private transport detail")
    monkeypatch.setattr(
        target=module,
        name="HttpBridge",
        value=MagicMock(return_value=bridge),
    )
    monkeypatch.setattr(target=module, name="stdin", value=reader)
    monkeypatch.setattr(target=module, name="stdout", value=output)
    monkeypatch.setattr(
        target=runtime,
        name="argv",
        value=["bridge", "--url", "http://127.0.0.1/mcp"],
    )
    expect(actual=module.main(), expected=0)
    if b"notification" in body:
        expect(actual=output.getvalue(), expected="")
    else:
        reply: JsonObject = loads(s=output.getvalue())
        expect(actual=reply["id"], expected=42 if b"42" in body else None)
        expect(actual="private" in output.getvalue(), expected=False)
