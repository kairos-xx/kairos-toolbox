"""Create a small MCP application with no Exactus or District dependency."""

from mcp_shipyard.models import JsonObject, ServerIdentity
from mcp_shipyard.server import McpServer
from mcp_shipyard.tools import ToolRegistry, ToolSpec


def allowed(*, principal: str, scope: str) -> bool:
    """Authorize only the example identity's echo capability.

    Args:
        principal: Identity established by the trusted parent launcher.
        scope: Requested tool capability.

    Returns:
        Whether the echo request is authorized.

    """
    return principal == "example-user" and scope == "echo:call"


def echo(*, principal: str, arguments: JsonObject) -> JsonObject:
    """Return an example value without executing any code.

    Args:
        principal: Authorized example identity.
        arguments: Example payload.

    Returns:
        The supplied value and established identity.

    """
    return {"value": arguments.get("value"), "principal": principal}


def create() -> McpServer[str]:
    """Compose the standalone example application.

    Returns:
        Application-independent host with one explicitly authorized tool.

    """
    tools: ToolRegistry[str] = ToolRegistry(authorize=allowed)
    tools.register(
        spec=ToolSpec(
            name="echo",
            description="Return a sample value",
            scope="echo:call",
            properties={"value": {"type": "string"}},
        ),
        handler=echo,
    )
    return McpServer(
        identity=ServerIdentity(name="example-echo", version="1.0"),
        tools=tools.descriptors,
        call=tools.invoke,
    )
