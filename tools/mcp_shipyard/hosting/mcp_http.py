# Copyright (c) 2026 Project contributors.
"""HTTP transport adapter for the Model Context Protocol."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from mcp_shipyard.hosting.models import JsonObject
    from tools.conjure.job_security import Principal


class McpHttp(Protocol):
    """JSON-RPC handler for one MCP HTTP endpoint."""

    def handle(
        self,
        *,
        body: bytes,
        principal: Principal | None,
    ) -> tuple[JsonObject | None, int]:
        """Handle one JSON-RPC request.

        Args:
            body: Raw request body.
            principal: Authenticated tenant, if any.

        Returns:
            The JSON-RPC reply and HTTP status code; ``None`` reply for
            notifications.

        """
        ...
