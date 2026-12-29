"""Build MCP responses independently of any tool implementation."""

from json import dumps

from .models import JsonObject, JsonValue, RpcError


def failure(*, identifier: JsonValue, error: RpcError) -> JsonObject:
    """Encode a protocol error response.

    Args:
        identifier: Request identifier, or null when unknown.
        error: Protocol failure.

    Returns:
        JSON-RPC error envelope.

    """
    return {
        "jsonrpc": "2.0",
        "id": identifier,
        "error": {"code": error.code, "message": error.message},
    }


def tool_ok(*, data: JsonObject) -> JsonObject:
    """Encode a successful structured tool response.

    Args:
        data: Application result.

    Returns:
        Text and structured MCP tool content.

    """
    return {
        "content": [{"type": "text", "text": dumps(obj=data)}],
        "structuredContent": data,
        "isError": False,
    }


def tool_error(*, text: str) -> JsonObject:
    """Encode an application failure without changing the RPC envelope.

    Args:
        text: Safe error explanation supplied by the application.

    Returns:
        MCP error tool content.

    """
    return {"content": [{"type": "text", "text": text}], "isError": True}
