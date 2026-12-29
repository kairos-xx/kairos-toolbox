# Copyright (c) 2026 Project contributors.
"""Bounded, privacy-preserving telemetry for application MCP calls.

Every request an MCP transport serves becomes one :class:`CallRecord`.
A record holds what an operator needs to account for a call: timings and
resource usage, payload metadata (argument names and sizes, the targeted
session, a digest of the command and, when the application privacy policy keeps
command history, a redacted preview), and where the request came from. It
never holds results, and never an argument value other than that preview,
because tool arguments are shell commands that can hold secrets.

Two stores cooperate. :class:`McpTelemetry` keeps cumulative in-memory
counters and latency histograms for the current process and renders them
as a JSON snapshot or Prometheus text. :class:`McpAuditLog` appends the
same records to a size-bounded JSONL file under the application home, which is
how a dashboard sees calls served by other processes, such as one stdio
server per connected client.
"""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from json import JSONDecodeError, dumps, loads
from threading import Lock
from time import monotonic
from typing import TYPE_CHECKING, ClassVar, Final, Self, cast, final

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from pathlib import Path

    from mcp_shipyard.monitoring.json_types import JsonObject, JsonValue


@final
class Constants:
    """Group telemetry limits and metric names.

    Attributes:
        audit_file: Audit log file name under the application home.
        audit_limit_bytes: Size at which the audit log rotates once.
        recent_limit: Records kept in memory for the live recent list.
        buckets: Upper bounds, in seconds, of the latency histogram.
        outcome_ok: Outcome of a call that succeeded.
        outcome_tool_error: Outcome of a tool that reported an error result.
        outcome_rpc_error: Outcome of a JSON-RPC level failure.
        percentiles: Percentiles reported for every method and tool.
        snapshot_recent: Recent calls included in a snapshot.
        command_preview: Longest redacted command preview kept.
        detail_limit: Longest error detail kept.
        field_limit: Longest origin header value kept.
        peer_limit: Most distinct peers counted.
        history_limit: Most records one history query returns.
        history_window: Newest stored records a history query searches.

    """

    audit_file: Final[str] = "mcp-audit.jsonl"
    audit_limit_bytes: Final[int] = 1_048_576
    recent_limit: Final[int] = 500
    buckets: Final[tuple[float, ...]] = (
        0.005,
        0.01,
        0.025,
        0.05,
        0.1,
        0.25,
        0.5,
        1.0,
        2.5,
        5.0,
        10.0,
        30.0,
    )
    outcome_ok: Final[str] = "ok"
    outcome_tool_error: Final[str] = "tool_error"
    outcome_rpc_error: Final[str] = "rpc_error"
    percentiles: Final[tuple[float, ...]] = (0.5, 0.95, 0.99)
    snapshot_recent: Final[int] = 50
    command_preview: Final[int] = 200
    detail_limit: Final[int] = 200
    field_limit: Final[int] = 120
    peer_limit: Final[int] = 100
    history_limit: Final[int] = 1000
    history_window: Final[int] = 5000


def _as_int(*, value: JsonValue) -> int:
    """Coerce a JSON scalar field to ``int``.

    Args:
        value: Decoded JSON field.

    Returns:
        The integer the field holds.

    Raises:
        TypeError: When the field is not a JSON scalar.

    """
    if isinstance(value, str | int | float):
        return int(value)
    msg: str = "audit record field is not a number"
    raise TypeError(msg)


def _as_float(*, value: JsonValue) -> float:
    """Coerce a JSON scalar field to ``float``.

    Args:
        value: Decoded JSON field.

    Returns:
        The real number the field holds.

    Raises:
        TypeError: When the field is not a JSON scalar.

    """
    if isinstance(value, str | int | float):
        return float(value)
    msg: str = "audit record field is not a number"
    raise TypeError(msg)


def _text(*, raw: dict[str, JsonValue], key: str) -> str:
    """Read an optional text field of an audit record.

    Args:
        raw: Decoded audit record.
        key: Field name.

    Returns:
        The text, or an empty string when absent or not text.

    """
    value: JsonValue = raw.get(key)
    return value if isinstance(value, str) else ""


def _number(*, raw: dict[str, JsonValue], key: str) -> int | float:
    """Read an optional numeric field of an audit record.

    Args:
        raw: Decoded audit record.
        key: Field name.

    Returns:
        The number, or ``0`` when absent or not a number.

    """
    value: JsonValue = raw.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float):
        return 0
    return value


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Origin:
    """Where a request came from and how it arrived.

    Attributes:
        transport: ``stdio`` or ``http``.
        session: MCP session identifier, or empty.
        trace_id: W3C trace id supplied by the transport, or empty.
        peer: Address of the connection, or empty for stdio.
        kind: ``stdio``, ``loopback``, ``lan`` or ``other``.
        user_agent: Client's ``User-Agent``, truncated, or empty.
        forwarded_for: ``X-Forwarded-For`` as received, truncated; it is
            informational and never trusted for access decisions.
        pid: Process serving the request.
        ppid: Parent of that process; for stdio, the launching client.

    """

    transport: str = "stdio"
    session: str = ""
    trace_id: str = ""
    peer: str = ""
    kind: str = "stdio"
    user_agent: str = ""
    forwarded_for: str = ""
    pid: int = 0
    ppid: int = 0


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class CallRecord:
    """One served MCP request.

    Attributes:
        timestamp: ISO-8601 UTC time the request finished.
        transport: ``stdio`` or ``http``.
        method: JSON-RPC method.
        tool: Tool name for ``tools/call``, otherwise empty.
        outcome: ``ok``, ``tool_error`` or ``rpc_error``.
        code: JSON-RPC error code, or ``0``.
        seconds: Wall time spent serving the request.
        request_bytes: Size of the request body.
        response_bytes: Size of the encoded response.
        trace_id: W3C trace id carried by the request, or empty.
        client: Client name reported at initialize, or empty.
        session: MCP session identifier, or empty.
        request_id: JSON-RPC request id as text, or empty.
        arguments: Comma-separated argument names the call carried.
        arguments_bytes: Encoded size of the call's arguments.
        target: Session the call acted on, or empty.
        command_digest: Short SHA-256 of the command or typed text, which
            correlates repeats without storing the command.
        command: Redacted, truncated command preview; empty when the
            privacy policy keeps no command history.
        detail: Truncated error message for a failed call.
        cpu_seconds: CPU time the serving thread used.
        children_cpu_seconds: CPU time of child processes that finished
            during the call; process-wide, so approximate under load.
        rss_bytes: Resident memory of the process after the call.
        peer: Address of the connection, or empty for stdio.
        origin_kind: ``stdio``, ``loopback``, ``lan`` or ``other``.
        user_agent: Client's ``User-Agent``, truncated, or empty.
        forwarded_for: ``X-Forwarded-For`` as received, truncated.
        pid: Process that served the call.
        ppid: Parent of that process.
        server: Application identity, independent of its tool names.

    """

    timestamp: str
    transport: str
    method: str
    tool: str
    outcome: str
    code: int
    seconds: float
    request_bytes: int
    response_bytes: int
    trace_id: str
    client: str
    session: str
    request_id: str = ""
    arguments: str = ""
    arguments_bytes: int = 0
    target: str = ""
    command_digest: str = ""
    command: str = ""
    detail: str = ""
    cpu_seconds: float = 0.0
    children_cpu_seconds: float = 0.0
    rss_bytes: int = 0
    peer: str = ""
    origin_kind: str = ""
    user_agent: str = ""
    forwarded_for: str = ""
    pid: int = 0
    ppid: int = 0
    server: str = ""

    @classmethod
    def parse(cls, *, line: str) -> CallRecord | None:
        """Decode one audit line.

        Args:
            line: One JSON line written by :meth:`McpAuditLog.append`.

        Returns:
            The record, or ``None`` when the line is damaged.

        """
        try:
            raw: JsonValue = cast(typ="JsonValue", val=loads(s=line))
        except JSONDecodeError:
            return None
        if not isinstance(raw, dict):
            return None
        try:
            return cls(
                timestamp=str(object=raw["timestamp"]),
                transport=str(object=raw["transport"]),
                method=str(object=raw["method"]),
                tool=str(object=raw["tool"]),
                outcome=str(object=raw["outcome"]),
                code=_as_int(value=raw["code"]),
                seconds=_as_float(value=raw["seconds"]),
                request_bytes=_as_int(value=raw["request_bytes"]),
                response_bytes=_as_int(value=raw["response_bytes"]),
                trace_id=str(object=raw["trace_id"]),
                client=str(object=raw["client"]),
                session=str(object=raw["session"]),
                request_id=_text(raw=raw, key="request_id"),
                arguments=_text(raw=raw, key="arguments"),
                arguments_bytes=int(_number(raw=raw, key="arguments_bytes")),
                target=_text(raw=raw, key="target"),
                command_digest=_text(raw=raw, key="command_digest"),
                command=_text(raw=raw, key="command"),
                detail=_text(raw=raw, key="detail"),
                cpu_seconds=float(_number(raw=raw, key="cpu_seconds")),
                children_cpu_seconds=float(
                    _number(raw=raw, key="children_cpu_seconds"),
                ),
                rss_bytes=int(_number(raw=raw, key="rss_bytes")),
                peer=_text(raw=raw, key="peer"),
                origin_kind=_text(raw=raw, key="origin_kind"),
                user_agent=_text(raw=raw, key="user_agent"),
                forwarded_for=_text(raw=raw, key="forwarded_for"),
                pid=int(_number(raw=raw, key="pid")),
                ppid=int(_number(raw=raw, key="ppid")),
                server=_text(raw=raw, key="server"),
            )
        except (KeyError, TypeError, ValueError):
            return None


@final
class McpAuditLog:
    """Append call records to a size-bounded JSONL file."""

    def __init__(
        self,
        *,
        home: Path,
        limit_bytes: int = Constants.audit_limit_bytes,
    ) -> None:
        """Bind the log to an application home.

        Args:
            home: application home directory.
            limit_bytes: Size at which the file rotates to ``.1``.

        """
        self.path: Path = home / Constants.audit_file
        self._limit: int = limit_bytes
        self._lock: Lock = Lock()

    def append(self, *, record: CallRecord) -> None:
        """Write one record, rotating the file when it is full.

        A failure to write is swallowed after the fact: telemetry must
        never turn a successful tool call into a failed one.

        Args:
            record: Record to persist.

        """
        line: str = dumps(obj=asdict(obj=record), separators=(",", ":"))
        with self._lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                if (
                    self.path.exists()
                    and self.path.stat().st_size >= self._limit
                ):
                    _ = self.path.replace(
                        target=self.path.with_suffix(suffix=".jsonl.1"),
                    )
                with self.path.open(mode="a", encoding="utf-8") as handle:
                    _ = handle.write(line + "\n")
            except OSError:
                return

    def tail(self, *, limit: int) -> tuple[CallRecord, ...]:
        """Read the newest records across the rotated and live files.

        Args:
            limit: Maximum records returned.

        Returns:
            Records, oldest first; damaged lines are skipped.

        """
        lines: list[str] = []
        with self._lock:
            for path in (
                self.path.with_suffix(suffix=".jsonl.1"),
                self.path,
            ):
                try:
                    lines.extend(
                        path.read_text(encoding="utf-8").splitlines(),
                    )
                except (OSError, UnicodeDecodeError):
                    continue
        parsed: list[CallRecord] = [
            record
            for line in lines[-limit:]
            if (record := CallRecord.parse(line=line)) is not None
        ]
        return tuple(parsed)


class McpTelemetry:
    """Aggregate call records independently of the monitored application.

    Attributes:
        namespace: Application-selectable Prometheus metric namespace.

    """

    namespace: ClassVar[str] = "mcp"

    def __init__(
        self,
        *,
        audit: McpAuditLog | None = None,
        clock: Callable[[], float] = monotonic,
        now: Callable[[], datetime] = lambda: datetime.now(tz=UTC),
    ) -> None:
        """Create an empty registry.

        Args:
            audit: Optional audit log every record is also appended to.
            clock: Monotonic clock used for uptime.
            now: Wall clock used to stamp records.

        """
        self._audit: McpAuditLog | None = audit
        self._clock: Callable[[], float] = clock
        self._now: Callable[[], datetime] = now
        self._started: float = clock()
        self._lock: Lock = Lock()
        self._methods: dict[str, _Series] = {}
        self._tools: dict[str, _Series] = {}
        self._transports: dict[str, int] = {}
        self._clients: dict[str, int] = {}
        self._bytes_in: int = 0
        self._bytes_out: int = 0
        self._origins: dict[str, int] = {}
        self._peers: dict[str, int] = {}
        self._recent: deque[CallRecord] = deque(maxlen=Constants.recent_limit)

    @classmethod
    def replay(cls, *, records: Iterable[CallRecord]) -> Self:
        """Build a registry from stored records, without auditing again.

        Args:
            records: Records, oldest first.

        Returns:
            A registry whose snapshot summarizes ``records``.

        """
        registry: Self = cls()
        for record in records:
            registry.observe(record=record)
        return registry

    def stamp(self) -> str:
        """Return the current UTC time as the record timestamp.

        Returns:
            ISO-8601 timestamp.

        """
        return self._now().isoformat(timespec="milliseconds")

    def observe(self, *, record: CallRecord) -> None:
        """Count one record in memory only.

        Args:
            record: Record to count.

        """
        with self._lock:
            self._methods.setdefault(record.method, _Series()).add(
                record=record,
            )
            if record.tool:
                self._tools.setdefault(record.tool, _Series()).add(
                    record=record,
                )
            self._transports[record.transport] = (
                self._transports.get(record.transport, 0) + 1
            )
            if record.client:
                self._clients[record.client] = (
                    self._clients.get(record.client, 0) + 1
                )
            self._bytes_in += record.request_bytes
            self._bytes_out += record.response_bytes
            kind: str = record.origin_kind or record.transport
            self._origins[kind] = self._origins.get(kind, 0) + 1
            if record.peer and (
                record.peer in self._peers
                or len(self._peers) < Constants.peer_limit
            ):
                self._peers[record.peer] = self._peers.get(record.peer, 0) + 1
            self._recent.append(record)

    def record(self, *, record: CallRecord) -> None:
        """Count one record and append it to the audit log.

        Args:
            record: Record to count and persist.

        """
        self.observe(record=record)
        if self._audit is not None:
            self._audit.append(record=record)

    def history(self, *, query: HistoryQuery) -> list[JsonObject]:
        """Filter the bounded history of this server instance.

        Args:
            query: Stored-call filters and limit.

        Returns:
            Matching records from this server only.

        """
        with self._lock:
            records: tuple[CallRecord, ...] = tuple(self._recent)
        return select_history(records=records, query=query)

    def snapshot(
        self,
        *,
        recent: int = Constants.snapshot_recent,
    ) -> JsonObject:
        """Summarize everything counted so far.

        Args:
            recent: Most recent calls to include, up to the registry's
                memory of them.

        Returns:
            JSON-ready totals, per-method and per-tool series, resource
            usage, where requests came from, and the most recent calls,
            newest first.

        """
        with self._lock:
            calls: int = sum(series.calls for series in self._methods.values())
            errors: int = sum(
                series.errors for series in self._methods.values()
            )
            return cast(
                typ="JsonObject",
                val={
                    "uptime_seconds": round(
                        number=self._clock() - self._started,
                        ndigits=3,
                    ),
                    "calls": calls,
                    "errors": errors,
                    "error_rate": round(number=errors / calls, ndigits=4)
                    if calls
                    else 0.0,
                    "bytes_in": self._bytes_in,
                    "bytes_out": self._bytes_out,
                    "transports": dict(sorted(self._transports.items())),
                    "clients": dict(sorted(self._clients.items())),
                    "origins": dict(sorted(self._origins.items())),
                    "peers": dict(
                        sorted(
                            self._peers.items(),
                            key=lambda item: (-item[1], item[0]),
                        ),
                    ),
                    "usage": {
                        "cpu_seconds": round(
                            number=sum(s.cpu for s in self._methods.values()),
                            ndigits=6,
                        ),
                        "children_cpu_seconds": round(
                            number=sum(
                                s.children_cpu for s in self._methods.values()
                            ),
                            ndigits=6,
                        ),
                        "peak_rss_bytes": max(
                            (s.peak_rss for s in self._methods.values()),
                            default=0,
                        ),
                    },
                    "methods": {
                        name: series.summary()
                        for name, series in sorted(self._methods.items())
                    },
                    "tools": {
                        name: series.summary()
                        for name, series in sorted(self._tools.items())
                    },
                    "recent": [
                        asdict(obj=record)
                        for record in reversed(
                            tuple(self._recent)[
                                -max(
                                    1,
                                    min(recent, Constants.recent_limit),
                                ) :
                            ],
                        )
                    ],
                },
            )

    def prometheus(self) -> str:
        """Render the counters in the Prometheus text exposition format.

        Returns:
            Metric text ending with a newline.

        """
        with self._lock:
            lines: list[str] = [
                "# HELP mcp_requests_total MCP requests served.",
                "# TYPE mcp_requests_total counter",
            ]
            for method, series in sorted(self._methods.items()):
                for outcome, count in sorted(series.outcomes.items()):
                    lines.append(
                        "mcp_requests_total"
                        f'{{method="{_label(value=method)}",'
                        f'outcome="{outcome}"}} {count}',
                    )
            lines.extend(
                (
                    "# HELP mcp_tool_calls_total Tool calls served.",
                    "# TYPE mcp_tool_calls_total counter",
                ),
            )
            for tool, series in sorted(self._tools.items()):
                for outcome, count in sorted(series.outcomes.items()):
                    lines.append(
                        "mcp_tool_calls_total"
                        f'{{tool="{_label(value=tool)}",'
                        f'outcome="{outcome}"}} {count}',
                    )
            lines.extend(
                (
                    "# HELP mcp_tool_seconds Tool latency.",
                    "# TYPE mcp_tool_seconds histogram",
                ),
            )
            for tool, series in sorted(self._tools.items()):
                lines.extend(series.histogram(name=tool))
            lines.extend(
                (
                    "# HELP mcp_cpu_seconds_total CPU time of "
                    "tool calls, by tool.",
                    "# TYPE mcp_cpu_seconds_total counter",
                ),
            )
            for tool, series in sorted(self._tools.items()):
                lines.append(
                    "mcp_cpu_seconds_total"
                    f'{{tool="{_label(value=tool)}"}} '
                    f"{round(number=series.cpu, ndigits=6)}",
                )
            lines.extend(
                (
                    "# TYPE mcp_peak_rss_bytes gauge",
                    "mcp_peak_rss_bytes "
                    + str(
                        object=max(
                            (s.peak_rss for s in self._methods.values()),
                            default=0,
                        ),
                    ),
                    "# TYPE mcp_origin_requests_total counter",
                    *(
                        "mcp_origin_requests_total"
                        f'{{origin="{_label(value=kind)}"}} {count}'
                        for kind, count in sorted(self._origins.items())
                    ),
                ),
            )
            lines.extend(
                (
                    "# TYPE mcp_bytes_total counter",
                    f'mcp_bytes_total{{direction="in"}} {self._bytes_in}',
                    f'mcp_bytes_total{{direction="out"}} {self._bytes_out}',
                    "# TYPE mcp_uptime_seconds gauge",
                    "mcp_uptime_seconds "
                    + str(
                        object=round(
                            number=self._clock() - self._started,
                            ndigits=3,
                        ),
                    ),
                ),
            )
        return (
            "\n".join(
                metric_name(line=line, namespace=self.namespace)
                for line in lines
            )
            + "\n"
        )


class _Series:
    """Counters and a latency histogram for one method or tool."""

    def __init__(self) -> None:
        """Start with no calls."""
        self.calls: int = 0
        self.errors: int = 0
        self.outcomes: dict[str, int] = {}
        self._total: float = 0.0
        self._slowest: float = 0.0
        self.cpu: float = 0.0
        self.children_cpu: float = 0.0
        self.peak_rss: int = 0
        self._counts: list[int] = [0] * (len(Constants.buckets) + 1)

    def add(self, *, record: CallRecord) -> None:
        """Count one record.

        Args:
            record: Record to count.

        """
        self.calls += 1
        if record.outcome != Constants.outcome_ok:
            self.errors += 1
        self.outcomes[record.outcome] = (
            self.outcomes.get(record.outcome, 0) + 1
        )
        self._total += record.seconds
        self.cpu += record.cpu_seconds
        self.children_cpu += record.children_cpu_seconds
        self.peak_rss = max(self.peak_rss, record.rss_bytes)
        self._slowest = max(self._slowest, record.seconds)
        slot: int = next(
            (
                index
                for index, bound in enumerate(iterable=Constants.buckets)
                if record.seconds <= bound
            ),
            len(Constants.buckets),
        )
        self._counts[slot] += 1

    def summary(self) -> JsonObject:
        """Describe the series for a snapshot.

        Returns:
            Call counts, mean, slowest and percentile latencies.

        """
        result: JsonObject = {
            "calls": self.calls,
            "errors": self.errors,
            "outcomes": cast(
                typ="JsonObject",
                val=dict(sorted(self.outcomes.items())),
            ),
            "mean_seconds": (
                round(number=self._total / self.calls, ndigits=6)
                if self.calls
                else 0.0
            ),
            "max_seconds": round(number=self._slowest, ndigits=6),
            "cpu_seconds": round(number=self.cpu, ndigits=6),
            "children_cpu_seconds": round(number=self.children_cpu, ndigits=6),
            "peak_rss_bytes": self.peak_rss,
        }
        for quantile in Constants.percentiles:
            result[f"p{round(number=quantile * 100)}_seconds"] = (
                self._percentile(
                    quantile=quantile,
                )
            )
        return result

    def histogram(self, *, name: str) -> list[str]:
        """Render cumulative histogram lines.

        Args:
            name: Value of the ``tool`` label.

        Returns:
            Prometheus histogram lines for this series.

        """
        label: str = _label(value=name)
        lines: list[str] = []
        running: int = 0
        for bound, count in zip(
            Constants.buckets,
            self._counts,
            strict=False,
        ):
            running += count
            lines.append(
                f'mcp_tool_seconds_bucket{{tool="{label}",'
                f'le="{bound}"}} {running}',
            )
        lines.extend(
            (
                f'mcp_tool_seconds_bucket{{tool="{label}",'
                f'le="+Inf"}} {self.calls}',
                f'mcp_tool_seconds_sum{{tool="{label}"}} '
                f"{round(number=self._total, ndigits=6)}",
                f'mcp_tool_seconds_count{{tool="{label}"}} {self.calls}',
            ),
        )
        return lines

    def _percentile(self, *, quantile: float) -> float:
        """Estimate a latency percentile from the histogram.

        Args:
            quantile: Fraction between 0 and 1.

        Returns:
            Upper bound of the bucket holding the percentile, or the
            slowest observed value for the overflow bucket.

        """
        if not self.calls:
            return 0.0
        target: float = quantile * self.calls
        running: int = 0
        for bound, count in zip(
            Constants.buckets,
            self._counts,
            strict=False,
        ):
            running += count
            if running >= target:
                return bound
        return round(number=self._slowest, ndigits=6)


def _label(*, value: str) -> str:
    """Escape a Prometheus label value.

    Args:
        value: Raw label text.

    Returns:
        Text safe inside double quotes.

    """
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class HistoryQuery:
    """Which stored calls a history request wants.

    Every field narrows the result; an empty field matches anything.

    Attributes:
        tool: Exact tool name.
        outcome: Exact outcome.
        client: Exact client name.
        origin: Exact origin kind, such as ``lan`` or ``stdio``.
        peer: Exact peer address.
        session: Exact MCP session or targeted application session.
        text: Case-insensitive text found in the call's method, tool,
            client, target, command preview, error detail, peer or user
            agent, server identity, trace id, request id or argument names.
        since: ISO-8601 timestamp; only later calls match.
        until: ISO-8601 timestamp; only earlier calls match.
        limit: Most records returned, newest first.

    """

    tool: str = ""
    outcome: str = ""
    client: str = ""
    origin: str = ""
    peer: str = ""
    session: str = ""
    text: str = ""
    since: str = ""
    until: str = ""
    limit: int = 100

    def matches(self, *, record: CallRecord) -> bool:
        """Tell whether one record satisfies every filter.

        Args:
            record: Stored call.

        Returns:
            ``True`` when the record passes all non-empty filters.

        """
        exact: tuple[tuple[str, str], ...] = (
            (self.tool, record.tool),
            (self.outcome, record.outcome),
            (self.client, record.client),
            (self.origin, record.origin_kind or record.transport),
            (self.peer, record.peer),
        )
        if any(wanted and wanted != actual for wanted, actual in exact):
            return False
        if self.session and self.session not in {
            record.session,
            record.target,
        }:
            return False
        if not self._in_window(value=record.timestamp):
            return False
        if not self.text:
            return True
        haystack: str = (
            f"{record.method} {record.tool} {record.client} "
            f"{record.target} {record.command} {record.detail} "
            f"{record.peer} {record.user_agent} {record.server} "
            f"{record.trace_id} {record.request_id} {record.arguments} "
            f"{record.session}"
        ).lower()
        return self.text.lower() in haystack

    @staticmethod
    def _epoch(*, value: str) -> float:
        """Normalize ISO times, treating legacy naive timestamps as UTC.

        Args:
            value: ISO-8601 timestamp.

        Returns:
            Seconds since the Unix epoch.

        """
        parsed: datetime = datetime.fromisoformat(value)
        return parsed.replace(tzinfo=parsed.tzinfo or UTC).timestamp()

    def _in_window(self, *, value: str) -> bool:
        """Check normalized time bounds, rejecting malformed timestamps.

        Args:
            value: Stored timestamp.

        Returns:
            Whether the timestamp passes both optional time bounds.

        """
        if not self.since and not self.until:
            return True
        try:
            stamp: float = self._epoch(value=value)
            return (
                not self.since or stamp > self._epoch(value=self.since)
            ) and (not self.until or stamp < self._epoch(value=self.until))
        except ValueError:
            return False


def select_history(
    *,
    records: Iterable[CallRecord],
    query: HistoryQuery,
) -> list[JsonObject]:
    """Filter stored calls into a newest-first history.

    Args:
        records: Stored calls, oldest first.
        query: Filters and limit.

    Returns:
        Matching records as JSON objects, newest first, at most the query's
        limit and never more than the history ceiling.

    """
    ceiling: int = max(1, min(query.limit, Constants.history_limit))
    matched: list[JsonObject] = [
        cast(typ="JsonObject", val=asdict(obj=record))
        for record in reversed(tuple(records))
        if query.matches(record=record)
    ]
    return matched[:ceiling]


def metric_name(*, line: str, namespace: str) -> str:
    """Apply a trusted metric namespace without altering label values.

    Args:
        line: One generated metric or metadata line.
        namespace: Application metric namespace.

    Returns:
        Namespaced metric line with unchanged label values.

    """
    if line.startswith(("mcp_", "# HELP mcp_", "# TYPE mcp_")):
        return line.replace("mcp_", namespace + "_", count=1)
    return line
