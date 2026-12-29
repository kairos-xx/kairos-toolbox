"""Host any MCP tool application using injected handlers and observers."""

from __future__ import annotations

from dataclasses import dataclass
from json import dumps
from time import monotonic, thread_time
from typing import TYPE_CHECKING, Protocol

from .models import JsonObject, JsonValue, Outcome, RpcError, ServerIdentity
from .payloads import decode
from .responses import failure

if TYPE_CHECKING:
    from collections.abc import Callable


@dataclass(frozen=True, slots=True, kw_only=True)
class RequestEvent[Identity]:
    """Provide an application-owned observation hook after dispatch.

    Parameters are transient and are not persisted by this framework.
    Observers must apply their own privacy policy before writing anything.

    Attributes:
        principal: Identity supplied by the authentication adapter.
        method: Requested JSON-RPC method.
        params: Transient parameters for application-specific attribution.
        status: Application outcome.
        started: Monotonic dispatch start time.
        server: Application being monitored.
        request_id: JSON-RPC request identifier.
        request_bytes: Encoded request size.
        response_bytes: Encoded JSON-RPC response size.
        cpu_seconds: Serving-thread CPU consumed by dispatch.
        protocol_code: Protocol failure code, or zero for application outcomes.

    """

    principal: Identity
    method: str
    params: JsonValue
    status: str
    started: float
    server: ServerIdentity
    request_id: JsonValue = None
    request_bytes: int = 0
    response_bytes: int = 0
    cpu_seconds: float = 0.0
    protocol_code: int = 0


class ToolCall[Identity](Protocol):
    """Implement tool execution without owning protocol mechanics."""

    def __call__(
        self,
        *,
        params: JsonObject,
        principal: Identity,
    ) -> Outcome:
        """Dispatch an authenticated tool call.

        Args:
            params: MCP tool name and arguments.
            principal: Application-authenticated identity.

        Returns:
            MCP content and its observation status.

        """
        ...


class McpServer[Identity]:
    """Own envelopes, negotiation, discovery, responses, and observation."""

    def __init__(
        self,
        *,
        identity: ServerIdentity,
        tools: Callable[[], list[JsonValue]],
        call: ToolCall[Identity],
        observe: Callable[[RequestEvent[Identity]], None] | None = None,
    ) -> None:
        """Compose a host without importing any application or monitor.

        Args:
            identity: Application identity and protocol versions.
            tools: Current tool descriptors.
            call: Application-specific execution and authorization.
            observe: Optional observation adapter, such as District.

        """
        self._identity: ServerIdentity = identity
        self._tools: Callable[[], list[JsonValue]] = tools
        self._call: ToolCall[Identity] = call
        self._observe: Callable[[RequestEvent[Identity]], None] | None
        self._observe = observe

    def handle(
        self,
        *,
        body: bytes,
        principal: Identity | None,
    ) -> tuple[JsonObject | None, int]:
        """Handle one MCP request using the supplied application identity.

        Args:
            body: Raw JSON-RPC request.
            principal: Authenticated identity, or null for an anonymous call.

        Returns:
            Response and transport status. Notifications produce no body.

        """
        started: float = monotonic()
        cpu_started: float = thread_time()
        try:
            message: JsonObject = decode(body=body)
        except RpcError as error:
            return failure(identifier=None, error=error), 400
        identifier: JsonValue = message.get("id")
        if "id" not in message:
            return None, 202
        if principal is None:
            return failure(
                identifier=identifier,
                error=RpcError(
                    code=-32001,
                    message=self._identity.authentication_error,
                ),
            ), 401
        method: str = str(object=message["method"])
        params: JsonValue = message.get("params", {})
        try:
            outcome: Outcome = self._dispatch(
                method=method,
                params=params,
                principal=principal,
            )
        except RpcError as error:
            rejected: JsonObject = failure(identifier=identifier, error=error)
            self._notify(
                event=RequestEvent(
                    principal=principal,
                    method=method,
                    params=params,
                    status="error",
                    started=started,
                    server=self._identity,
                    request_id=identifier,
                    request_bytes=len(body),
                    response_bytes=len(dumps(obj=rejected).encode()),
                    cpu_seconds=thread_time() - cpu_started,
                    protocol_code=error.code,
                ),
            )
            return rejected, 200
        reply: JsonObject = {
            "jsonrpc": "2.0",
            "id": identifier,
            "result": outcome.result,
        }
        self._notify(
            event=RequestEvent(
                principal=principal,
                method=method,
                params=params,
                status=outcome.status,
                started=started,
                server=self._identity,
                request_id=identifier,
                request_bytes=len(body),
                response_bytes=len(dumps(obj=reply).encode()),
                cpu_seconds=thread_time() - cpu_started,
            ),
        )
        return (
            reply,
            200,
        )

    def _dispatch(
        self,
        *,
        method: str,
        params: JsonValue,
        principal: Identity,
    ) -> Outcome:
        """Dispatch protocol methods while delegating tool behavior.

        Args:
            method: JSON-RPC method.
            params: Request parameters.
            principal: Authenticated application identity.

        Returns:
            MCP result and observation status.

        Raises:
            RpcError: When the method or its parameters are invalid.

        """
        if not isinstance(params, dict):
            raise RpcError(code=-32602, message="params must be an object")
        if method == "initialize":
            requested: JsonValue = params.get("protocolVersion")
            version: str = (
                requested
                if isinstance(requested, str)
                and requested in self._identity.protocols
                else self._identity.protocols[0]
            )
            return Outcome(
                result={
                    "protocolVersion": version,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {
                        "name": self._identity.name,
                        "version": self._identity.version,
                    },
                    "instructions": self._identity.instructions,
                },
            )
        if method == "ping":
            return Outcome(result={})
        if method == "tools/list":
            return Outcome(result={"tools": self._tools()})
        if method == "tools/call":
            return self._call(params=params, principal=principal)
        raise RpcError(code=-32601, message=f"Unknown method: {method}")

    def _notify(self, *, event: RequestEvent[Identity]) -> None:
        """Deliver an event only to the explicitly configured observer.

        Args:
            event: Completed application request.

        """
        if self._observe is not None:
            self._observe(event)
