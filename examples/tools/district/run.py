# Copyright (c) 2026 Project contributors.
"""Record process samples in the District activity store and query them.

This example shows the heart of District's observability plane: the
:class:`ActivityStore`, a SQLite-backed time-series store for process
samples.  :class:`ProcessSample` rows are written with a stable
:class:`ProcessKey` (session + pid + start token), then read back two
ways:

* ``tree()`` — the newest observation per process in a time window,
  which is what the dashboard's process table renders;
* ``series()`` — bounded min/max buckets for one metric of one process,
  which is what the dashboard's sparkline charts render.

All data is synthetic and lands beside the example's own
``artifacts/`` mirror directory.
"""

from __future__ import annotations

from pathlib import Path
from shutil import rmtree
from sys import stdout
from typing import Final, final

from tools.district.activity_model import (
    ActivityMetric,
    ActivityQuery,
    ProcessKey,
    ProcessSample,
    ProcessState,
)
from tools.district.activity_store import ActivityStore


@final
class Constants:
    """Group module-level constants.

    Attributes:
        artifacts: Grouped module constant.

    """

    artifacts: Final[Path] = (
        Path(__file__).resolve().parents[3]
        / "artifacts"
        / "examples"
        / "tools"
        / "district"
    )


def _line(*, text: str) -> None:
    """Write one example output line.

    Args:
        text: Line body to write.

    """
    _ = stdout.write(text + "\n")


def _sample(
    *,
    key: ProcessKey,
    t_ms: int,
    cpu_milli: int,
    rss_mib: int,
    state: ProcessState,
) -> ProcessSample:
    """Build one process sample with only the fields a chart needs.

    Args:
        key: Stable identity of the sampled process.
        t_ms: Observation timestamp in milliseconds.
        cpu_milli: CPU usage in milli-cores.
        rss_mib: Resident memory in MiB.
        state: Lifecycle state at observation time.

    Returns:
        One store-ready process sample.

    """
    mebibyte: int = 1024 * 1024
    return ProcessSample(
        key=key,
        session_id="sess-example-01",
        parent_pid=1,
        name="example-agent",
        command="agent --serve example",
        t_ms=t_ms,
        cpu_milli=cpu_milli,
        rss_bytes=rss_mib * mebibyte,
        vms_bytes=rss_mib * mebibyte * 2,
        read_bytes=8 * mebibyte,
        write_bytes=2 * mebibyte,
        connections=("10.1.2.3:443",),
        listening_ports=(8787,),
        state=state,
    )


def main() -> int:
    """Run the activity-store demonstration.

    Returns:
        Exit status.

    """
    _line(text="== District: activity store ==")
    store_dir: Path = Constants.artifacts
    rmtree(path=store_dir, ignore_errors=True)
    store_dir.mkdir(parents=True, exist_ok=True)
    db_path: Path = store_dir / "activity.db"
    store: ActivityStore = ActivityStore(path=db_path)
    key: ProcessKey = ProcessKey(
        session_uuid="uuid-example",
        pid=4242,
        started_token="boot" + "-0",
    )
    samples: list[ProcessSample] = [
        _sample(
            key=key,
            t_ms=index * 1000,
            cpu_milli=120 + index * 80,
            rss_mib=64 + index * 8,
            state=ProcessState.running,
        )
        for index in range(4)
    ]
    samples.append(
        _sample(
            key=key,
            t_ms=4000,
            cpu_milli=0,
            rss_mib=0,
            state=ProcessState.exited,
        ),
    )
    store.write(samples=tuple(samples))
    _line(text=f"wrote {len(samples)} samples to {db_path}")
    window: ActivityQuery = ActivityQuery(from_ms=0, to_ms=10000)
    rows: tuple[dict[str, str | int | list[str] | list[int]], ...] = (
        store.tree(query=window)
    )
    _line(text=f"tree(): {len(rows)} process(es), newest observation:")
    for row in rows:
        _line(
            text=(
                f"  "
                f"{row.get('name')}"
                f" state="
                f"{row.get('state')}"
                f" cpu_milli="
                f"{row.get('cpuMilli')}"
            ),
        )
    series: tuple[dict[str, int], ...] = store.series(
        key=key.value,
        metric=ActivityMetric.cpu,
        query=window,
    )
    _line(text=f"series(cpu): {len(series)} bucket(s)")
    for bucket in series:
        _line(text=f"  {bucket}")
    return 0
