"""Embedded job worker: lease queued runs and execute them in Docker.

One daemon thread loops ``tools.conjure.job_worker.run_next`` so every
queued run becomes a hardened container whose workspace is the run's
upload directory mounted read-write at ``/workspace``.
"""

from __future__ import annotations

from threading import Event, Thread
from typing import TYPE_CHECKING, Final, final

from tools.conjure.job_store import Capacity
from tools.conjure.job_worker import (
    Executor,
    SubprocessExecutor,
    WorkerSettings,
    run_next,
)

if TYPE_CHECKING:
    from mcp_shipyard.hosting.settings import HostingSettings
    from tools.conjure.job_store import JobStore


@final
class Constants:
    """Fixed values of the embedded worker.

    Attributes:
        idle_seconds: Pause between polls when the queue is empty.
        name: Worker identity recorded on leases.
        stop_join_seconds: Longest join wait during shutdown.

    """

    idle_seconds: Final[float] = 0.25
    name: Final[str] = "shipyard-worker"
    stop_join_seconds: Final[float] = 10.0


@final
class WorkerThread:
    """Run the embedded job worker on a daemon thread."""

    def __init__(
        self,
        *,
        store: JobStore,
        settings: HostingSettings,
        executor: Executor | None = None,
    ) -> None:
        """Configure the worker.

        Args:
            store: Durable job queue.
            settings: Resolved service configuration.
            executor: Command runner; subprocesses when omitted.

        """
        self._store: JobStore = store
        self._settings: HostingSettings = settings
        self._executor: Executor = executor or SubprocessExecutor()
        self._stop: Event = Event()
        self._thread: Thread | None = None

    def worker_settings(self: WorkerThread) -> WorkerSettings:
        """Build the conjure worker configuration.

        Returns:
            Settings matching the service's resources and uploads root.

        """
        settings: HostingSettings = self._settings
        return WorkerSettings(
            name=Constants.name,
            capacity=Capacity(
                cpus=settings.cpus,
                memory_mb=settings.memory_mb,
                arch=settings.arch,
            ),
            docker_command=(settings.docker_executable,),
            artifacts_root=settings.artifacts_root,
            lease_seconds=settings.lease_seconds,
            run_timeout=settings.run_timeout_seconds,
            require_pinned=settings.require_pinned,
            uploads_root=settings.uploads_root,
            pids=settings.pids,
        )

    def start(self: WorkerThread) -> None:
        """Launch the worker loop on a daemon thread."""
        if self._thread is not None:
            return
        self._thread = Thread(
            target=self._loop,
            name=Constants.name,
            daemon=True,
        )
        self._thread.start()

    def stop(self: WorkerThread) -> None:
        """Signal the loop to leave and wait briefly for it."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=Constants.stop_join_seconds)
            self._thread = None

    def _loop(self: WorkerThread) -> None:
        """Lease and run jobs until stopped.

        Runs one ``run_next`` per iteration; sleeps only when the queue
        had nothing to lease.

        """
        settings: WorkerSettings = self.worker_settings()
        while not self._stop.is_set():
            job_id: str | None = run_next(
                store=self._store,
                executor=self._executor,
                settings=settings,
            )
            if job_id is None:
                _ = self._stop.wait(timeout=Constants.idle_seconds)
