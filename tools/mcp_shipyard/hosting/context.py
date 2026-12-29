# Copyright (c) 2026 Project contributors.
"""Shared wiring of the service's public surfaces.

One immutable bundle carries everything the REST routes, the WebSocket
endpoints and the MCP handler need, so none of them discovers its
collaborators globally and no function grows a long parameter list.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

    from mcp_shipyard.hosting.client import ShellClient
    from mcp_shipyard.hosting.environment_jobs import EnvironmentJobs
    from mcp_shipyard.hosting.environments import EnvironmentManager
    from mcp_shipyard.hosting.hooks import HookRegistry
    from mcp_shipyard.hosting.managed import ManagedEnvironments
    from mcp_shipyard.hosting.mcp_http import McpHttp
    from mcp_shipyard.hosting.models import JsonObject
    from mcp_shipyard.hosting.monitor import MonitorStore
    from mcp_shipyard.hosting.routes import InvitationDesk, RouteAdvisor
    from mcp_shipyard.hosting.service import RunService
    from mcp_shipyard.hosting.settings import HostingSettings
    from mcp_shipyard.hosting.submitter import RunSubmitter
    from tools.conjure.job_security import Credentials


@dataclass(frozen=True, slots=True, kw_only=True)
class ApiContext:
    """Collaborators every public surface of the service shares.

    Attributes:
        service: Run orchestration.
        settings: Resolved configuration.
        credentials: API-key registry.
        monitor: Global monitor store.
        registry: Webhook subscriptions.
        submitter: Submission pipeline shared by REST and MCP.
        mcp: JSON-RPC MCP handler.
        active_runs: Callable returning live runs' consolidated activity.
        environment_manager: Session environment registry.
        environment_jobs: Jobs gateway for environments.
        routes: Chooses the endpoints offered to a caller.
        invitations: Issues and redeems signed invitations.
        client: Optional explicitly selected environment client integration.
        managed: Optional provider-independent disposable environment broker.

    """

    service: RunService
    settings: HostingSettings
    credentials: Credentials
    monitor: MonitorStore
    registry: HookRegistry
    submitter: RunSubmitter
    mcp: McpHttp
    active_runs: Callable[[], JsonObject]
    environment_manager: EnvironmentManager
    environment_jobs: EnvironmentJobs
    routes: RouteAdvisor
    invitations: InvitationDesk
    client: ShellClient | None = None
    managed: ManagedEnvironments | None = None
