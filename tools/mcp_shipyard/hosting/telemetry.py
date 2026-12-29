"""Machine telemetry: host resources, queue depth and container count.

A ``TelemetrySource`` measures the host; ``PsutilTelemetry`` implements it
with ``psutil`` plus an injected counter for live job containers. A
``TelemetrySampler`` daemon thread records one sample every configured
interval into the monitor store.
"""

from __future__ import annotations

from os import getloadavg
from threading import Event, Thread
from time import monotonic
from typing import TYPE_CHECKING, Final, Protocol, final

from psutil import cpu_percent, disk_usage, net_io_counters, virtual_memory

from mcp_shipyard.hosting.models import TelemetrySample

if TYPE_CHECKING:
    from collections.abc import Callable

    from mcp_shipyard.hosting.monitor import MonitorStore


@final
class Constants:
    """Fixed values of telemetry sampling.

    Attributes:
        name: Sampler thread name.
        stop_join_seconds: Longest join wait during shutdown.
        trim_every: Samples between retention trims.

    """

    name: Final[str] = "shipyard-telemetry"
    stop_join_seconds: Final[float] = 10.0
    trim_every: Final[int] = 60


class TelemetrySource(Protocol):
    """Measures one host sample."""

    def sample(self) -> TelemetrySample:
        """Measure the host right now.

        Returns:
            The current telemetry sample.

        """
        ...


@final
class PsutilTelemetry:
    """Host telemetry measured with ``psutil``."""

    def __init__(
        self,
        *,
        disk_path: str,
        container_count: Callable[[], int],
        queue_counts: Callable[[], tuple[int, int]],
        active_runs: Callable[[], int],
    ) -> None:
        """Wire the metric providers.

        Args:
            disk_path: Path whose volume utilization is measured.
            container_count: Live job-container count.
            queue_counts: ``(queued, running)`` job counts.
            active_runs: Runs with a live activity heartbeat.

        """
        self._disk_path: str = disk_path
        self._container_count: Callable[[], int] = container_count
        self._queue_counts: Callable[[], tuple[int, int]] = queue_counts
        self._active_runs: Callable[[], int] = active_runs
        self._last_net: tuple[float, int, int] | None = None

    def sample(self) -> TelemetrySample:
        """Measure the host right now.

        Returns:
            The current telemetry sample.

        """
        cpu: float = cpu_percent(interval=None)
        memory: float = virtual_memory().percent
        try:
            disk: float = disk_usage(path=self._disk_path).percent
        except OSError:
            disk = 0.0
        try:
            load1: float | None = getloadavg()[0]
        except OSError:
            load1 = None
        sent_bps, recv_bps = self._net_rates()
        queued, running = self._queue_counts()
        return TelemetrySample(
            cpu_percent=cpu,
            memory_percent=memory,
            disk_percent=disk,
            load1=load1,
            net_sent_bps=sent_bps,
            net_recv_bps=recv_bps,
            jobs_queued=queued,
            jobs_running=running,
            containers=self._safe_count(fn=self._container_count),
            runs_active=self._safe_count(fn=self._active_runs),
        )

    @staticmethod
    def _safe_count(*, fn: Callable[[], int]) -> int:
        """Call a count provider, tolerating failures.

        Args:
            fn: Count provider.

        Returns:
            The count, or ``0`` when the provider failed.

        """
        try:
            return fn()
        except (OSError, RuntimeError):
            return 0

    def _net_rates(self) -> tuple[float, float]:
        """Compute network throughput since the previous sample.

        Returns:
            ``(sent, received)`` bytes per second; ``(0, 0)`` on the
            first call or a counter reset.

        """
        now: float = monotonic()
        current: tuple[float, int, int] = (
            now,
            (counters := net_io_counters()).bytes_sent,
            counters.bytes_recv,
        )
        previous: tuple[float, int, int] | None = self._last_net
        self._last_net = current
        if previous is None:
            return 0.0, 0.0
        elapsed: float = current[0] - previous[0]
        if elapsed <= 0:
            return 0.0, 0.0
        sent: float = max(0, current[1] - previous[1]) / elapsed
        recv: float = max(0, current[2] - previous[2]) / elapsed
        return sent, recv


@final
class TelemetrySampler:
    """Record telemetry into the monitor on a daemon thread."""

    def __init__(
        self,
        *,
        source: TelemetrySource,
        monitor: MonitorStore,
        interval_seconds: float,
        max_telemetry: int,
        max_accesses: int,
    ) -> None:
        """Configure the sampler.

        Args:
            source: Metric provider.
            monitor: Store receiving the samples.
            interval_seconds: Seconds between samples.
            max_telemetry: Telemetry rows kept by periodic trims.
            max_accesses: Access rows kept by periodic trims.

        """
        self._source: TelemetrySource = source
        self._monitor: MonitorStore = monitor
        self._interval: float = interval_seconds
        self._max_telemetry: int = max_telemetry
        self._max_accesses: int = max_accesses
        self._stop: Event = Event()
        self._thread: Thread | None = None
        self._samples: int = 0

    def start(self) -> None:
        """Launch the sampling loop on a daemon thread."""
        if self._thread is not None:
            return
        self._thread = Thread(
            target=self._loop,
            name=Constants.name,
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        """Signal the loop to leave and wait briefly for it."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=Constants.stop_join_seconds)
            self._thread = None

    def _loop(self) -> None:
        """Sample, record and periodically trim until stopped."""
        while not self._stop.is_set():
            sample: TelemetrySample = self._source.sample()
            _ = self._monitor.record_telemetry(payload=sample.payload())
            self._samples += 1
            if self._samples % Constants.trim_every == 0:
                self._monitor.trim(
                    max_accesses=self._max_accesses,
                    max_telemetry=self._max_telemetry,
                )
            _ = self._stop.wait(timeout=self._interval)
