"""Serve any MCP application over bounded newline-delimited stdio."""

from __future__ import annotations

from json import dumps
from typing import TYPE_CHECKING

from .models import JsonObject, RpcError
from .responses import failure

if TYPE_CHECKING:
    from typing import BinaryIO

    from .server import McpServer


def serve[Identity](
    *,
    server: McpServer[Identity],
    principal: Identity,
    reader: BinaryIO,
    writer: BinaryIO,
    max_request_bytes: int = 4 * 1024 * 1024,
) -> int:
    """Serve until EOF without taking ownership of caller-provided streams.

    Args:
        server: Application-independent host.
        principal: Identity established by the launcher or parent process.
        reader: Input stream; never closed here.
        writer: Output stream; flushed after every response, never closed here.
        max_request_bytes: Hard per-message read bound.

    Returns:
        Zero after clean EOF; I/O failures propagate to the launcher.

    Raises:
        ValueError: When the read bound is not positive.

    """
    if max_request_bytes <= 0:
        msg: str = "MCP request limit must be positive"
        raise ValueError(msg)
    while line := reader.readline(max_request_bytes + 1):
        reply: JsonObject | None
        if len(line) > max_request_bytes:
            while line and not line.endswith(b"\n"):
                line = reader.readline(max_request_bytes + 1)
            reply = failure(
                identifier=None,
                error=RpcError(
                    code=-32600,
                    message="Request too large",
                ),
            )
        elif not line.strip():
            continue
        else:
            reply, _ = server.handle(body=line, principal=principal)
        if reply is not None:
            _ = writer.write(
                (dumps(obj=reply) + "\n").encode(encoding="utf-8"),
            )
            writer.flush()
    return 0
