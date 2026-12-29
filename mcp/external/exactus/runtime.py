"""Compose Exactus behavior with the reusable MCP hosting service."""

from __future__ import annotations

from typing import TYPE_CHECKING

from mcp_shipyard.hosting.runtime import Runtime as HostRuntime
from mcp_shipyard.hosting.runtime import RuntimeAdapters
from mcp_shipyard.monitoring.observer import McpObserver

from tools.district_lite.adapter import shell_client

from .application import ExactusApplication

if TYPE_CHECKING:
    from fastapi import FastAPI
    from mcp_shipyard.hosting.backend import BackendFactory
    from mcp_shipyard.hosting.context import ApiContext
    from mcp_shipyard.hosting.hooks import HookTransport

    from tools.conjure.job_security import Principal
    from tools.conjure.job_worker import Executor

    from .settings import ServiceSettings


class Runtime:
    """Select adapters while shared hosting owns lifecycle and security."""

    def __init__(
        self,
        *,
        settings: ServiceSettings,
        executor: Executor | None = None,
        transport: HookTransport | None = None,
        backend_factory: BackendFactory | None = None,
    ) -> None:
        """Compose explicit application and monitoring adapters.

        Args:
            settings: Resolved Exactus settings.
            executor: Optional backend command executor.
            transport: Optional webhook transport.
            backend_factory: Optional environment provider factory.

        """
        observer: McpObserver[Principal] = McpObserver(
            home=settings.root / "mcp-monitor",
            transport="http",
        )
        self._runtime: HostRuntime = HostRuntime(
            settings=settings,
            adapters=RuntimeAdapters(
                application=ExactusApplication(),
                executor=executor,
                transport=transport,
                backend_factory=backend_factory,
                observe=observer,
                client=shell_client(),
            ),
        )

    @property
    def context(self) -> ApiContext:
        """Return the composed shared collaborators.

        Returns:
            Shared hosting context.

        """
        return self._runtime.context

    @property
    def app(self) -> FastAPI:
        """Return the shared HTTP application.

        Returns:
            Configured ASGI application.

        """
        return self._runtime.app

    def start(self) -> None:
        """Start the shared host's owned components."""
        self._runtime.start()

    def stop(self) -> None:
        """Stop the shared host's owned components idempotently."""
        self._runtime.stop()
