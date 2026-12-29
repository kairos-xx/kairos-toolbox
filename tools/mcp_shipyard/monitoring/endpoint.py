"""Server-independent contracts for District's MCP hosting surfaces.

An application implements JSON-RPC handling and supplies its own tool set.
District's HTTP transport depends only on this contract, never on a concrete
application, its tool names, its execution engine, or its authorization model.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from mcp_shipyard.monitoring.json_types import JsonObject
    from mcp_shipyard.monitoring.telemetry import (
        HistoryQuery,
        McpTelemetry,
        Origin,
    )


class McpEndpoint(Protocol):
    """Describe a monitored MCP application independently of its tools."""

    @property
    def read_only(self) -> bool:
        """Describe the application-enforced execution profile.

        Returns:
            Whether the application withholds mutating capabilities.

        """
        ...

    @property
    def telemetry(self) -> McpTelemetry:
        """Return the application's shared call registry.

        Returns:
            Counters and bounded audit-log writer.

        """
        ...

    def protocol_versions(self) -> tuple[str, ...]:
        """Describe supported protocol revisions.

        Returns:
            MCP revision identifiers, preferred first.

        """
        ...

    def request_limit(self) -> int:
        """Describe the request size boundary.

        Returns:
            Maximum accepted bytes.

        """
        ...

    def handle(
        self,
        *,
        body: bytes,
        origin: Origin | None = None,
    ) -> JsonObject | None:
        """Handle one request using the application's own dispatch rules.

        Args:
            body: Raw JSON-RPC message.
            origin: Trusted transport metadata, excluding forwarded claims.

        Returns:
            JSON-RPC reply, or no reply for a notification.

        """
        ...

    def stats(self, *, scope: str, recent: int) -> JsonObject:
        """Read statistics without knowing the application's tools.

        Args:
            scope: Current server or shared audit scope.
            recent: Maximum recent rows.

        Returns:
            Application-neutral call statistics.

        """
        ...

    def history(
        self,
        *,
        query: HistoryQuery,
        scope: str = "all",
    ) -> list[JsonObject]:
        """Query the application's call evidence.

        Args:
            query: Shared history filters.
            scope: Current server or shared audit scope.

        Returns:
            Matching call records, newest first.

        """
        ...
