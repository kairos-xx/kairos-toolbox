# Copyright (c) 2026 Project contributors.
"""Tests for the shared vapour progress model and renderers."""

from __future__ import annotations

from dataclasses import replace
from inspect import isabstract
from io import StringIO
from typing import TYPE_CHECKING, Final, TypedDict, final

from vapour.progress import (
    Ansi,
    AnsiProgressRenderer,
    BarState,
    DashboardStyle,
    LineProgressRenderer,
    ProgressRenderer,
    ProgressTrack,
    RenderBoard,
    RowState,
    TransferJob,
    TransferWorker,
    Widths,
    bar,
    format_bytes,
    format_duration,
    format_speed,
    paint,
    render_dashboard,
    responsive_widths,
    row,
    speed_row,
    widths_for,
)

from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Unpack


@final
class Constants:
    """Group module-level constants.

    Attributes:
        widths: Grouped module constant.
        bar_min: Grouped module constant.
        bar_max: Grouped module constant.
        bar_cap: Grouped module constant.

    """

    widths: Final[Widths] = Widths(label=8, percent=7, size=8, speed=11, eta=9)
    bar_min: Final[int] = 5
    bar_max: Final[int] = 30
    bar_cap: Final[int] = 10


class _TrackFields(TypedDict, total=False):
    """Keyword overrides accepted by ``_track``.

    Attributes:
        index: Row index.
        name: Display name.
        size: Total bytes or ``None`` when unknown.
        done: Transferred bytes.
        speed: Current bytes per second.
        active: Whether the transfer is in flight.
        complete: Whether the transfer finished.
        failed: Whether the transfer failed.
        indeterminate: Whether progress lacks a measurable total.
        direction: Row marker direction.
        intervals: Completed byte ranges for segmented bars.

    """

    index: int
    name: str
    size: int | None
    done: int
    speed: float
    active: bool
    complete: bool
    failed: bool
    indeterminate: bool
    direction: str
    intervals: tuple[tuple[int, int], ...]


class _BoardFields(TypedDict, total=False):
    """Keyword overrides accepted by ``_board``.

    Attributes:
        aggregate_done: Bytes transferred across all tracks.
        aggregate_total: Total bytes or ``None`` when unknown.
        instantaneous: Current aggregate bytes per second.
        average: Mean aggregate bytes per second.
        tracks: Per-file snapshots.
        capacity: Worker slots available.
        initial: Whether this is the first frame.

    """

    aggregate_done: int
    aggregate_total: int | None
    instantaneous: float
    average: float
    tracks: tuple[ProgressTrack, ...]
    capacity: int
    initial: bool


def _track(**kwargs: Unpack[_TrackFields]) -> ProgressTrack:
    """Build a track with deterministic defaults.

    Args:
        **kwargs: Field overrides.

    Returns:
        Configured progress track.

    """
    fields: _TrackFields = {
        "index": 0,
        "name": "file.bin",
        "size": 100,
        "done": 50,
        "speed": 10.0,
        "active": True,
    }
    fields.update(kwargs)
    return ProgressTrack(**fields)


def _board(**kwargs: Unpack[_BoardFields]) -> RenderBoard:
    """Build a board with deterministic defaults.

    Args:
        **kwargs: Field overrides.

    Returns:
        Configured render board.

    """
    fields: _BoardFields = {
        "aggregate_done": 50,
        "aggregate_total": 100,
        "instantaneous": 10.0,
        "average": 10.0,
        "tracks": (_track(),),
        "capacity": 1,
        "initial": True,
    }
    fields.update(kwargs)
    return RenderBoard(**fields)


def _clock() -> float:
    """Return a fixed monotonic timestamp.

    Returns:
        Fixed clock reading.

    """
    return 60.0


def _style(*, ansi: bool, unicode: bool) -> DashboardStyle:
    """Build a dashboard style with deterministic defaults.

    Args:
        ansi: ANSI styling flag.
        unicode: Glyph flag.

    Returns:
        Configured dashboard style.

    """
    return DashboardStyle(
        ansi=ansi,
        unicode=unicode,
        bar_width=Constants.bar_cap,
        refresh_interval=1.0,
        clock=_clock,
    )


def test_format_bytes_steps_through_units() -> None:
    """IEC unit formatting covers bytes through tebibytes."""
    expect(actual=format_bytes(value=0), expected="0.0 B")
    expect(actual=format_bytes(value=1023), expected="1023.0 B")
    expect(actual=format_bytes(value=1024), expected="1.0 KiB")
    expect(actual=format_bytes(value=1536), expected="1.5 KiB")
    expect(actual=format_bytes(value=1 << 20), expected="1.0 MiB")
    expect(actual=format_bytes(value=1 << 30), expected="1.0 GiB")
    expect(actual=format_bytes(value=1 << 40), expected="1.0 TiB")
    expect(actual=format_bytes(value=1 << 50), expected="1024.0 TiB")


def test_format_speed_and_duration() -> None:
    """Speed and ETA formatting cover edge values."""
    expect(actual=format_speed(value=-5.0), expected="0.0 B/s")
    expect(actual=format_speed(value=1536.0), expected="1.5 KiB/s")
    expect(actual=format_duration(seconds=None), expected="--:--")
    expect(actual=format_duration(seconds=-3), expected="00:00")
    expect(actual=format_duration(seconds=75), expected="01:15")
    expect(actual=format_duration(seconds=3900), expected="1:05:00")


def test_widths_for_covers_labels_sizes_and_workers() -> None:
    """Column widths fit the longest label, size, and worker tag."""
    widths: Widths = widths_for(
        labels=("TOTAL", "very-long-filename.bin"),
        sizes=(100, None, 2048),
        workers=12,
    )
    expect(actual=widths.label, expected=len("very-long-filename.bin"))
    expect(actual=widths.percent, expected=len("100.00%"))
    expect(actual=widths.size, expected=len(format_bytes(value=2148)))
    expect(actual=widths.eta, expected=len("999:59:59"))
    empty: Widths = widths_for(labels=(), sizes=(), workers=1)
    expect(actual=empty.size, expected=len(format_bytes(value=0)))


def test_paint_respects_ansi_flag() -> None:
    """Styling wraps text only when ANSI output is enabled."""
    expect(actual=paint(text="x", style=Ansi.BOLD, ansi=False), expected="x")
    styled: str = paint(text="x", style=Ansi.BOLD, ansi=True)
    check(
        condition=styled.startswith(Ansi.BOLD) and styled.endswith(Ansi.RESET),
        reason="ansi mode must wrap text in SGR codes",
    )


def test_bar_determinate_indeterminate_and_intervals() -> None:
    """Bars render ratios, pulses, and segmented intervals."""
    state: BarState = BarState(
        ratio=0.5,
        aggregate=False,
        idle=False,
        complete=False,
        indeterminate=False,
        frame=0,
        intervals=(),
        total=100,
    )
    plain: str = bar(
        state=state,
        ansi=False,
        unicode=False,
        bar_width=Constants.bar_cap,
    )
    expect(actual=plain, expected="[=====-----]")
    pulse: str = bar(
        state=replace(state, indeterminate=True, frame=5),
        ansi=False,
        unicode=True,
        bar_width=Constants.bar_cap,
    )
    check(
        condition="━" in pulse and "╸" in pulse,
        reason="indeterminate bars must pulse with unicode cells",
    )
    segmented: str = bar(
        state=replace(state, intervals=((0, 50), (90, 100))),
        ansi=False,
        unicode=False,
        bar_width=Constants.bar_cap,
    )
    expect(actual=segmented, expected="[======---=]")


def test_row_markers_and_direction() -> None:
    """Row markers reflect aggregate, complete, idle, and direction."""
    states: list[tuple[RowState, str]] = [
        (
            RowState(
                label="f",
                done=1,
                total=2,
                speed=1.0,
                widths=Constants.widths,
                aggregate=True,
            ),
            "◆",
        ),
        (
            RowState(
                label="f",
                done=1,
                total=2,
                speed=1.0,
                widths=Constants.widths,
                complete=True,
            ),
            "✓",
        ),
        (
            RowState(
                label="f",
                done=1,
                total=2,
                speed=1.0,
                widths=Constants.widths,
                idle=True,
            ),
            "·",
        ),
        (
            RowState(
                label="f",
                done=1,
                total=2,
                speed=1.0,
                widths=Constants.widths,
                direction="up",
            ),
            "↑",
        ),
        (
            RowState(
                label="f",
                done=1,
                total=2,
                speed=1.0,
                widths=Constants.widths,
            ),
            "↓",
        ),
    ]
    for state, marker in states:
        rendered: str = row(
            state=state,
            ansi=False,
            unicode=False,
            bar_width=Constants.bar_min,
        )
        check(
            condition=rendered.startswith(marker),
            reason=f"row must start with {marker} for {state}",
        )
    unknown: str = row(
        state=RowState(
            label="f",
            done=1,
            total=None,
            speed=1.0,
            widths=Constants.widths,
            indeterminate=True,
        ),
        ansi=False,
        unicode=False,
        bar_width=Constants.bar_min,
    )
    check(
        condition="--.--%" in unknown and "unknown" in unknown,
        reason="unknown totals must render indeterminate placeholders",
    )


def test_speed_row_pairs_instant_and_average() -> None:
    """The speed row shows both throughput values."""
    rendered: str = speed_row(
        instantaneous=2048.0,
        average=1024.0,
        widths=Constants.widths,
        ansi=False,
    )
    check(
        condition="2.0 KiB/s" in rendered and "1.0 KiB/s" in rendered,
        reason="speed row must pair instant and average throughput",
    )


def test_responsive_widths_clamps_label_and_bar() -> None:
    """Responsive widths shrink the label and bar for narrow columns."""
    base: Widths = widths_for(
        labels=("a-very-long-filename.ext",),
        sizes=(1 << 30,),
        workers=4,
    )
    responsive: Widths
    effective: int
    responsive, effective = responsive_widths(
        base=base,
        columns=60,
        bar_width=Constants.bar_max,
    )
    check(
        condition=responsive.label <= base.label,
        reason="narrow columns must not widen the label column",
    )
    check(
        condition=Constants.bar_min <= effective <= Constants.bar_max,
        reason="bar width must stay inside the 5..30 clamp",
    )


def test_render_dashboard_frames() -> None:
    """Dashboard frames emit ANSI redraws and static fallbacks."""
    stream: StringIO = StringIO()
    used: int = render_dashboard(
        board=_board(initial=True),
        style=_style(ansi=True, unicode=True),
        stream=stream,
        columns=80,
    )
    first: str = stream.getvalue()
    check(
        condition="TOTAL" in first and "SPEED" in first,
        reason="initial frame must draw the total and speed rows",
    )
    check(
        condition=used <= Constants.bar_cap,
        reason="effective bar width must not exceed the configured cap",
    )
    render_dashboard(
        board=_board(initial=False),
        style=_style(ansi=True, unicode=True),
        stream=stream,
        columns=80,
    )
    check(
        condition="\x1b[3A" in stream.getvalue(),
        reason="later frames must move the cursor up one board height",
    )
    plain: StringIO = StringIO()
    render_dashboard(
        board=_board(initial=True),
        style=_style(ansi=False, unicode=False),
        stream=plain,
        columns=80,
    )
    check(
        condition="TOTAL" in plain.getvalue()
        and "\x1b" not in plain.getvalue(),
        reason="non-ansi output must be a static plain-text frame",
    )


def test_render_dashboard_orders_by_completion() -> None:
    """File rows sort by completion ratio with unknowns last."""
    stream: StringIO = StringIO()
    render_dashboard(
        board=_board(
            tracks=(
                _track(name="slow.bin", done=10, size=100),
                _track(name="fast.bin", done=90, size=100),
                _track(name="unknown.bin", size=None, done=5),
            ),
            capacity=3,
        ),
        style=_style(ansi=False, unicode=False),
        stream=stream,
        columns=200,
    )
    text: str = stream.getvalue()
    check(
        condition=text.index("fast.bin")
        < text.index("slow.bin")
        < text.index("unknown.bin"),
        reason="rows must sort by completion ratio, unknown sizes last",
    )


def test_ansi_renderer_close_and_detection() -> None:
    """The stateful renderer writes frames and resets styling on close."""
    stream: StringIO = StringIO()
    renderer: AnsiProgressRenderer = AnsiProgressRenderer(
        stream=stream,
        style=_style(ansi=True, unicode=False),
    )
    renderer.render(board=_board())
    renderer.render(board=_board(initial=False))
    renderer.close()
    check(
        condition=stream.getvalue().endswith(Ansi.RESET),
        reason="close must reset terminal styling",
    )
    expect(actual=renderer.ansi, expected=True)


def test_line_renderer_streams_progress_lines() -> None:
    """The line renderer emits aggregate snapshots without ANSI."""
    stream: StringIO = StringIO()
    renderer: LineProgressRenderer = LineProgressRenderer(stream=stream)
    renderer.render(board=_board())
    renderer.render(board=_board(aggregate_total=None))
    renderer.close()
    text: str = stream.getvalue()
    check(
        condition="50.0% 50.0 B/100.0 B 10.0 B/s" in text,
        reason="line output must show percent, bytes, and speed",
    )
    check(
        condition="unknown" in text and "\x1b" not in text,
        reason="unknown totals must stay plain and ansi-free",
    )


def test_transfer_worker_and_renderer_contracts() -> None:
    """Abstract workers and renderers define the reusable API."""
    check(
        condition=isabstract(object=ProgressRenderer),
        reason="ProgressRenderer must stay abstract",
    )
    check(
        condition=isabstract(object=TransferWorker),
        reason="TransferWorker must stay abstract",
    )

    class EchoWorker(TransferWorker[ProgressTrack]):
        """Emit a track carrying the job payload.

        Attributes:
            emitted: Tracks the worker produced.

        """

        def __init__(self) -> None:
            """Prepare the emitted-track record."""
            self.emitted: list[ProgressTrack] = []

        def run(
            self,
            *,
            job: TransferJob,
            emit: Callable[[ProgressTrack], None],
        ) -> ProgressTrack:
            """Echo the job through the emit callback.

            Args:
                job: Unit of transfer work.
                emit: Track update callback.

            Returns:
                The emitted track.

            """
            track: ProgressTrack = ProgressTrack(
                index=job.index,
                name=job.name,
                size=job.size,
                direction=job.direction,
            )
            self.emitted.append(track)
            emit(track)
            return track

    class CaptureRenderer(ProgressRenderer):
        """Collect rendered boards for assertions."""

        def __init__(self) -> None:
            """Prepare the board sink."""
            self.boards: list[RenderBoard] = []

        def render(self, *, board: RenderBoard) -> None:
            """Store one board.

            Args:
                board: Snapshot to store.

            """
            self.boards.append(board)

        def close(self) -> None:
            """Close the sink without side effects."""

    updates: list[ProgressTrack] = []
    worker: EchoWorker = EchoWorker()
    result: ProgressTrack = worker.run(
        job=TransferJob(
            index=0,
            name="up.bin",
            size=10,
            direction="up",
            payload={"remote": "backups/up.bin"},
        ),
        emit=updates.append,
    )
    check(
        condition=result.direction == "up"
        and updates[0].direction == "up"
        and worker.emitted == [result],
        reason="upload workers must emit tracks with direction up",
    )
    renderer: CaptureRenderer = CaptureRenderer()
    renderer.render(board=_board())
    renderer.close()
    expect(actual=len(renderer.boards), expected=1)


def test_track_and_job_defaults() -> None:
    """Dataclass defaults keep tracks and jobs direction-aware."""
    track: ProgressTrack = ProgressTrack(index=0, name="f")
    expect(actual=track.direction, expected="down")
    expect(actual=track.intervals, expected=())
    job: TransferJob = TransferJob(index=1, name="j", direction="up")
    expect(actual=job.direction, expected="up")
    board: RenderBoard = _board()
    expect(actual=board.capacity, expected=1)
    expect(actual=Ansi.RESET, expected="\x1b[0m")
