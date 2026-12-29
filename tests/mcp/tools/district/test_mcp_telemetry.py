# Copyright (c) 2026 Project contributors.
"""Tests for the District MCP telemetry registry and audit log."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, cast

from mcp_shipyard.monitoring.telemetry import (
    CallRecord,
    Constants,
    HistoryQuery,
    McpAuditLog,
    select_history,
)

from mcp.tools.district.telemetry import McpTelemetry
from tests.tools.district.helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path

    from mcp_shipyard.monitoring.json_types import JsonObject


def _record(
    *,
    method: str = "tools/call",
    tool: str = "district_exec",
    outcome: str = "ok",
    seconds: float = 0.02,
) -> CallRecord:
    """Build one call record.

    Args:
        method: JSON-RPC method.
        tool: Tool name.
        outcome: Call outcome.
        seconds: Latency.

    Returns:
        The record.

    """
    return CallRecord(
        timestamp="2026-11-01T10:00:00.000+00:00",
        transport="stdio",
        method=method,
        tool=tool,
        outcome=outcome,
        code=0,
        seconds=seconds,
        request_bytes=100,
        response_bytes=300,
        trace_id="",
        client="claude",
        session="",
    )


def _section(*, snapshot: JsonObject, key: str) -> JsonObject:
    """Return one object section of a snapshot.

    Args:
        snapshot: Telemetry snapshot.
        key: Section name.

    Returns:
        The section.

    """
    return cast(typ="JsonObject", val=snapshot[key])


def test_snapshot_counts_calls_errors_and_bytes() -> None:
    """Totals, per-tool series and byte counters add up."""
    registry: McpTelemetry = McpTelemetry()
    registry.observe(record=_record())
    registry.observe(record=_record(outcome=Constants.outcome_tool_error))
    registry.observe(record=_record(method="tools/list", tool=""))
    snapshot: JsonObject = registry.snapshot()
    expect(actual=snapshot["calls"], expected=3)
    expect(actual=snapshot["errors"], expected=1)
    expect(actual=snapshot["bytes_in"], expected=300)
    expect(actual=snapshot["bytes_out"], expected=900)
    tool: JsonObject = cast(
        typ="JsonObject",
        val=_section(snapshot=snapshot, key="tools")["district_exec"],
    )
    expect(actual=tool["calls"], expected=2)
    expect(actual=tool["errors"], expected=1)
    expect(actual=snapshot["transports"], expected={"stdio": 3})
    expect(actual=snapshot["clients"], expected={"claude": 3})


def test_percentiles_come_from_histogram_buckets() -> None:
    """The p50 and p95 land on the bucket bounds that hold them."""
    registry: McpTelemetry = McpTelemetry()
    for _ in range(90):
        registry.observe(record=_record(seconds=0.004))
    for _ in range(10):
        registry.observe(record=_record(seconds=2.0))
    tool: JsonObject = cast(
        typ="JsonObject",
        val=_section(
            snapshot=registry.snapshot(),
            key="tools",
        )["district_exec"],
    )
    expect(actual=tool["p50_seconds"], expected=0.005)
    expect(actual=tool["p95_seconds"], expected=2.5)
    expect(actual=tool["max_seconds"], expected=2.0)


def test_overflow_latency_reports_the_slowest_value() -> None:
    """A call slower than every bucket reports its observed maximum."""
    registry: McpTelemetry = McpTelemetry()
    registry.observe(record=_record(seconds=99.5))
    tool: JsonObject = cast(
        typ="JsonObject",
        val=_section(
            snapshot=registry.snapshot(),
            key="tools",
        )["district_exec"],
    )
    expect(actual=tool["p99_seconds"], expected=99.5)


def test_empty_registry_has_zero_error_rate() -> None:
    """An idle registry divides nothing by zero."""
    snapshot: JsonObject = McpTelemetry().snapshot()
    expect(actual=snapshot["calls"], expected=0)
    expect(actual=snapshot["error_rate"], expected=0.0)
    expect(actual=snapshot["recent"], expected=[])


def test_recent_calls_are_newest_first_and_bounded() -> None:
    """The snapshot lists the newest calls first, capped."""
    registry: McpTelemetry = McpTelemetry()
    for index in range(Constants.snapshot_recent + 10):
        registry.observe(record=_record(tool=f"district_t{index}"))
    recent: list[object] = cast(
        typ="list[object]",
        val=registry.snapshot()["recent"],
    )
    expect(actual=len(recent), expected=Constants.snapshot_recent)
    first: JsonObject = cast(typ="JsonObject", val=recent[0])
    expect(
        actual=first["tool"],
        expected=f"district_t{Constants.snapshot_recent + 9}",
    )


def test_prometheus_text_exposes_counters_and_histograms() -> None:
    """The exposition contains typed counters and cumulative buckets."""
    registry: McpTelemetry = McpTelemetry()
    registry.observe(record=_record(seconds=0.02))
    registry.observe(record=_record(outcome="tool_error", seconds=0.3))
    text: str = registry.prometheus()
    check(
        condition=(
            'district_mcp_tool_calls_total{tool="district_exec",'
            'outcome="ok"} 1' in text
        ),
        reason="missing ok counter",
    )
    check(
        condition=(
            'district_mcp_tool_calls_total{tool="district_exec",'
            'outcome="tool_error"} 1' in text
        ),
        reason="missing error counter",
    )
    check(
        condition=(
            'district_mcp_tool_seconds_bucket{tool="district_exec",'
            'le="0.025"} 1' in text
        ),
        reason="missing cumulative bucket",
    )
    check(
        condition=(
            'district_mcp_tool_seconds_bucket{tool="district_exec",'
            'le="+Inf"} 2' in text
        ),
        reason="missing +Inf bucket",
    )
    check(
        condition=text.endswith("\n") and "uptime_seconds" in text,
        reason="missing uptime gauge or trailing newline",
    )


def test_prometheus_labels_are_escaped() -> None:
    """Quotes and newlines in a tool name cannot break the exposition."""
    registry: McpTelemetry = McpTelemetry()
    registry.observe(record=_record(tool='bad"name\nx'))
    text: str = registry.prometheus()
    check(
        condition='tool="bad\\"name\\nx"' in text,
        reason="label was not escaped",
    )


def test_audit_log_round_trips_and_skips_damaged_lines(
    tmp_path: Path,
) -> None:
    """Stored records read back, and a torn line is ignored.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    audit: McpAuditLog = McpAuditLog(home=tmp_path)
    audit.append(record=_record(tool="district_a"))
    with audit.path.open(mode="a", encoding="utf-8") as handle:
        _ = handle.write("{not json\n")
        _ = handle.write('{"timestamp": "x"}\n')
        _ = handle.write("[1]\n")
    audit.append(record=_record(tool="district_b"))
    tail: tuple[CallRecord, ...] = audit.tail(limit=10)
    expect(
        actual=[record.tool for record in tail],
        expected=["district_a", "district_b"],
    )


def test_audit_log_rotates_once_at_the_size_limit(tmp_path: Path) -> None:
    """A full log moves to .1 and the newest records stay readable.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    audit: McpAuditLog = McpAuditLog(home=tmp_path, limit_bytes=1500)
    for index in range(12):
        audit.append(record=_record(tool=f"district_{index}"))
    rotated: Path = audit.path.with_suffix(suffix=".jsonl.1")
    check(condition=rotated.exists(), reason="log did not rotate")
    check(
        condition=audit.path.stat().st_size < 1500 * 2,
        reason="live log grew without bound",
    )
    tail: tuple[CallRecord, ...] = audit.tail(limit=3)
    expect(
        actual=[record.tool for record in tail],
        expected=["district_9", "district_10", "district_11"],
    )


def test_audit_failure_never_raises(tmp_path: Path) -> None:
    """An unwritable home is swallowed so tool calls keep working.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    blocker: Path = tmp_path / "file"
    blocker.write_text(data="x", encoding="utf-8")
    audit: McpAuditLog = McpAuditLog(home=blocker)
    audit.append(record=_record())
    expect(actual=audit.tail(limit=5), expected=())


def test_record_audits_and_replay_summarizes(tmp_path: Path) -> None:
    """Recorded calls persist, and replaying them reproduces the totals.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    audit: McpAuditLog = McpAuditLog(home=tmp_path)
    live: McpTelemetry = McpTelemetry(audit=audit)
    live.record(record=_record())
    live.record(record=_record(outcome="rpc_error"))
    replayed: McpTelemetry = McpTelemetry.replay(
        records=audit.tail(limit=100),
    )
    expect(actual=replayed.snapshot()["calls"], expected=2)
    expect(actual=replayed.snapshot()["errors"], expected=1)


def test_stamp_uses_the_injected_wall_clock() -> None:
    """Timestamps come from the injected clock in ISO form."""
    fixed: datetime = datetime(
        year=2026,
        month=11,
        day=1,
        hour=10,
        minute=0,
        second=0,
        tzinfo=UTC,
    )
    registry: McpTelemetry = McpTelemetry(now=lambda: fixed)
    expect(
        actual=registry.stamp(),
        expected="2026-11-01T10:00:00.000+00:00",
    )


def test_uptime_follows_the_injected_monotonic_clock() -> None:
    """Uptime is the difference of the injected clock readings."""
    ticks: list[float] = [100.0, 112.5]
    registry: McpTelemetry = McpTelemetry(clock=lambda: ticks.pop(0))
    expect(actual=registry.snapshot()["uptime_seconds"], expected=12.5)


def _full(
    *,
    stamp: str,
    tool: str = "district_exec",
    outcome: str = "ok",
    detail: str = "",
    command: str = "ls -la",
) -> CallRecord:
    """Build a record carrying every new field.

    Args:
        stamp: Timestamp.
        tool: Tool name.
        outcome: Outcome.
        detail: Error detail.
        command: Command preview.

    Returns:
        The record.

    """
    return CallRecord(
        timestamp=stamp,
        transport="http",
        method="tools/call",
        tool=tool,
        outcome=outcome,
        code=0,
        seconds=0.02,
        request_bytes=100,
        response_bytes=300,
        trace_id="",
        client="codex",
        session="s1",
        target="abc",
        command=command,
        detail=detail,
        cpu_seconds=0.01,
        children_cpu_seconds=0.005,
        rss_bytes=1000,
        peer="192.168.1.9",
        origin_kind="lan",
        user_agent="curl/8",
    )


def test_old_audit_lines_without_new_fields_still_parse() -> None:
    """Records written before the richer fields existed read as empty."""
    line: str = (
        '{"timestamp":"t","transport":"stdio","method":"ping","tool":"",'
        '"outcome":"ok","code":0,"seconds":0.1,"request_bytes":1,'
        '"response_bytes":2,"trace_id":"","client":"","session":""}'
    )
    record: CallRecord | None = CallRecord.parse(line=line)
    check(condition=record is not None, reason="old line was rejected")
    parsed: CallRecord = cast(typ="CallRecord", val=record)
    expect(actual=parsed.peer, expected="")
    expect(actual=parsed.cpu_seconds, expected=0.0)
    expect(actual=parsed.pid, expected=0)


def test_history_filters_narrow_and_order_newest_first() -> None:
    """Each filter narrows, text searches details, limit caps."""
    records: list[CallRecord] = [
        _full(stamp="2026-11-01T10:00:00", command="make test"),
        replace(
            _full(stamp="2026-11-01T10:01:00"),
            origin_kind="other",
            peer="8.8.8.8",
        ),
        _full(
            stamp="2026-11-01T10:02:00",
            tool="district_kill",
            outcome="tool_error",
            detail="Unknown district session: zz",
        ),
        replace(
            _full(stamp="2026-11-01T10:03:00"),
            client="claude-code",
        ),
    ]

    def stamps(query: HistoryQuery) -> list[str]:
        """Return the matching timestamps.

        Args:
            query: Filters.

        Returns:
            Timestamps in result order.

        """
        return [
            str(object=row["timestamp"])
            for row in select_history(records=records, query=query)
        ]

    expect(
        actual=stamps(query=HistoryQuery()),
        expected=[
            "2026-11-01T10:03:00",
            "2026-11-01T10:02:00",
            "2026-11-01T10:01:00",
            "2026-11-01T10:00:00",
        ],
    )
    expect(
        actual=stamps(query=HistoryQuery(origin="other")),
        expected=["2026-11-01T10:01:00"],
    )
    expect(
        actual=stamps(query=HistoryQuery(outcome="tool_error")),
        expected=["2026-11-01T10:02:00"],
    )
    expect(
        actual=stamps(
            query=HistoryQuery(peer="8.8.8.8", tool="district_exec"),
        ),
        expected=["2026-11-01T10:01:00"],
    )
    expect(
        actual=stamps(query=HistoryQuery(text="MAKE TEST")),
        expected=["2026-11-01T10:00:00"],
    )
    expect(
        actual=stamps(query=HistoryQuery(text="unknown district")),
        expected=["2026-11-01T10:02:00"],
    )
    expect(
        actual=stamps(query=HistoryQuery(client="claude-code")),
        expected=["2026-11-01T10:03:00"],
    )
    expect(
        actual=stamps(query=HistoryQuery(since="2026-11-01T10:01:00")),
        expected=["2026-11-01T10:03:00", "2026-11-01T10:02:00"],
    )
    expect(
        actual=stamps(query=HistoryQuery(session="abc", limit=2)),
        expected=["2026-11-01T10:03:00", "2026-11-01T10:02:00"],
    )
    expect(actual=stamps(query=HistoryQuery(session="nope")), expected=[])
    expect(
        actual=len(
            select_history(
                records=records,
                query=HistoryQuery(limit=10**9),
            ),
        ),
        expected=4,
    )


def test_history_window_normalizes_offsets_and_rejects_bad_times() -> None:
    """Compare equivalent instants rather than ISO text spellings."""
    record: CallRecord = _full(stamp="2026-11-01T10:00:00+00:00")
    expect(
        actual=HistoryQuery(
            since="2026-11-01T10:59:00+01:00",
            until="2026-11-01T11:01:00+01:00",
        ).matches(record=record),
        expected=True,
    )
    expect(
        actual=HistoryQuery(until="2026-11-01T10:00:00Z").matches(
            record=record,
        ),
        expected=False,
    )
    expect(
        actual=HistoryQuery(since="broken").matches(record=record),
        expected=False,
    )


def test_snapshot_reports_usage_origins_and_a_recent_window() -> None:
    """CPU, memory, origin kinds, peers and the window size are reported."""
    registry: McpTelemetry = McpTelemetry()
    for index in range(5):
        registry.observe(
            record=replace(
                _full(stamp=f"2026-11-01T10:0{index}:00"),
                cpu_seconds=0.1,
                children_cpu_seconds=0.05,
                rss_bytes=1000 + index,
                peer="10.0.0.1" if index % 2 else "10.0.0.2",
            ),
        )
    snapshot: JsonObject = registry.snapshot(recent=2)
    usage: JsonObject = cast(typ="JsonObject", val=snapshot["usage"])
    expect(actual=usage["cpu_seconds"], expected=0.5)
    expect(actual=usage["children_cpu_seconds"], expected=0.25)
    expect(actual=usage["peak_rss_bytes"], expected=1004)
    expect(actual=snapshot["origins"], expected={"lan": 5})
    expect(
        actual=snapshot["peers"],
        expected={"10.0.0.2": 3, "10.0.0.1": 2},
    )
    expect(
        actual=len(cast(typ="list[JsonObject]", val=snapshot["recent"])),
        expected=2,
    )
    tool: JsonObject = cast(
        typ="JsonObject",
        val=_section(snapshot=snapshot, key="tools")["district_exec"],
    )
    expect(actual=tool["cpu_seconds"], expected=0.5)
    expect(actual=tool["peak_rss_bytes"], expected=1004)


def test_peers_are_counted_up_to_a_bound() -> None:
    """A flood of distinct peers cannot grow the table without limit."""
    registry: McpTelemetry = McpTelemetry()
    for index in range(Constants.peer_limit + 25):
        registry.observe(
            record=replace(
                _full(stamp="t"),
                peer=f"10.1.{index // 200}.{index % 200}",
            ),
        )
    peers: JsonObject = cast(
        typ="JsonObject",
        val=registry.snapshot()["peers"],
    )
    expect(actual=len(peers), expected=Constants.peer_limit)


def test_prometheus_exposes_cpu_memory_and_origins() -> None:
    """The new series appear with their labels."""
    registry: McpTelemetry = McpTelemetry()
    registry.observe(
        record=replace(
            _full(stamp="t"),
            cpu_seconds=0.25,
            children_cpu_seconds=0.125,
            rss_bytes=4096,
        ),
    )
    text: str = registry.prometheus()
    check(
        condition='district_mcp_cpu_seconds_total{tool="district_exec"} 0.25'
        in text,
        reason="cpu series missing",
    )
    check(
        condition="district_mcp_peak_rss_bytes 4096" in text,
        reason="rss gauge missing",
    )
    check(
        condition='district_mcp_origin_requests_total{origin="lan"} 1' in text,
        reason="origin series missing",
    )


def test_history_can_find_retained_correlation_fields() -> None:
    """Find calls by server, trace, request, argument names and session."""
    record: CallRecord = replace(
        _record(),
        server="example-service",
        trace_id="trace-only-value",
        request_id="request-only-value",
        arguments="workspace,configuration",
        session="conversation-only-value",
    )
    for value in (
        "EXAMPLE-SERVICE",
        "TRACE-ONLY-VALUE",
        "REQUEST-ONLY-VALUE",
        "CONFIGURATION",
        "CONVERSATION-ONLY-VALUE",
    ):
        expect(
            actual=HistoryQuery(text=value).matches(record=record),
            expected=True,
        )
    expect(
        actual=HistoryQuery(text="absent-value").matches(record=record),
        expected=False,
    )
