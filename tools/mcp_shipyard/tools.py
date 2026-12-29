"""Register, authorize, invoke, and describe tools for any MCP application."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from .models import JsonObject, JsonValue, Outcome, RpcError
from .responses import tool_error, tool_ok


class ToolHandler[Identity](Protocol):
    """Implement one application tool."""

    def __call__(
        self,
        *,
        principal: Identity,
        arguments: JsonObject,
    ) -> JsonObject:
        """Execute a tool without owning protocol or monitoring mechanics.

        Args:
            principal: Authenticated application identity.
            arguments: Tool-specific request arguments.

        Returns:
            Application data to encode as MCP content.

        """
        ...


class ToolAuthorizer[Identity](Protocol):
    """Apply an application's authorization policy."""

    def __call__(self, *, principal: Identity, scope: str) -> bool:
        """Decide whether an identity may invoke a scoped tool.

        Args:
            principal: Authenticated identity.
            scope: Tool's required permission.

        Returns:
            Whether execution is authorized.

        """
        ...


@dataclass(frozen=True, slots=True, kw_only=True)
class ToolSpec:
    """Describe an application's advertised tool contract.

    Attributes:
        name: Unique tool identifier.
        description: Application-defined purpose.
        scope: Application-defined authorization scope.
        properties: JSON Schema properties.
        required: Required property names.

    """

    name: str
    description: str
    scope: str
    properties: JsonObject
    required: tuple[str, ...] = ()

    def payload(self) -> JsonObject:
        """Serialize an MCP tool descriptor.

        Returns:
            Tool metadata for ``tools/list``.

        """
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": {
                "type": "object",
                "properties": self.properties,
                "required": list(self.required),
            },
        }


class ToolRegistry[Identity]:
    """Manage tools without knowing their application or execution backend."""

    def __init__(
        self,
        *,
        authorize: ToolAuthorizer[Identity],
        errors: tuple[type[Exception], ...] = (),
    ) -> None:
        """Create an application-owned registry.

        Args:
            authorize: Explicit authorization policy; there is no allow-all
                default.
            errors: Safe application exception types returned as tool errors.
                Unexpected exceptions propagate to the transport owner.

        """
        self._authorize: ToolAuthorizer[Identity] = authorize
        self._errors: tuple[type[Exception], ...] = errors
        self._specs: dict[str, ToolSpec] = {}
        self._handlers: dict[str, ToolHandler[Identity]] = {}

    def register(
        self,
        *,
        spec: ToolSpec,
        handler: ToolHandler[Identity],
    ) -> None:
        """Register a tool and its executor before serving requests.

        Args:
            spec: Tool's public contract.
            handler: Application or pipeline adapter that executes the tool.

        Raises:
            ValueError: When the tool name is empty or already registered.

        """
        if not spec.name or spec.name in self._specs:
            msg: str = "Tool names must be non-empty and unique"
            raise ValueError(msg)
        self._specs[spec.name] = spec
        self._handlers[spec.name] = handler

    def descriptors(self) -> list[JsonValue]:
        """Describe registered tools in registration order.

        Returns:
            MCP tool descriptors.

        """
        return [spec.payload() for spec in self._specs.values()]

    def invoke(self, *, params: JsonObject, principal: Identity) -> Outcome:
        """Authorize and invoke a tool, encoding known application failures.

        Args:
            params: Tool name and argument payload.
            principal: Authenticated identity.

        Returns:
            MCP tool result and observation outcome.

        Raises:
            RpcError: When the tool is unknown or arguments are malformed.

        """
        name: JsonValue = params.get("name")
        spec: ToolSpec | None = (
            self._specs.get(name) if isinstance(name, str) else None
        )
        arguments: JsonValue = params.get("arguments", {})
        if spec is None or not isinstance(arguments, dict):
            raise RpcError(
                code=-32602,
                message="Unknown tool or malformed arguments",
            )
        if not self._authorize(principal=principal, scope=spec.scope):
            return Outcome(
                result=tool_error(text=f"Missing the {spec.scope} scope"),
                status="denied",
            )
        try:
            data: JsonObject = self._handlers[spec.name](
                principal=principal,
                arguments=arguments,
            )
        except self._errors as error:
            return Outcome(
                result=tool_error(text=str(object=error)),
                status="error",
            )
        return Outcome(result=tool_ok(data=data))
