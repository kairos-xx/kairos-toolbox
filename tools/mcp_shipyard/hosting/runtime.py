# Copyright (c) 2026 Project contributors.
"""Composition root: build, start and stop every service component.

``Runtime`` is the only place that constructs the durable stores, the
embedded worker, the webhook dispatcher and the telemetry sampler and
wires them into one :class:`~mcp_shipyard.hosting.context.ApiContext`. Each
background component has explicit ownership: ``start`` launches them in
dependency order and ``stop`` stops them in reverse, then closes the
stores. Both are idempotent.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from threading import Event, Thread
from time import time
from typing import TYPE_CHECKING, Final, final

from mcp_shipyard.hosting.app import create_app
from mcp_shipyard.hosting.backend import DockerBackends
from mcp_shipyard.hosting.context import ApiContext
from mcp_shipyard.hosting.environment_jobs import EnvironmentJobs
from mcp_shipyard.hosting.environments import (
    EnvironmentManager,
    EnvironmentStore,
    EnvironmentWiring,
)
from mcp_shipyard.hosting.hooks import (
    HookDispatcher,
    HookRegistry,
    HookTransport,
    HttpTransport,
)
from mcp_shipyard.hosting.managed import ManagedEnvironments
from mcp_shipyard.hosting.mcp_server import PipelineMcp
from mcp_shipyard.hosting.models import AccessEvent
from mcp_shipyard.hosting.monitor import MonitorStore
from mcp_shipyard.hosting.routes import InvitationDesk, RouteAdvisor
from mcp_shipyard.hosting.service import RunService
from mcp_shipyard.hosting.submitter import RunSubmitter
from mcp_shipyard.hosting.supervisor import Supervisor
from mcp_shipyard.hosting.telemetry import PsutilTelemetry, TelemetrySampler
from mcp_shipyard.hosting.worker import WorkerThread
from tools.conjure.job_security import Credentials, PolicyError
from tools.conjure.job_store import SqlJobStore, open_sqlite_store
from tools.conjure.job_worker import Executor, SubprocessExecutor

if TYPE_CHECKING:
    from collections.abc import Callable

    from fastapi import FastAPI

    from mcp_shipyard.broker import EnvironmentBroker
    from mcp_shipyard.hosting.application import RunApplication
    from mcp_shipyard.hosting.backend import BackendFactory
    from mcp_shipyard.hosting.client import ShellClient
    from mcp_shipyard.hosting.settings import HostingSettings
    from mcp_shipyard.server import RequestEvent
    from tools.conjure.job_security import Principal


@final
class Constants:
    """Fixed values of the runtime.

    Attributes:
        root_mode: Permission bits of the data root; per-run directories
            below it are opened to the sandbox user, so no other local
            account may traverse into them.
        reap_seconds: Managed lease expiry maintenance interval.

    """

    root_mode: Final[int] = 0o700
    reap_seconds: Final[float] = 1.0


@dataclass(frozen=True, slots=True, kw_only=True)
class RuntimeAdapters:
    """Inject application and optional infrastructure integrations.

    Attributes:
        application: Commands, identity, progress and report adapter.
        executor: Optional backend command executor.
        transport: Optional webhook transport.
        backend_factory: Optional environment provider factory.
        observe: Optional independent monitor observer.
        client: Optional independently supplied environment client.
        broker: Optional approved disposable Docker/VM environment broker.

    """

    application: RunApplication
    executor: Executor | None = None
    transport: HookTransport | None = None
    backend_factory: BackendFactory | None = None
    observe: Callable[[RequestEvent[Principal]], None] | None = None
    client: ShellClient | None = None
    broker: EnvironmentBroker | None = None


@final
class Runtime:
    """Own every long-lived component of one service instance."""

    def __init__(
        self,
        *,
        settings: HostingSettings,
        adapters: RuntimeAdapters,
    ) -> None:
        """Build the stores and wire the components.

        Args:
            settings: Resolved service configuration.
            adapters: Explicit application and infrastructure integrations.

        Raises:
            PolicyError: When no API credential is configured, because
                a service nobody can authenticate to would be useless
                and an unauthenticated one unsafe.

        """
        self._managed: ManagedEnvironments | None = (
            ManagedEnvironments(broker=adapters.broker)
            if adapters.broker is not None
            else None
        )
        credentials: Credentials = Credentials(
            api_key=settings.admin_key,
            credentials=settings.api_keys,
            extra_scopes=(
                self._managed.scopes
                if self._managed is not None
                else frozenset()
            ),
        )
        if not credentials.entries:
            msg: str = "Configure admin_key or api_keys before serving"
            raise PolicyError(msg)
        for directory in (
            settings.root,
            settings.uploads_root,
            settings.artifacts_root,
        ):
            directory.mkdir(parents=True, exist_ok=True)
        settings.root.chmod(mode=Constants.root_mode)
        self._settings: HostingSettings = settings
        self._executor: Executor = adapters.executor or SubprocessExecutor()
        self._store: SqlJobStore = open_sqlite_store(
            database=str(object=settings.jobs_db),
            clock=time,
        )
        self._monitor: MonitorStore = MonitorStore(
            database=str(object=settings.monitor_db),
        )
        self._registry: HookRegistry = HookRegistry(
            database=str(object=settings.hooks_db),
        )
        supervisor: Supervisor = Supervisor(
            executor=self._executor,
            settings=settings,
        )
        backends: BackendFactory = (
            adapters.backend_factory
            if adapters.backend_factory is not None
            else DockerBackends(settings=settings)
        )
        store: EnvironmentStore = EnvironmentStore(
            database=str(object=settings.environments_db),
        )
        lite_path: Path = (
            Path(settings.lite_archive).expanduser()
            if settings.lite_archive
            else settings.root / "environment-client.pyz"
        )
        if adapters.client is not None and (
            not lite_path.is_file() or not settings.lite_archive
        ):
            _ = adapters.client.archive(destination=lite_path)
        environment_manager: EnvironmentManager = EnvironmentManager(
            settings=settings,
            wiring=EnvironmentWiring(
                store=store,
                backends=backends,
                lite=lite_path,
                client_name=adapters.client.name if adapters.client else "",
                probe=None,
                clock=time,
            ),
        )
        environment_jobs: EnvironmentJobs = EnvironmentJobs(
            client=adapters.client,
            manager=environment_manager,
            settings=settings,
        )
        service: RunService = RunService(
            store=self._store,
            settings=settings,
            supervisor=supervisor,
            application=adapters.application,
        )
        submitter: RunSubmitter = RunSubmitter(
            service=service,
            registry=self._registry,
            monitor=self._monitor,
            settings=settings,
        )
        mcp: PipelineMcp = PipelineMcp(
            service=service,
            submitter=submitter,
            monitor=self._monitor,
            settings=settings,
            observe=adapters.observe,
        )
        routes: RouteAdvisor = RouteAdvisor(settings=settings)
        invitations: InvitationDesk = InvitationDesk(settings=settings)
        mcp.set_environments(
            manager=environment_manager,
            jobs=environment_jobs,
            routes=routes,
            invitations=invitations,
            managed=self._managed,
        )
        self._context: ApiContext = ApiContext(
            service=service,
            settings=settings,
            credentials=credentials,
            monitor=self._monitor,
            registry=self._registry,
            submitter=submitter,
            mcp=mcp,
            active_runs=service.active,
            environment_manager=environment_manager,
            environment_jobs=environment_jobs,
            routes=routes,
            invitations=invitations,
            client=adapters.client,
            managed=self._managed,
        )
        self._worker: WorkerThread = WorkerThread(
            store=self._store,
            settings=settings,
            executor=self._executor,
        )
        self._dispatcher: HookDispatcher = HookDispatcher(
            registry=self._registry,
            service=service,
            settings=settings,
            monitor=self._monitor,
            transport=adapters.transport
            or HttpTransport(timeout_seconds=settings.webhook_timeout_seconds),
        )
        self._environment_manager: EnvironmentManager = environment_manager
        self._environment_jobs: EnvironmentJobs = environment_jobs
        self._sampler: TelemetrySampler = TelemetrySampler(
            source=PsutilTelemetry(
                disk_path=str(object=settings.root),
                container_count=supervisor.containers,
                queue_counts=service.counts,
                active_runs=lambda: len(service.active()),
            ),
            monitor=self._monitor,
            interval_seconds=settings.telemetry_seconds,
            max_telemetry=settings.monitor_max_telemetry,
            max_accesses=settings.monitor_max_accesses,
        )
        self._started: bool = False
        self._reap_stop: Event = Event()
        self._reap_thread: Thread = Thread(
            target=self._reap_loop,
            name="environment-reaper",
            daemon=True,
        )
        self._stopped: bool = False

    @property
    def context(self: Runtime) -> ApiContext:
        """Return the shared collaborators.

        Returns:
            The context every surface is built from.

        """
        return self._context

    @property
    def app(self: Runtime) -> FastAPI:
        """Build the ASGI application over this runtime.

        Returns:
            A new FastAPI application.

        """
        return create_app(context=self._context)

    def start(self: Runtime) -> None:
        """Launch the worker, dispatcher and telemetry sampler."""
        if self._started:
            return
        self._started = True
        self._worker.start()
        self._dispatcher.start()
        self._sampler.start()
        self._environment_manager.reconcile()
        self._reap_thread.start()
        _ = self._monitor.record_access(
            event=AccessEvent(action="service.start", client="runtime"),
        )

    def stop(self: Runtime) -> None:
        """Stop owned maintenance before closing worker and service stores.

        Raises:
            RuntimeError: When maintenance has not stopped within its bound.

        """
        if self._stopped:
            return
        _ = self._monitor.record_access(
            event=AccessEvent(action="service.stop", client="runtime"),
        )
        self._reap_stop.set()
        if self._started:
            self._reap_thread.join(timeout=30.0)
            if self._reap_thread.is_alive():
                msg: str = "Environment maintenance is still stopping; retry"
                raise RuntimeError(msg)
        self._sampler.stop()
        self._dispatcher.stop()
        self._worker.stop()
        if self._managed is not None:
            self._managed.close()
        self._environment_manager.close()
        self._registry.close()
        self._monitor.close()
        self._store.close()
        self._stopped = True

    def _reap_loop(self: Runtime) -> None:
        """Periodically reap idle environments."""
        while not self._reap_stop.wait(timeout=Constants.reap_seconds):
            try:
                _ = self._environment_manager.reap()
                if self._managed is not None:
                    _ = self._managed.reap()
            except (OSError, RuntimeError, ValueError) as error:
                _ = self._monitor.record_access(
                    event=AccessEvent(
                        action="environment.reap.failed",
                        status="error",
                        client="runtime",
                        detail={"category": type(error).__name__},
                    ),
                )
