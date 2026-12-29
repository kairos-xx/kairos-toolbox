# Copyright (c) 2026 Project contributors.
"""Run submission shared by the REST and MCP surfaces.

One pipeline validates the webhook target, queues the run, registers the
webhook and audits the creation, so both transports behave identically.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, final
from urllib.parse import urlsplit

from mcp_shipyard.hosting.errors import InvalidRequestError
from mcp_shipyard.hosting.hooks import new_secret
from mcp_shipyard.hosting.models import AccessEvent, json_array

if TYPE_CHECKING:
    from urllib.parse import SplitResult

    from mcp_shipyard.hosting.hooks import HookRegistry
    from mcp_shipyard.hosting.models import Submission
    from mcp_shipyard.hosting.monitor import MonitorStore
    from mcp_shipyard.hosting.service import RunService
    from mcp_shipyard.hosting.settings import HostingSettings
    from tools.conjure.job_security import Principal
    from tools.conjure.job_store import JobRecord


@dataclass(frozen=True, slots=True, kw_only=True)
class Submitted:
    """The outcome of one accepted submission.

    Attributes:
        job: The queued job.
        webhook_secret: Signing secret, set only when the service
            generated it; the caller must keep it to verify deliveries.

    """

    job: JobRecord
    webhook_secret: str | None = None


@final
class RunSubmitter:
    """Queue uploaded projects and wire their webhooks."""

    def __init__(
        self,
        *,
        service: RunService,
        registry: HookRegistry,
        monitor: MonitorStore,
        settings: HostingSettings,
    ) -> None:
        """Wire the pipeline.

        Args:
            service: Run orchestration.
            registry: Webhook subscriptions.
            monitor: Audit trail.
            settings: Resolved configuration.

        """
        self._service: RunService = service
        self._registry: HookRegistry = registry
        self._monitor: MonitorStore = monitor
        self._settings: HostingSettings = settings

    def submit(
        self,
        *,
        principal: Principal,
        submission: Submission,
        via: str,
    ) -> Submitted:
        """Validate, queue and announce one run.

        Args:
            principal: Authenticated tenant.
            submission: Archive bytes and run options.
            via: Transport that carried the request, for the audit trail.

        Returns:
            The queued job and any generated webhook secret.

        """
        if submission.webhook_url:
            self._check_webhook(url=submission.webhook_url)
        job: JobRecord = self._service.submit(
            principal=principal,
            submission=submission,
        )
        generated: str | None = None
        if submission.webhook_url:
            secret: str = submission.webhook_secret or new_secret()
            generated = None if submission.webhook_secret else secret
            _ = self._registry.register(
                run_id=job.id,
                owner=principal.name,
                url=submission.webhook_url,
                secret=secret,
                progress=submission.webhook_progress,
            )
        _ = self._monitor.record_access(
            event=AccessEvent(
                principal=principal.name,
                transport="system",
                action="run.created",
                run_id=job.id,
                detail={
                    "via": via,
                    "pipeline": submission.pipeline,
                    "tools": json_array(items=submission.tools),
                },
            ),
        )
        return Submitted(job=job, webhook_secret=generated)

    def _check_webhook(self: RunSubmitter, *, url: str) -> None:
        """Reject a webhook target that could never be delivered.

        The full address check runs again at delivery time; this early
        check only gives the caller an immediate, specific error.

        Args:
            url: Requested delivery target.

        Raises:
            InvalidRequestError: When the URL is not an absolute
                ``https`` (or, if allowed, ``http``) URL with a host.

        """
        parts: SplitResult = urlsplit(url=url)
        schemes: frozenset[str] = (
            frozenset({"http", "https"})
            if self._settings.webhook_allow_insecure
            else frozenset({"https"})
        )
        if parts.scheme not in schemes or not parts.hostname:
            msg: str = "Webhook URL must be an absolute https URL"
            raise InvalidRequestError(msg)
