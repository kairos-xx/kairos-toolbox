"""Decode MCP payloads without application, transport, or UI dependencies."""

from json import JSONDecodeError, loads

from .models import JsonObject, JsonValue, RpcError


def decode(*, body: bytes) -> JsonObject:
    """Validate one JSON-RPC request envelope.

    Args:
        body: Encoded request payload.

    Returns:
        A validated JSON object; parameter schemas remain application-owned.

    Raises:
        RpcError: When JSON or the request envelope is malformed.

    """
    try:
        message: JsonValue = loads(s=body)
    except (JSONDecodeError, UnicodeDecodeError) as error:
        raise RpcError(code=-32700, message="Parse error") from error
    identifier: JsonValue = (
        message.get("id") if isinstance(message, dict) else None
    )
    valid_identifier: bool = identifier is None or (
        isinstance(identifier, str | int) and not isinstance(identifier, bool)
    )
    if (
        not isinstance(message, dict)
        or message.get("jsonrpc") != "2.0"
        or not isinstance(message.get("method"), str)
        or not valid_identifier
    ):
        raise RpcError(code=-32600, message="Invalid request")
    return message
