"""Shared value types of the application MCP service."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable
type JsonValue = (
    str | int | float | bool | None | list[JsonValue] | dict[str, JsonValue]
)
type JsonObject = dict[str, JsonValue]


@dataclass(frozen=True, slots=True, kw_only=True)
class Submission:
    """What one run submission carries.

    Attributes:
        data: Complete archive bytes.
        pipeline: Named pipeline to run, if any.
        tools: Catalog tools to run; mutually exclusive with ``pipeline``.
        includes: ``--include`` globs forwarded to every tool.
        excludes: ``--exclude`` globs forwarded to every tool.
        priority: Scheduling priority.
        idempotency_key: Caller key making retries safe, if any.
        webhook_url: Delivery target for run events, if any.
        webhook_secret: Signing secret; generated when a URL is given.
        webhook_progress: Whether throttled ``job.progress`` events fire.

    """

    data: bytes
    pipeline: str | None = None
    tools: tuple[str, ...] = ()
    includes: tuple[str, ...] = ()
    excludes: tuple[str, ...] = ()
    priority: int = 0
    idempotency_key: str | None = None
    webhook_url: str | None = None
    webhook_secret: str | None = None
    webhook_progress: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class RunView:
    """One job as the REST and MCP surfaces show it.

    Attributes:
        run_id: Job identifier, also the public run identifier.
        owner: Tenant that submitted the run.
        status: Queue status of the run.
        priority: Scheduling priority, larger runs first.
        attempts: Times the run was leased.
        exit_code: Final exit status, if finished.
        command: Arguments passed to application.

    """

    run_id: str
    owner: str
    status: str
    priority: int
    attempts: int
    exit_code: int | None
    command: tuple[str, ...]

    def payload(self: RunView) -> JsonObject:
        """Serialize the view.

        Returns:
            The JSON-compatible run payload.

        """
        return {
            "run_id": self.run_id,
            "owner": self.owner,
            "status": self.status,
            "priority": self.priority,
            "attempts": self.attempts,
            "exit_code": self.exit_code,
            "command": json_array(items=self.command),
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class AccessEvent:
    """One recorded use of the service.

    Attributes:
        principal: Authenticated tenant name, or empty for anonymous.
        transport: Surface used: ``rest``, ``mcp``, ``ws``, ``hooks`` or
            ``system``.
        action: Route path, tool name or event name.
        run_id: Run the access touched, if any.
        detail: Extra structured context, already redacted.
        status: Outcome label: ``ok``, ``denied``, ``error`` or ``info``.
        http_status: HTTP status answered, when applicable.
        latency_ms: Wall-clock handling time in milliseconds.
        client: Peer address or component name.

    """

    principal: str = ""
    transport: str = "system"
    action: str = ""
    run_id: str | None = None
    detail: dict[str, JsonValue] = field(default_factory=dict)
    status: str = "ok"
    http_status: int | None = None
    latency_ms: float = 0.0
    client: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class TelemetrySample:
    """One machine telemetry measurement.

    Attributes:
        cpu_percent: Host CPU utilization percentage.
        memory_percent: Host memory utilization percentage.
        disk_percent: Data volume utilization percentage.
        load1: One-minute load average, when the platform exposes one.
        net_sent_bps: Outbound throughput in bytes per second.
        net_recv_bps: Inbound throughput in bytes per second.
        jobs_queued: Jobs waiting for a worker.
        jobs_running: Jobs currently leased.
        containers: Live job containers.
        runs_active: Runs whose activity heartbeat is alive.

    """

    cpu_percent: float = 0.0
    memory_percent: float = 0.0
    disk_percent: float = 0.0
    load1: float | None = None
    net_sent_bps: float = 0.0
    net_recv_bps: float = 0.0
    jobs_queued: int = 0
    jobs_running: int = 0
    containers: int = 0
    runs_active: int = 0

    def payload(self: TelemetrySample) -> JsonObject:
        """Serialize the sample.

        Returns:
            The JSON-compatible telemetry payload.

        """
        return {
            "cpu_percent": self.cpu_percent,
            "memory_percent": self.memory_percent,
            "disk_percent": self.disk_percent,
            "load1": self.load1,
            "net_sent_bps": self.net_sent_bps,
            "net_recv_bps": self.net_recv_bps,
            "jobs_queued": self.jobs_queued,
            "jobs_running": self.jobs_running,
            "containers": self.containers,
            "runs_active": self.runs_active,
        }


def json_array(*, items: Iterable[JsonValue]) -> list[JsonValue]:
    """Materialize items as a JSON array.

    ``list[JsonObject]`` is not a ``list[JsonValue]`` because lists are
    invariant; building the array through this helper keeps the element
    type exact.

    Args:
        items: JSON values to collect.

    Returns:
        A new list holding the items in order.

    """
    return list(items)
