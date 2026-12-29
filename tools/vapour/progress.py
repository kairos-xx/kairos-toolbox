"""Shared transfer-progress model and terminal renderers.

Backend-neutral progress abstractions extracted from the Arach downloader
so any tool can drive the same fixed-height ANSI dashboard. Providers feed
``ProgressTrack`` snapshots; renderers turn them into terminal output or
plain log lines. ``TransferJob`` and ``TransferWorker`` formalize the
direction-neutral transfer contract: a job may move bytes up or down.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, replace
from os import environ
from shutil import get_terminal_size
from sys import modules
from time import monotonic
from typing import TYPE_CHECKING, ClassVar, Final, final

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from types import ModuleType
    from typing import TextIO


@final
class Constants:
    """Group module-level constants.

    Attributes:
        sys: Grouped module constant.
        kib: Grouped module constant.

    """

    sys: Final[ModuleType] = modules["sys"]
    kib: Final[float] = 1024.0


class Ansi:
    """Group ANSI SGR sequences.

    Attributes:
        RESET: Reset.
        BOLD: Bold.
        DIM: Dim.
        WHITE: White.
        GRAY: Gray.
        CYAN: Cyan.
        BLUE: Blue.
        GREEN: Green.
        YELLOW: Yellow.
        MAGENTA: Magenta.

    """

    RESET: ClassVar[str] = "\x1b[0m"
    BOLD: ClassVar[str] = "\x1b[1m"
    DIM: ClassVar[str] = "\x1b[2m"
    WHITE: ClassVar[str] = "\x1b[97m"
    GRAY: ClassVar[str] = "\x1b[90m"
    CYAN: ClassVar[str] = "\x1b[96m"
    BLUE: ClassVar[str] = "\x1b[94m"
    GREEN: ClassVar[str] = "\x1b[92m"
    YELLOW: ClassVar[str] = "\x1b[93m"
    MAGENTA: ClassVar[str] = "\x1b[95m"


@dataclass(frozen=True, slots=True, kw_only=True)
class Widths:
    """Fixed visible column widths for dashboard rows.

    Attributes:
        label: Label.
        percent: Percent.
        size: Size.
        speed: Speed.
        eta: Eta.

    """

    label: int
    percent: int
    size: int
    speed: int
    eta: int


@dataclass(frozen=True, slots=True, kw_only=True)
class ProgressTrack:
    """Represent one file-level transfer row shared by all tools.

    Attributes:
        index: Zero-based job position.
        name: Display label, usually the file name.
        size: Known total bytes, or None when unknown.
        done: Bytes transferred so far.
        speed: Current transfer speed in bytes per second.
        active: Whether a worker is moving this track.
        complete: Whether the track finished successfully.
        failed: Whether the track failed.
        indeterminate: Render an animated bar instead of a ratio.
        direction: ``down`` for downloads, ``up`` for uploads.
        intervals: Completed byte intervals for segmented bars.

    """

    index: int
    name: str
    size: int | None = None
    done: int = 0
    speed: float = 0.0
    active: bool = False
    complete: bool = False
    failed: bool = False
    indeterminate: bool = False
    direction: str = "down"
    intervals: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class TransferJob:
    """Describe one direction-neutral unit of transfer work.

    Attributes:
        index: Zero-based job position.
        name: Display label.
        size: Known total bytes, or None when unknown.
        direction: ``down`` for downloads, ``up`` for uploads.
        payload: Provider-defined job context.

    """

    index: int
    name: str
    size: int | None = None
    direction: str = "down"
    payload: object = None


@dataclass(frozen=True, slots=True, kw_only=True)
class RowState:
    """Bundle one dashboard row.

    Attributes:
        label: Label.
        done: Done.
        total: Total.
        speed: Speed.
        widths: Widths.
        aggregate: Aggregate.
        idle: Idle.
        complete: Complete.
        indeterminate: Indeterminate.
        direction: Direction.
        frame: Frame.
        intervals: Intervals.

    """

    label: str
    done: int
    total: int | None
    speed: float
    widths: Widths
    aggregate: bool = False
    idle: bool = False
    complete: bool = False
    indeterminate: bool = False
    direction: str = "down"
    frame: int = 0
    intervals: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class BarState:
    """Bundle one progress-bar render.

    Attributes:
        ratio: Ratio.
        aggregate: Aggregate.
        idle: Idle.
        complete: Complete.
        indeterminate: Indeterminate.
        frame: Frame.
        intervals: Intervals.
        total: Total.

    """

    ratio: float
    aggregate: bool
    idle: bool
    complete: bool
    indeterminate: bool
    frame: int
    intervals: tuple[tuple[int, int], ...]
    total: int | None


@dataclass(frozen=True, slots=True, kw_only=True)
class RenderBoard:
    """Bundle one dashboard snapshot for ``render_dashboard``.

    Attributes:
        aggregate_done: Bytes transferred across every track.
        aggregate_total: Sum of known track sizes, or None when unknown.
        instantaneous: Sum of active track speeds in bytes per second.
        average: Average transfer speed in bytes per second.
        tracks: Active per-file rows to display.
        capacity: Worker slots reserved for track rows.
        initial: Whether this is the first render of the batch.

    """

    aggregate_done: int
    aggregate_total: int | None
    instantaneous: float
    average: float
    tracks: tuple[ProgressTrack, ...]
    capacity: int
    initial: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class DashboardStyle:
    """Bundle the visual and timing knobs of one dashboard.

    Attributes:
        ansi: ANSI styling override, or None for terminal detection.
        unicode: Glyph override, or None for locale detection.
        bar_width: Maximum progress bar width.
        refresh_interval: Animation frame interval in seconds.
        clock: Monotonic clock for frames.

    """

    ansi: bool | None = None
    unicode: bool | None = None
    bar_width: int = 30
    refresh_interval: float = 0.1
    clock: Callable[[], float] = monotonic


def format_bytes(*, value: int) -> str:
    """Format bytes using IEC units.

    Args:
        value: Byte count.

    Returns:
        Human-readable size.

    Raises:
        AssertionError: If the value is negative.

    """
    amount: float = float(value)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if amount < Constants.kib or unit == "TiB":
            return f"{amount:.1f} {unit}"
        amount /= Constants.kib
    raise AssertionError


def format_speed(*, value: float) -> str:
    """Format transfer speed.

    Args:
        value: Bytes per second.

    Returns:
        Human-readable speed.

    """
    return f"{format_bytes(value=max(0, round(number=value)))}/s"


def format_duration(*, seconds: float | None) -> str:
    """Format an ETA.

    Args:
        seconds: Seconds remaining, or None when unknown.

    Returns:
        ``H:MM:SS``, ``MM:SS``, or ``--:--`` when unknown.

    """
    if seconds is None:
        return "--:--"
    remaining: int = max(0, round(number=seconds))
    hours: int
    remainder: int
    hours, remainder = divmod(remaining, 3600)
    minutes: int
    secs: int
    minutes, secs = divmod(remainder, 60)
    return (
        f"{hours}:{minutes:02d}:{secs:02d}"
        if hours
        else f"{minutes:02d}:{secs:02d}"
    )


def widths_for(
    *,
    labels: Sequence[str],
    sizes: Sequence[int | None],
    workers: int,
) -> Widths:
    """Calculate fixed visible column widths for a track set.

    Args:
        labels: Track display labels.
        sizes: Track sizes, or None when unknown.
        workers: Worker slots rendered for the ``worker N`` label.

    Returns:
        Fixed column widths for the batch.

    """
    known: tuple[int, ...] = tuple(size for size in sizes if size is not None)
    total: int = sum(known)
    largest: int = max(*known, total, 0)
    return Widths(
        label=max(
            len("TOTAL"),
            len(f"worker {workers}"),
            *(len(label) for label in labels),
        ),
        percent=len("100.00%"),
        size=len(format_bytes(value=largest)),
        speed=len("999.9 TiB/s"),
        eta=len("999:59:59"),
    )


def paint(*, text: str, style: str, ansi: bool) -> str:
    """Apply ANSI style when supported.

    Args:
        text: Text.
        style: ANSI SGR sequence.
        ansi: Whether styling is emitted.

    Returns:
        Styled or plain text.

    """
    return f"{style}{text}{Ansi.RESET}" if ansi else text


def bar(*, state: BarState, ansi: bool, unicode: bool, bar_width: int) -> str:
    """Build a determinate or animated indeterminate progress bar.

    Args:
        state: Bar inputs.
        ansi: Whether ANSI styling is emitted.
        unicode: Whether box-drawing glyphs are available.
        bar_width: Progress bar cell count.

    Returns:
        The formatted bar segment.

    """
    ratio, aggregate, idle = (state.ratio, state.aggregate, state.idle)
    complete, indeterminate, frame = (
        state.complete,
        state.indeterminate,
        state.frame,
    )
    intervals, total = (state.intervals, state.total)
    fill: str = "━" if unicode else "="
    empty: str = "─" if unicode else "-"
    left: str = "╸" if unicode else "["
    right: str = "╺" if unicode else "]"
    color: str = (
        Ansi.GREEN
        if complete
        else Ansi.CYAN
        if aggregate
        else Ansi.GRAY
        if idle
        else Ansi.BLUE
    )
    if indeterminate:
        pulse: int = max(3, min(8, bar_width // 4))
        start: int = frame % max(1, bar_width + pulse) - pulse
        pulse_cells: str = "".join(
            fill if start <= index < start + pulse else empty
            for index in range(bar_width)
        )
        body: str = paint(text=pulse_cells, style=Ansi.BOLD + color, ansi=ansi)
    elif intervals and total:
        cells_list: list[str] = [empty for _ in range(bar_width)]
        for start, end in intervals:
            first: int = min(bar_width - 1, start * bar_width // total)
            last: int = min(bar_width - 1, end * bar_width // total)
            for index in range(first, last + 1):
                cells_list[index] = fill
        cells: str = "".join(cells_list)
        body = "".join(
            paint(
                text=cell,
                style=Ansi.BOLD + color
                if cell == fill
                else Ansi.DIM + Ansi.GRAY,
                ansi=ansi,
            )
            for cell in cells
        )
    else:
        filled: int = round(number=min(max(ratio, 0.0), 1.0) * bar_width)
        body = paint(
            text=fill * filled,
            style=Ansi.BOLD + color,
            ansi=ansi,
        ) + paint(
            text=empty * (bar_width - filled),
            style=Ansi.DIM + Ansi.GRAY,
            ansi=ansi,
        )
    return (
        paint(text=left, style=Ansi.GRAY, ansi=ansi)
        + body
        + paint(text=right, style=Ansi.GRAY, ansi=ansi)
    )


def row(*, state: RowState, ansi: bool, unicode: bool, bar_width: int) -> str:
    """Format one ANSI-aware fixed-column row.

    Args:
        state: Row inputs.
        ansi: Whether ANSI styling is emitted.
        unicode: Whether box-drawing glyphs are available.
        bar_width: Progress bar cell count.

    Returns:
        The formatted row.

    """
    label, done, total, speed, widths = (
        state.label,
        state.done,
        state.total,
        state.speed,
        state.widths,
    )
    aggregate, idle, complete = (state.aggregate, state.idle, state.complete)
    indeterminate, frame, intervals = (
        state.indeterminate,
        state.frame,
        state.intervals,
    )
    ratio: float = done / total if total is not None and total > 0 else 0.0
    eta: float | None = (
        (total - done) / speed
        if speed > 0.0
        and total is not None
        and (total > 0)
        and (not indeterminate)
        else None
    )
    marker: str = (
        "◆"
        if aggregate
        else "✓"
        if complete
        else "·"
        if idle
        else "↑"
        if state.direction == "up"
        else "↓"
    )
    marker_color: str = (
        Ansi.CYAN
        if aggregate
        else Ansi.GREEN
        if complete
        else Ansi.GRAY
        if idle
        else Ansi.BLUE
    )
    label_color: str = (
        Ansi.BOLD + Ansi.WHITE
        if aggregate
        else Ansi.GREEN
        if complete
        else Ansi.GRAY
        if idle
        else Ansi.WHITE
    )
    percent: str = "--.--%" if indeterminate else f"{ratio * 100:.2f}%"
    total_text: str = "unknown" if total is None else format_bytes(value=total)
    eta_text: str = "done" if complete else format_duration(seconds=eta)
    label_width: int = widths.label
    percent_width: int = widths.percent
    size_width: int = widths.size
    speed_width: int = widths.speed
    eta_width: int = widths.eta
    return " ".join(
        (
            paint(text=marker, style=Ansi.BOLD + marker_color, ansi=ansi),
            paint(
                text=f"{label[:label_width]:<{label_width}}",
                style=label_color,
                ansi=ansi,
            ),
            paint(text="│", style=Ansi.GRAY, ansi=ansi),
            bar(
                state=BarState(
                    ratio=ratio,
                    aggregate=aggregate,
                    idle=idle,
                    complete=complete,
                    indeterminate=indeterminate,
                    frame=frame,
                    intervals=intervals,
                    total=total,
                ),
                ansi=ansi,
                unicode=unicode,
                bar_width=bar_width,
            ),
            paint(
                text=f"{percent:>{percent_width}}",
                style=Ansi.CYAN if aggregate else Ansi.BLUE,
                ansi=ansi,
            ),
            paint(text="│", style=Ansi.GRAY, ansi=ansi),
            paint(
                text=f"{format_bytes(value=done):>{size_width}}",
                style=Ansi.WHITE,
                ansi=ansi,
            ),
            paint(text="/", style=Ansi.GRAY, ansi=ansi),
            paint(
                text=f"{total_text:>{size_width}}",
                style=Ansi.WHITE,
                ansi=ansi,
            ),
            paint(text="│", style=Ansi.GRAY, ansi=ansi),
            paint(
                text=f"{format_speed(value=speed):>{speed_width}}",
                style=Ansi.YELLOW if speed > 0 else Ansi.GRAY,
                ansi=ansi,
            ),
            paint(text="│", style=Ansi.GRAY, ansi=ansi),
            paint(
                text=f"{eta_text:>{eta_width}}",
                style=Ansi.GREEN
                if complete
                else Ansi.MAGENTA
                if eta is not None
                else Ansi.GRAY,
                ansi=ansi,
            ),
        ),
    )


def speed_row(
    *,
    instantaneous: float,
    average: float,
    widths: Widths,
    ansi: bool,
) -> str:
    """Render instantaneous and average throughput on one row.

    Args:
        instantaneous: Current aggregate speed.
        average: Mean aggregate speed.
        widths: Column widths.
        ansi: Whether ANSI styling is emitted.

    Returns:
        The formatted speed row.

    """
    value_width: int = widths.speed
    return " ".join(
        (
            paint(text="↯", style=Ansi.BOLD + Ansi.YELLOW, ansi=ansi),
            paint(
                text=f"{'SPEED':<{widths.label}}",
                style=Ansi.BOLD + Ansi.WHITE,
                ansi=ansi,
            ),
            paint(text="│", style=Ansi.GRAY, ansi=ansi),
            paint(text="instant", style=Ansi.GRAY, ansi=ansi),
            paint(
                text=f"{format_speed(value=instantaneous):>{value_width}}",
                style=Ansi.YELLOW,
                ansi=ansi,
            ),
            paint(text="│", style=Ansi.GRAY, ansi=ansi),
            paint(text="average", style=Ansi.GRAY, ansi=ansi),
            paint(
                text=f"{format_speed(value=average):>{value_width}}",
                style=Ansi.CYAN,
                ansi=ansi,
            ),
        ),
    )


def responsive_widths(
    *,
    base: Widths,
    columns: int,
    bar_width: int,
) -> tuple[Widths, int]:
    """Adapt label and progress bar widths to the terminal width.

    Args:
        base: Base widths computed from the track set.
        columns: Available terminal columns.
        bar_width: Maximum progress bar width.

    Returns:
        Adjusted widths and the effective bar width.

    """
    fixed: int = (
        2 + 3 + base.percent + base.size * 2 + base.speed + base.eta + 18
    )
    available: int = max(8, columns - fixed)
    label: int = min(base.label, max(8, available // 3))
    bar: int = max(5, min(bar_width, available - label))
    return (replace(base, label=label), bar)


def render_dashboard(
    *,
    board: RenderBoard,
    style: DashboardStyle,
    stream: TextIO,
    columns: int,
    base: Widths | None = None,
) -> int:
    """Render a terminal-responsive dashboard frame.

    Args:
        board: Current batch state.
        style: Visual and timing settings; ``style.ansi`` and
            ``style.unicode`` must already be resolved booleans.
        stream: Output stream.
        columns: Available terminal columns.
        base: Precomputed column widths, or None to derive them
            from the board's tracks.

    Returns:
        The effective bar width after responsive adjustment.

    """
    tracks: tuple[ProgressTrack, ...] = board.tracks
    initial: bool = board.initial
    ansi: bool = bool(style.ansi)
    unicode: bool = bool(style.unicode)
    frame: int = round(number=style.clock() / style.refresh_interval)
    responsive: Widths
    effective_bar: int
    responsive, effective_bar = responsive_widths(
        base=base
        if base is not None
        else widths_for(
            labels=tuple(track.name for track in tracks),
            sizes=tuple(track.size for track in tracks),
            workers=board.capacity,
        ),
        columns=columns,
        bar_width=style.bar_width,
    )
    ordered: list[ProgressTrack] = sorted(
        tracks,
        key=lambda track: track.done / track.size if track.size else -1.0,
        reverse=True,
    )
    rows: list[str] = [
        row(
            state=RowState(
                label="TOTAL",
                done=board.aggregate_done,
                total=board.aggregate_total,
                speed=board.instantaneous,
                widths=responsive,
                aggregate=True,
                complete=board.aggregate_total is not None
                and board.aggregate_done == board.aggregate_total,
                indeterminate=board.aggregate_total is None,
                frame=frame,
            ),
            ansi=ansi,
            unicode=unicode,
            bar_width=effective_bar,
        ),
        speed_row(
            instantaneous=board.instantaneous,
            average=board.average,
            widths=responsive,
            ansi=ansi,
        ),
    ]
    rows.extend(
        (
            row(
                state=RowState(
                    label=track.name,
                    done=track.done,
                    total=track.size,
                    speed=track.speed,
                    widths=responsive,
                    complete=track.complete,
                    indeterminate=track.size is None or track.indeterminate,
                    direction=track.direction,
                    frame=frame + index * 3,
                    intervals=track.intervals,
                ),
                ansi=ansi,
                unicode=unicode,
                bar_width=effective_bar,
            )
            for index, track in enumerate(iterable=ordered)
        ),
    )
    rows.extend("" for _ in range(max(0, board.capacity - len(ordered))))
    height: int = 2 + board.capacity
    if ansi:
        if not initial:
            stream.write(f"\x1b[{height}A")
        stream.write("".join(f"\r\x1b[2K{row[:columns]}\n" for row in rows))
    elif initial:
        stream.write("\n".join(row[:columns] for row in rows) + "\n")
    stream.flush()
    return effective_bar


class TransferWorker[ResultT](ABC):
    """Move one transfer job in either direction.

    Implementations may stream data in (downloads) or out (uploads); the
    job's ``direction`` field selects the row marker only — it does not
    change worker semantics. ``ResultT`` is the tool-defined job result
    type.
    """

    @abstractmethod
    def run(
        self,
        *,
        job: TransferJob,
        emit: Callable[[ProgressTrack], None],
    ) -> ResultT:
        """Execute one job while emitting track updates.

        Args:
            job: Unit of transfer work.
            emit: Callback receiving ``ProgressTrack`` updates.

        Returns:
            Provider-defined job result.

        Raises:
            RuntimeError: If the job cannot complete.

        """


class ProgressRenderer(ABC):
    """Render transfer snapshots produced by any backend."""

    @abstractmethod
    def render(self, *, board: RenderBoard) -> None:
        """Draw one snapshot of the transfer batch.

        Args:
            board: Current batch state.

        """

    @abstractmethod
    def close(self) -> None:
        """Finish the rendered dashboard and release the terminal."""


class AnsiProgressRenderer(ProgressRenderer):
    """Fixed-height ANSI dashboard shared by Arach and Vapour.

    Attributes:
        ansi: Whether ANSI styling is emitted.
        unicode: Whether box-drawing glyphs are available.
        bar_width: Current progress bar width.
        stream: Output stream, ``sys.stdout`` by default.

    """

    def __init__(
        self,
        *,
        stream: TextIO | None = None,
        style: DashboardStyle | None = None,
    ) -> None:
        """Initialize the dashboard renderer.

        Args:
            stream: Output stream, ``sys.stdout`` by default.
            style: Visual and timing settings, or None for terminal
                and locale auto-detection.

        """
        self.stream: TextIO | None = stream
        target: TextIO = stream or self._stream()
        style = style or DashboardStyle()
        self.ansi: bool = (
            style.ansi
            if style.ansi is not None
            else target.isatty()
            and "NO_COLOR" not in environ
            and (environ.get("TERM", "").lower() != "dumb")
        )
        locale: str = (
            environ.get("LC_ALL")
            or environ.get("LC_CTYPE")
            or environ.get("LANG", "")
        )
        self.unicode: bool = (
            style.unicode
            if style.unicode is not None
            else target.isatty() and locale.upper() not in {"C", "POSIX"}
        )
        self.bar_width: int = style.bar_width
        self.refresh_interval: float = style.refresh_interval
        self.clock: Callable[[], float] = style.clock

    def render(self, *, board: RenderBoard) -> None:
        """Render a terminal-responsive dashboard.

        Args:
            board: Current batch state.

        """
        self.bar_width = render_dashboard(
            board=board,
            style=DashboardStyle(
                ansi=self.ansi,
                unicode=self.unicode,
                bar_width=self.bar_width,
                refresh_interval=self.refresh_interval,
                clock=self.clock,
            ),
            stream=self.stream or self._stream(),
            columns=max(40, get_terminal_size(fallback=(120, 24)).columns - 1),
        )

    def close(self) -> None:
        """Reset terminal styling after the final frame."""
        stream: TextIO = self.stream or self._stream()
        stream.write(Ansi.RESET if self.ansi else "")
        stream.flush()

    @staticmethod
    def _stream() -> TextIO:
        """Resolve the standard output stream at call time.

        Returns:
            The current ``sys.stdout``.

        """
        return Constants.sys.stdout


class LineProgressRenderer(ProgressRenderer):
    """Emit one plain progress line per snapshot for non-terminal output.

    Attributes:
        stream: Output stream, ``sys.stderr`` by default.

    """

    def __init__(self, *, stream: TextIO | None = None) -> None:
        """Initialize the line renderer.

        Args:
            stream: Output stream, ``sys.stderr`` by default.

        """
        self.stream: TextIO | None = stream

    def render(self, *, board: RenderBoard) -> None:
        """Write one aggregate progress line.

        Args:
            board: Current batch state.

        """
        total: str = (
            format_bytes(value=board.aggregate_total)
            if board.aggregate_total is not None
            else "unknown"
        )
        percent: str = (
            f"{100.0 * board.aggregate_done / board.aggregate_total:.1f}%"
            if board.aggregate_total
            else "--.-%"
        )
        stream: TextIO = self.stream or Constants.sys.stderr
        stream.write(
            f"{percent} {format_bytes(value=board.aggregate_done)}/{total} {
                format_speed(value=board.instantaneous)
            }\n",
        )
        stream.flush()

    def close(self) -> None:
        """Emit nothing extra for line output."""
