# Copyright (c) 2026 Project contributors.
"""Read exactus ``@activity.json`` heartbeats as live run progress.

Every exactus tool run atomically rewrites
``EXACTUS_RESULTS/<TOOL>/ARTIFACTS/@activity.json`` and every pipeline run
``EXACTUS_RESULTS/PIPELINES/<PIPELINE>/ARTIFACTS/@activity.json`` about
once a second. Because the run workspace is mounted back to the host, the
service reads those documents directly: they carry liveness, per-tool and
overall progress, the current step and the recent event tail. This module
decodes the fixed ``exactus/activity/v1`` schema and consolidates the
documents of one run into a single progress view.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from json import JSONDecodeError, loads
from typing import TYPE_CHECKING, Final, final

from mcp_shipyard.hosting.models import json_array

if TYPE_CHECKING:
    from pathlib import Path

    from mcp_shipyard.hosting.models import JsonObject, JsonValue


@final
class Constants:
    """Fixed values of the activity contract.

    Attributes:
        schema: Schema identifier stamped on every document.
        file_name: File name inside each ``ARTIFACTS`` directory.
        results_dir: Workspace directory exactus writes reports into.
        glob: Pattern locating every activity document of a run.
        heartbeat_seconds: Nominal writer interval of the producer.
        event_levels: Accepted event levels, least to most severe.

    """

    schema: Final[str] = "exactus/activity/v1"
    file_name: Final[str] = "@activity.json"
    results_dir: Final[str] = "EXACTUS_RESULTS"
    glob: Final[str] = "**/ARTIFACTS/@activity.json"
    heartbeat_seconds: Final[float] = 1.0
    event_levels: Final[tuple[str, ...]] = (
        "debug",
        "info",
        "warning",
        "error",
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class ActivityDoc:
    """One decoded ``@activity.json`` document.

    Attributes:
        path: Document path relative to the run directory.
        kind: Producer kind, ``tool`` or ``pipeline``.
        name: Tool or pipeline identifier.
        status: Run status reported by the document.
        run_id: Producer run identifier, if any.
        pipeline_run_id: Owning pipeline run identifier, when nested.
        updated_at: ISO-8601 timestamp of the last write.
        heartbeat_phase: Lifecycle phase of the writer.
        heartbeat_alive: Whether the writer is still alive.
        heartbeat_last_beat: ISO-8601 timestamp of the last beat.
        heartbeat_interval_seconds: Writer's beat interval.
        progress_completed: Completed logical work units.
        progress_total: Total logical work units.
        progress_fraction: Completion fraction in ``[0, 1]``.
        progress_step: Current step label.
        progress_current: Item being processed.
        document: Full decoded document, forwarded verbatim.

    """

    path: str
    kind: str
    name: str
    status: str
    run_id: str | None
    pipeline_run_id: str | None
    updated_at: str | None
    heartbeat_phase: str
    heartbeat_alive: bool
    heartbeat_last_beat: str | None
    heartbeat_interval_seconds: float
    progress_completed: int
    progress_total: int
    progress_fraction: float
    progress_step: str
    progress_current: str
    document: JsonObject

    def payload(self: ActivityDoc) -> JsonObject:
        """Serialize the document summary.

        Returns:
            The JSON-compatible summary, without the verbatim document.

        """
        return {
            "path": self.path,
            "kind": self.kind,
            "name": self.name,
            "status": self.status,
            "run_id": self.run_id,
            "pipeline_run_id": self.pipeline_run_id,
            "updated_at": self.updated_at,
            "heartbeat": {
                "phase": self.heartbeat_phase,
                "alive": self.heartbeat_alive,
                "last_beat": self.heartbeat_last_beat,
                "interval_seconds": self.heartbeat_interval_seconds,
            },
            "progress": {
                "completed": self.progress_completed,
                "total": self.progress_total,
                "fraction": self.progress_fraction,
                "percent": round(
                    number=self.progress_fraction * 100,
                    ndigits=1,
                ),
                "step": self.progress_step,
                "current": self.progress_current,
            },
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class RunActivity:
    """Consolidated live progress of one run.

    Attributes:
        documents: Every decoded document, pipeline first when present.
        overall_fraction: Run completion fraction in ``[0, 1]``.
        overall_step: Current step label of the run.
        overall_current: Item being processed.
        alive: Whether any document heartbeat is alive.
        stalled: Whether the newest document is older than the staleness
            budget while the run is not finished.
        updated_at: Newest ``updated_at`` across documents.
        events: Most recent activity events across documents.
        signature: Fingerprint of the consolidated view; changes when
            any document does.

    """

    documents: tuple[ActivityDoc, ...] = ()
    overall_fraction: float = 0.0
    overall_step: str = ""
    overall_current: str = ""
    alive: bool = False
    stalled: bool = False
    updated_at: str | None = None
    events: tuple[JsonObject, ...] = ()
    signature: str = ""

    def payload(self: RunActivity) -> JsonObject:
        """Serialize the consolidated view.

        Returns:
            The JSON-compatible run-activity payload.

        """
        return {
            "overall": {
                "fraction": round(number=self.overall_fraction, ndigits=4),
                "percent": round(
                    number=self.overall_fraction * 100,
                    ndigits=1,
                ),
                "step": self.overall_step,
                "current": self.overall_current,
            },
            "alive": self.alive,
            "stalled": self.stalled,
            "updated_at": self.updated_at,
            "events": json_array(items=self.events),
            "documents": json_array(
                items=[doc.payload() for doc in self.documents],
            ),
        }


def read_activity(
    *,
    run_dir: Path,
    stale_seconds: float,
    now: float | None = None,
) -> RunActivity:
    """Collect and consolidate a run's live activity documents.

    Args:
        run_dir: Run workspace on the host.
        stale_seconds: Silence after which a live run looks stalled.
        now: Current epoch seconds; wall clock when omitted.

    Returns:
        The consolidated run activity.

    """
    results: Path = run_dir / Constants.results_dir
    documents: list[ActivityDoc] = []
    if results.is_dir():
        for path in sorted(results.glob(pattern=Constants.glob)):
            if not path.is_file():
                continue
            document: ActivityDoc | None = _read_document(
                path=path,
                run_dir=run_dir,
            )
            if document is not None:
                documents.append(document)
    return _consolidate(
        documents=documents,
        stale_seconds=stale_seconds,
        now=now,
    )


def _read_document(*, path: Path, run_dir: Path) -> ActivityDoc | None:
    """Decode one activity document, tolerating malformed files.

    Args:
        path: Document path inside the run directory.
        run_dir: Run workspace root the path is reported against.

    Returns:
        The decoded document, or ``None`` when the file is unreadable or
        fails the schema check.

    """
    try:
        decoded: JsonValue = loads(s=path.read_text(encoding="utf-8"))
    except (OSError, JSONDecodeError, UnicodeDecodeError):
        return None
    raw: JsonObject | None = _identity(payload=decoded)
    if raw is None:
        return None
    heartbeat: JsonObject = _mapping(value=raw.get("heartbeat"))
    progress: JsonObject = _mapping(value=raw.get("progress"))
    try:
        relative: str = str(object=path.relative_to(run_dir))
    except ValueError:
        return None
    return ActivityDoc(
        path=relative,
        kind=str(object=raw["kind"]),
        name=str(object=raw["name"]),
        status=str(object=raw["status"]),
        run_id=_text(value=raw.get("run_id")),
        pipeline_run_id=_text(value=raw.get("pipeline_run_id")),
        updated_at=_text(value=raw.get("updated_at")),
        heartbeat_phase=_text(value=heartbeat.get("phase")) or "",
        heartbeat_alive=heartbeat.get("alive") is True,
        heartbeat_last_beat=_text(value=heartbeat.get("last_beat")),
        heartbeat_interval_seconds=_number(
            value=heartbeat.get("interval_seconds"),
            default=Constants.heartbeat_seconds,
        ),
        progress_completed=_integer(value=progress.get("completed")),
        progress_total=_integer(value=progress.get("total")),
        progress_fraction=_clamp(
            value=_number(value=progress.get("fraction"), default=0.0),
        ),
        progress_step=_text(value=progress.get("step")) or "",
        progress_current=_text(value=progress.get("current")) or "",
        document=raw,
    )


def _consolidate(
    *,
    documents: list[ActivityDoc],
    stale_seconds: float,
    now: float | None,
) -> RunActivity:
    """Merge one run's documents into a single progress view.

    A pipeline document reports the overall run when present; otherwise
    the per-tool mean fraction approximates it. ``stalled`` marks a run
    whose freshest document has gone quiet without reaching a terminal
    phase.

    Args:
        documents: Decoded documents of the run.
        stale_seconds: Silence after which a live run looks stalled.
        now: Current epoch seconds; wall clock when omitted.

    Returns:
        The consolidated run activity.

    """
    if not documents:
        return RunActivity()
    ordered: list[ActivityDoc] = sorted(
        documents,
        key=lambda doc: (doc.kind != "pipeline", doc.path),
    )
    pipeline: ActivityDoc | None = next(
        (doc for doc in ordered if doc.kind == "pipeline"),
        None,
    )
    if pipeline is not None:
        overall: float = pipeline.progress_fraction
        step: str = pipeline.progress_step
        current: str = pipeline.progress_current
    else:
        overall = sum(doc.progress_fraction for doc in ordered) / len(ordered)
        running: ActivityDoc | None = next(
            (doc for doc in ordered if doc.heartbeat_phase == "running"),
            None,
        )
        step = running.progress_step if running else ""
        current = running.progress_current if running else ""
    updated: str | None = max(
        (doc.updated_at for doc in ordered if doc.updated_at),
        default=None,
    )
    events: list[JsonObject] = _latest_events(documents=ordered)
    terminal: bool = all(
        doc.heartbeat_phase in {"finished", "interrupted", "crashed"}
        or not doc.heartbeat_alive
        for doc in ordered
    )
    heartbeat_now: float = (
        now if now is not None else datetime.now(tz=UTC).timestamp()
    )
    stalled: bool = False
    if updated is not None and not terminal:
        updated_epoch: float | None = _epoch(text=updated)
        stalled = updated_epoch is not None and (
            heartbeat_now - updated_epoch > stale_seconds
        )
    signature: str = "|".join(
        f"{doc.path}:{doc.updated_at}:{doc.status}:{doc.progress_fraction}"
        for doc in ordered
    )
    return RunActivity(
        documents=tuple(ordered),
        overall_fraction=_clamp(value=overall),
        overall_step=step,
        overall_current=current,
        alive=any(doc.heartbeat_alive for doc in ordered),
        stalled=stalled,
        updated_at=updated,
        events=tuple(events),
        signature=signature,
    )


def _latest_events(*, documents: list[ActivityDoc]) -> list[JsonObject]:
    """Gather the newest activity events across a run's documents.

    Args:
        documents: Decoded documents of the run.

    Returns:
        Up to ten most recent events, each tagged with its tool name.

    """
    collected: list[tuple[str, JsonObject]] = []
    for doc in documents:
        activity: JsonValue = doc.document.get("activity", {})
        entries: JsonValue = (
            activity.get("events") if isinstance(activity, dict) else None
        )
        for entry in entries if isinstance(entries, list) else ():
            if not isinstance(entry, dict):
                continue
            tagged: JsonObject = dict(entry)
            tagged["tool"] = doc.name
            collected.append((_text(value=entry.get("at")) or "", tagged))
    collected.sort(key=lambda pair: pair[0])
    return [event for _, event in collected[-10:]]


def _identity(*, payload: JsonValue) -> JsonObject | None:
    """Check the fixed identity keys of an activity document.

    Args:
        payload: Decoded JSON value.

    Returns:
        The value itself when it is an ``exactus/activity/v1`` document,
        otherwise ``None``.

    """
    if (
        isinstance(payload, dict)
        and payload.get("schema") == Constants.schema
        and isinstance(payload.get("kind"), str)
        and isinstance(payload.get("name"), str)
        and isinstance(payload.get("status"), str)
    ):
        return payload
    return None


def _epoch(*, text: str) -> float | None:
    """Parse an ISO-8601 timestamp to epoch seconds.

    Args:
        text: Timestamp text, tolerating a trailing ``Z``.

    Returns:
        Epoch seconds, or ``None`` when the text does not parse.

    """
    try:
        parsed: datetime = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.timestamp()


def _mapping(*, value: JsonValue) -> JsonObject:
    """Return a JSON object, or an empty one for other types.

    Args:
        value: Decoded JSON value.

    Returns:
        The object, or an empty dictionary.

    """
    return value if isinstance(value, dict) else {}


def _text(*, value: JsonValue) -> str | None:
    """Return a JSON value as text, or ``None`` for other types.

    Args:
        value: Decoded JSON value.

    Returns:
        The string value, or ``None``.

    """
    return value if isinstance(value, str) else None


def _integer(*, value: JsonValue) -> int:
    """Return a JSON value as an integer, rejecting booleans.

    Args:
        value: Decoded JSON value.

    Returns:
        The integer value, or ``0``.

    """
    return (
        value if isinstance(value, int) and not isinstance(value, bool) else 0
    )


def _number(*, value: JsonValue, default: float) -> float:
    """Return a JSON value as a float, rejecting booleans.

    Args:
        value: Decoded JSON value.
        default: Fallback for a non-numeric value.

    Returns:
        The numeric value, or ``default``.

    """
    return (
        float(value)
        if isinstance(value, int | float) and not isinstance(value, bool)
        else default
    )


def _clamp(*, value: float) -> float:
    """Bound a fraction to ``[0, 1]``.

    Args:
        value: Unbounded fraction.

    Returns:
        The value clamped into the unit interval.

    """
    return min(max(value, 0.0), 1.0)
