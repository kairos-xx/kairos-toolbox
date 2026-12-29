# Copyright (c) 2026 Project contributors.
"""Render a simulated multi-file transfer on vapour's progress board.

Vapour moves files to remote storage providers through a shared
progress UI.  That UI is pure: a :class:`RenderBoard` snapshot in,
formatted terminal rows out — provider code never touches escape
sequences directly.

This example plays a three-file batch through three snapshots —
starting, mid-flight, finished — via :func:`render_dashboard`, the same
function the real transfer loop calls once per refresh.  It also
demonstrates the standalone formatters
(:func:`format_bytes`/:func:`format_speed`/:func:`format_duration`)
the CLI uses for one-line summaries.
"""

from __future__ import annotations

from sys import stdout

from tools.vapour.progress import (
    DashboardStyle,
    ProgressTrack,
    RenderBoard,
    format_bytes,
    format_duration,
    format_speed,
    render_dashboard,
)


def _line(*, text: str) -> None:
    """Write one example output line.

    Args:
        text: Line body to write.

    """
    _ = stdout.write(text + "\n")


def _board(*, frame: list[tuple[str, int, int, float, bool]]) -> RenderBoard:
    """Assemble one dashboard snapshot from compact per-track tuples.

    Args:
        frame: ``(name, size, done, speed, active)`` for every track.

    Returns:
        A render-ready board with aggregate totals derived.

    """
    tracks: list[ProgressTrack] = [
        ProgressTrack(
            index=index,
            name=name,
            size=size,
            done=done,
            speed=speed,
            active=active,
            complete=done >= size,
        )
        for index, (name, size, done, speed, active) in enumerate(
            iterable=frame,
        )
    ]
    # The board's aggregate row: bytes moved so far, total when known,
    # current and average throughput across the batch.
    return RenderBoard(
        aggregate_done=sum(track.done for track in tracks),
        aggregate_total=sum(track.size or 0 for track in tracks),
        instantaneous=sum(track.speed for track in tracks),
        average=sum(track.speed for track in tracks)
        / max(
            1,
            sum(1 for track in tracks if track.active),
        ),
        tracks=tuple(tracks),
        capacity=4,
        # ``initial`` draws the full frame.  A live transfer loop passes
        # initial=True once, then re-renders in place with cursor moves;
        # this example draws every snapshot fully so each stays readable.
        initial=True,
    )


def main() -> int:
    """Run the progress-board demonstration.

    Returns:
        Exit status.

    """
    _line(text="== Vapour: transfer dashboard ==")
    _line(
        text=(
            f"formatters: {format_bytes(value=41_943_040)} at "
            f"{format_speed(value=1_048_576)} "
            f"eta {format_duration(seconds=12.4)}"
        ),
    )
    mib: int = 1024 * 1024
    style: DashboardStyle = DashboardStyle(ansi=False, unicode=False)
    # Three ticks of one batch: upload starts, mid-flight, all done.
    frames: list[list[tuple[str, int, int, float, bool]]] = [
        [
            ("backup-01.tar", 40 * mib, 0, 0.0, True),
            ("backup-02.tar", 24 * mib, 0, 0.0, False),
            ("backup-03.tar", 16 * mib, 0, 0.0, False),
        ],
        [
            ("backup-01.tar", 40 * mib, 28 * mib, 3.5 * mib, True),
            ("backup-02.tar", 24 * mib, 6 * mib, 2.0 * mib, True),
            ("backup-03.tar", 16 * mib, 0, 0.0, False),
        ],
        [
            ("backup-01.tar", 40 * mib, 40 * mib, 0.0, False),
            ("backup-02.tar", 24 * mib, 24 * mib, 0.0, False),
            ("backup-03.tar", 16 * mib, 16 * mib, 0.0, False),
        ],
    ]
    for tick, frame in enumerate(iterable=frames):
        _line(text=f"--- tick {tick} ---")
        _ = render_dashboard(
            board=_board(frame=frame),
            style=style,
            stream=stdout,
            columns=80,
        )
    return 0
