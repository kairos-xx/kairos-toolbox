"""Observe any shared MCP host without importing its application."""

from __future__ import annotations

from json import dumps
from os import getpid, getppid
from time import monotonic
from typing import TYPE_CHECKING

from mcp_shipyard.monitoring.telemetry import (
    CallRecord,
    HistoryQuery,
    McpAuditLog,
    McpTelemetry,
)
from mcp_shipyard.monitoring.telemetry import Constants as TelemetryConstants

if TYPE_CHECKING:
    from pathlib import Path

    from mcp_shipyard.models import JsonObject, JsonValue
    from mcp_shipyard.server import RequestEvent


class McpObserver[Identity]:
    """Adapt server-independent dispatch events into District monitoring."""

    def __init__(self, *, home: Path, transport: str) -> None:
        """Create an explicitly owned, application-neutral audit sink.

        Args:
            home: Operator-selected monitoring data root.
            transport: Actual transport supplied by the composition root.

        """
        self._audit: McpAuditLog = McpAuditLog(home=home)
        self._telemetry: McpTelemetry = McpTelemetry(audit=self._audit)
        self._transport: str = transport

    @property
    def telemetry(self) -> McpTelemetry:
        """Expose the bounded call registry.

        Returns:
            Counters, resource measurements and recent events.

        """
        return self._telemetry

    def stats(self, *, scope: str = "process", recent: int = 50) -> JsonObject:
        """Read current counters or replay shared application history.

        Args:
            scope: ``process`` for this observer, ``all`` for the shared log.
            recent: Maximum recent records to include.

        Returns:
            Application-neutral monitoring snapshot.

        """
        source: McpTelemetry = (
            McpTelemetry.replay(records=self._audit.tail(limit=5000))
            if scope == "all"
            else self._telemetry
        )
        return source.snapshot(recent=recent)

    def history(
        self,
        *,
        query: HistoryQuery,
        scope: str = "all",
    ) -> list[JsonObject]:
        """Search calls independently of the application's tool set.

        Args:
            query: Generic call filters.
            scope: Current observer or shared log.

        Returns:
            Newest matching metadata records.

        """
        source: McpTelemetry = (
            McpTelemetry.replay(records=self._audit.tail(limit=5000))
            if scope == "all"
            else self._telemetry
        )
        return source.history(query=query)

    def __call__(self, event: RequestEvent[Identity]) -> None:
        """Record metadata while discarding payload values and responses.

        Args:
            event: Completed request from any MCP application.

        """
        params: JsonValue = event.params
        name: JsonValue = (
            params.get("name") if isinstance(params, dict) else ""
        )
        arguments: JsonValue = (
            params.get("arguments") if isinstance(params, dict) else None
        )
        outcome: str = (
            "rpc_error"
            if event.protocol_code
            else "ok"
            if event.status == "ok"
            else "tool_error"
        )
        self._telemetry.record(
            record=CallRecord(
                timestamp=self._telemetry.stamp(),
                transport=self._transport,
                method=event.method,
                tool=name if isinstance(name, str) else "",
                outcome=outcome,
                code=event.protocol_code,
                seconds=max(0.0, monotonic() - event.started),
                request_bytes=event.request_bytes,
                response_bytes=event.response_bytes,
                trace_id="",
                client="",
                session="",
                request_id=str(object=event.request_id),
                arguments=",".join(sorted(arguments))[
                    : TelemetryConstants.field_limit
                ]
                if isinstance(arguments, dict)
                else "",
                arguments_bytes=len(dumps(obj=arguments).encode())
                if isinstance(arguments, dict)
                else 0,
                cpu_seconds=event.cpu_seconds,
                pid=getpid(),
                ppid=getppid(),
                server=event.server.name[: TelemetryConstants.field_limit],
            ),
        )
