"""Select District's existing metric namespace over shared MCP telemetry."""

from typing import ClassVar

from mcp_shipyard.monitoring.telemetry import McpTelemetry as SharedTelemetry


class McpTelemetry(SharedTelemetry):
    """Preserve District's public metric names without another registry.

    Attributes:
        namespace: Existing District Prometheus metric namespace.

    """

    namespace: ClassVar[str] = "district_mcp"
