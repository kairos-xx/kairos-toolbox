# Copyright (c) 2026 Project contributors.
"""MCP tool server: JSON-RPC 2.0 over ``POST /mcp``.

Implements the :class:`~mcp_shipyard.hosting.mcp_http.McpHttp` protocol. The
server speaks the stateless request/response subset of the Model Context
Protocol: ``initialize``, ``ping``, ``tools/list`` and ``tools/call``.
Eight tools cover the run lifecycle (submit, inspect, follow, cancel and
fetch reports). Every call is scope-checked against the caller's API key
and recorded in the monitor with its secrets left out.
"""

from __future__ import annotations

from base64 import b64decode
from importlib.resources import files
from json import loads
from time import monotonic
from typing import TYPE_CHECKING, Final, cast, final

from mcp_shipyard.hosting.environment_jobs import JobRequest
from mcp_shipyard.hosting.environments import EnvironmentPolicy
from mcp_shipyard.hosting.errors import InvalidRequestError, ServiceError
from mcp_shipyard.hosting.lite_access import issue_links
from mcp_shipyard.hosting.models import (
    AccessEvent,
    JsonObject,
    JsonValue,
    Submission,
    json_array,
)
from mcp_shipyard.server import McpServer, RequestEvent
from mcp_shipyard.tools import ToolHandler, ToolRegistry, ToolSpec

if TYPE_CHECKING:
    from collections.abc import Callable

    from mcp_shipyard.hosting.environment_jobs import EnvironmentJobs
    from mcp_shipyard.hosting.environments import (
        EnvironmentManager,
        EnvironmentRecord,
    )
    from mcp_shipyard.hosting.managed import ManagedEnvironments
    from mcp_shipyard.hosting.models import RunView
    from mcp_shipyard.hosting.monitor import MonitorStore
    from mcp_shipyard.hosting.routes import (
        Invitation,
        InvitationDesk,
        Route,
        RouteAdvisor,
    )
    from mcp_shipyard.hosting.service import RunService
    from mcp_shipyard.hosting.settings import HostingSettings
    from mcp_shipyard.hosting.submitter import RunSubmitter, Submitted
    from mcp_shipyard.models import Outcome
    from tools.conjure.job_security import Principal
    from tools.conjure.job_store import JobRecord


@final
class Constants:
    """Fixed values of the MCP server.

    Attributes:
        jsonrpc: JSON-RPC protocol version string.
        protocols: Supported MCP protocol revisions, newest first.
        server_name: Name reported in ``serverInfo``.
        instructions: Usage hint returned by ``initialize``.
        parse_error: JSON-RPC code for undecodable JSON.
        invalid_request: JSON-RPC code for a malformed request object.
        method_not_found: JSON-RPC code for an unknown method.
        invalid_params: JSON-RPC code for bad method parameters.
        unauthorized: Implementation code for a missing or bad API key.
        http_ok: HTTP status of an answered request.
        http_accepted: HTTP status of an accepted notification.
        http_bad_request: HTTP status of a malformed request.
        http_unauthorized: HTTP status of an unauthenticated request.
        encoded_overhead: Slack allowed on top of the base64 size bound.
        default_limit: Rows returned by list tools when unspecified.
        max_limit: Most rows any list tool returns.

    """

    jsonrpc: Final[str] = "2.0"
    protocols: Final[tuple[str, ...]] = (
        "2025-06-18",
        "2025-03-26",
        "2024-11-05",
    )
    server_name: Final[str] = "mcp-shipyard"
    instructions: Final[str] = (
        "Upload a project archive with submit_run, follow it with "
        "get_progress and get_logs, then read its reports."
    )
    parse_error: Final[int] = -32700
    invalid_request: Final[int] = -32600
    method_not_found: Final[int] = -32601
    invalid_params: Final[int] = -32602
    unauthorized: Final[int] = -32001
    http_ok: Final[int] = 200
    http_accepted: Final[int] = 202
    http_bad_request: Final[int] = 400
    http_unauthorized: Final[int] = 401
    encoded_overhead: Final[int] = 16
    default_limit: Final[int] = 100
    max_limit: Final[int] = 1000


@final
class PipelineMcp:
    """Serve the run lifecycle as MCP tools."""

    def __init__(
        self,
        *,
        service: RunService,
        submitter: RunSubmitter,
        monitor: MonitorStore,
        settings: HostingSettings,
        observe: Callable[[RequestEvent[Principal]], None] | None = None,
    ) -> None:
        """Wire the server.

        Args:
            service: Run orchestration.
            submitter: Submission pipeline.
            monitor: Audit trail.
            settings: Resolved configuration.
            observe: Optional generic monitor, independently supplied.

        """
        self._service: RunService = service
        self._submitter: RunSubmitter = submitter
        self._monitor: MonitorStore = monitor
        self._settings: HostingSettings = settings
        self._managed: ManagedEnvironments | None = None
        self._observer: Callable[[RequestEvent[Principal]], None] | None
        self._observer = observe
        self._registry: ToolRegistry[Principal] = ToolRegistry(
            authorize=self._permits,
            errors=(ServiceError,),
        )
        self._host: McpServer[Principal] = McpServer(
            identity=service.application.identity,
            tools=self._tools,
            call=self._call,
            observe=self._observe,
        )
        self._environment_manager: EnvironmentManager | None = None
        self._environment_jobs: EnvironmentJobs | None = None
        self._routes: RouteAdvisor | None = None
        self._invitations: InvitationDesk | None = None
        self._max_encoded: int = (
            settings.upload_max_bytes * 4 // 3 + Constants.encoded_overhead
        )

    def set_environments(
        self: PipelineMcp,
        *,
        manager: EnvironmentManager | None,
        jobs: EnvironmentJobs | None,
        routes: RouteAdvisor | None,
        invitations: InvitationDesk | None,
        managed: ManagedEnvironments | None = None,
    ) -> None:
        """Attach the environment collaborators.

        Args:
            manager: Session environment registry.
            jobs: Jobs gateway for environments.
            routes: Chooses the endpoints offered to a caller.
            invitations: Issues and redeems signed invitations.
            managed: Optional provider-independent environment operations.

        """
        self._managed = managed
        self._environment_manager = manager
        self._environment_jobs = jobs
        self._routes = routes
        self._invitations = invitations
        self._handlers: dict[str, ToolHandler[Principal]] = {
            "submit_run": self._submit_run,
            "list_runs": self._list_runs,
            "get_run": self._get_run,
            "cancel_run": self._cancel_run,
            "get_logs": self._get_logs,
            "get_progress": self._get_progress,
            "get_result": self._get_result,
            "delete_run": self._delete_run,
            "list_reports": self._list_reports,
            "read_report": self._read_report,
            "environment_ensure": self._environment_ensure,
            "environment_list": self._environment_list,
            "environment_get": self._environment_get,
            "environment_destroy": self._environment_destroy,
            "environment_set_policy": self._environment_set_policy,
            "job_start": self._job_start,
            "job_status": self._job_status,
            "job_stop": self._job_stop,
            "job_log": self._job_log,
            "job_result": self._job_result,
            "environment_routes": self._environment_routes,
            "environment_invite": self._environment_invite,
            "environment_access": self._environment_access,
            "invitation_redeem": self._invitation_redeem,
            "invitation_revoke": self._invitation_revoke,
            "job_artifacts": self._job_artifacts,
        }
        registry: ToolRegistry[Principal] = ToolRegistry(
            authorize=self._permits,
            errors=(ServiceError,),
        )
        spec: ToolSpec
        for spec in _tool_specs():
            registry.register(spec=spec, handler=self._handlers[spec.name])
        if self._managed is not None:
            self._managed.register(registry=registry)
        self._registry = registry

    def handle(
        self,
        *,
        body: bytes,
        principal: Principal | None,
    ) -> tuple[JsonObject | None, int]:
        """Delegate protocol management to the application-independent host.

        Args:
            body: Raw JSON-RPC payload.
            principal: Application-authenticated tenant, if any.

        Returns:
            MCP response and transport status from the shared host.

        """
        return self._host.handle(body=body, principal=principal)

    @staticmethod
    def _permits(*, principal: Principal, scope: str) -> bool:
        """Apply the application's existing Bowman permissions.

        Args:
            principal: Authenticated tenant.
            scope: Tool permission.

        Returns:
            Whether this tenant has the required permission.

        """
        return principal.permits(scope=scope)

    def _tools(self) -> list[JsonValue]:
        """Return this application's advertised tool descriptors.

        Returns:
            application tool schemas for the shared host's discovery endpoint.

        """
        return self._registry.descriptors()

    def _observe(self, event: RequestEvent[Principal]) -> None:
        """Attribute shared-host events to application runs.

        Args:
            event: Transient dispatch event from the shared MCP host.

        """
        action, run_id = _describe(method=event.method, params=event.params)
        self._audit(
            principal=event.principal,
            action=action,
            run_id=run_id,
            status=event.status,
            started=event.started,
        )
        if self._observer is not None:
            self._observer(event)

    def _audit(
        self: PipelineMcp,
        *,
        principal: Principal,
        action: str,
        run_id: str | None,
        status: str,
        started: float,
    ) -> None:
        """Record one handled request in the monitor.

        Args:
            principal: Authenticated tenant.
            action: Method or tool label.
            run_id: Run the request touched, if any.
            status: Outcome label.
            started: Monotonic start time of the request.

        """
        _ = self._monitor.record_access(
            event=AccessEvent(
                principal=principal.name,
                transport="mcp",
                action=action,
                run_id=run_id,
                status=status,
                latency_ms=round(
                    number=(monotonic() - started) * 1000.0,
                    ndigits=3,
                ),
            ),
        )

    def _call(
        self,
        *,
        params: JsonObject,
        principal: Principal,
    ) -> Outcome:
        """Delegate tool authorization and response management to the host.

        Args:
            params: MCP tool name and arguments.
            principal: Authenticated tenant.

        Returns:
            Encoded tool response from the shared registry.

        """
        return self._registry.invoke(params=params, principal=principal)

    def _submit_run(
        self: PipelineMcp,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JsonObject:
        """Queue a run from a base64 archive.

        Args:
            principal: Authenticated tenant.
            arguments: Tool arguments.

        Returns:
            The new run id, its status and any generated webhook secret.

        Raises:
            InvalidRequestError: When the archive is missing, oversized
                or not valid base64.

        """
        encoded: str = _required_text(
            arguments=arguments,
            key="archive_base64",
        )
        if len(encoded) > self._max_encoded:
            msg: str = "Upload exceeds the configured byte limit"
            raise InvalidRequestError(msg)
        try:
            data: bytes = b64decode(s=encoded, validate=True)
        except ValueError as error:
            msg = "archive_base64 is not valid base64"
            raise InvalidRequestError(msg) from error
        submitted: Submitted = self._submitter.submit(
            principal=principal,
            submission=Submission(
                data=data,
                pipeline=_optional_text(arguments=arguments, key="pipeline"),
                tools=_text_list(arguments=arguments, key="tools"),
                includes=_text_list(arguments=arguments, key="includes"),
                excludes=_text_list(arguments=arguments, key="excludes"),
                priority=_integer(
                    arguments=arguments,
                    key="priority",
                    default=0,
                    low=-100,
                    high=100,
                ),
                idempotency_key=_optional_text(
                    arguments=arguments,
                    key="idempotency_key",
                ),
                webhook_url=_optional_text(
                    arguments=arguments,
                    key="webhook_url",
                ),
                webhook_secret=_optional_text(
                    arguments=arguments,
                    key="webhook_secret",
                ),
                webhook_progress=arguments.get("webhook_progress") is True,
            ),
            via="mcp",
        )
        result: JsonObject = {
            "run_id": submitted.job.id,
            "status": submitted.job.status,
        }
        if submitted.webhook_secret:
            result["webhook_secret"] = submitted.webhook_secret
        return result

    def _list_runs(
        self: PipelineMcp,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JsonObject:
        """List the caller's runs.

        Args:
            principal: Authenticated tenant.
            arguments: Tool arguments.

        Returns:
            The run views, newest first.

        """
        limit: int = _integer(
            arguments=arguments,
            key="limit",
            default=Constants.default_limit,
            low=1,
            high=Constants.max_limit,
        )
        views: tuple[RunView, ...] = self._service.list_runs(
            principal=principal,
            limit=limit,
        )
        return {"runs": json_array(items=[view.payload() for view in views])}

    def _get_run(
        self: PipelineMcp,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JsonObject:
        """Describe one run with its progress summary.

        Args:
            principal: Authenticated tenant.
            arguments: Tool arguments.

        Returns:
            The run view plus an overall progress entry.

        """
        job: JobRecord = self._run(principal=principal, arguments=arguments)
        payload: JsonObject = self._service.view(job=job).payload()
        payload["progress"] = self._service.activity(job=job).payload()[
            "overall"
        ]
        return payload

    def _cancel_run(
        self: PipelineMcp,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JsonObject:
        """Cancel one run.

        Args:
            principal: Authenticated tenant.
            arguments: Tool arguments.

        Returns:
            The updated run view.

        """
        job: JobRecord = self._service.cancel(
            principal=principal,
            run_id=_required_text(arguments=arguments, key="run_id"),
        )
        return self._service.view(job=job).payload()

    def _get_logs(
        self: PipelineMcp,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JsonObject:
        """Read a run's log tail.

        Args:
            principal: Authenticated tenant.
            arguments: Tool arguments.

        Returns:
            Log lines and the next cursor.

        """
        return self._service.logs(
            job=self._run(principal=principal, arguments=arguments),
            after=_integer(
                arguments=arguments,
                key="after",
                default=0,
                low=0,
                high=2**62,
            ),
            limit=_integer(
                arguments=arguments,
                key="limit",
                default=200,
                low=1,
                high=Constants.max_limit,
            ),
        )

    def _get_progress(
        self: PipelineMcp,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JsonObject:
        """Read a run's consolidated activity.

        Args:
            principal: Authenticated tenant.
            arguments: Tool arguments.

        Returns:
            The consolidated ``@activity.json`` payload.

        """
        job: JobRecord = self._run(principal=principal, arguments=arguments)
        return self._service.activity(job=job).payload()

    def _get_result(
        self: PipelineMcp,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JsonObject:
        """Return a run's result document.

        Args:
            principal: Authenticated tenant.
            arguments: Tool arguments.

        Returns:
            Status, exit code, progress and every artifact with its URL.

        """
        job: JobRecord = self._run(principal=principal, arguments=arguments)
        return self._service.result(job=job)

    def _delete_run(
        self: PipelineMcp,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JsonObject:
        """Destroy a finished run's environment.

        Args:
            principal: Authenticated tenant.
            arguments: Tool arguments.

        Returns:
            The run id and the number of directories removed.

        """
        return self._service.purge(
            principal=principal,
            run_id=_required_text(arguments=arguments, key="run_id"),
        )

    def _list_reports(
        self: PipelineMcp,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JsonObject:
        """List a run's report files.

        Args:
            principal: Authenticated tenant.
            arguments: Tool arguments.

        Returns:
            Path and size of every produced file.

        """
        job: JobRecord = self._run(principal=principal, arguments=arguments)
        return {"files": json_array(items=self._service.reports(job=job))}

    def _read_report(
        self: PipelineMcp,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JsonObject:
        """Read one report as text.

        Args:
            principal: Authenticated tenant.
            arguments: Tool arguments.

        Returns:
            The report path and content.

        """
        job: JobRecord = self._run(principal=principal, arguments=arguments)
        path: str = _required_text(arguments=arguments, key="path")
        return {
            "path": path,
            "content": self._service.report(job=job, path=path),
        }

    def _environment_ensure(
        self: PipelineMcp,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JsonObject:
        """Create or re-attach the session's environment.

        Args:
            principal: Authenticated tenant.
            arguments: Tool arguments.

        Returns:
            The environment's identity, state and access.

        Raises:
            ServiceError: When environments are not configured.

        """
        if self._environment_manager is None:
            msg: str = "Environments are not configured"
            raise ServiceError(msg)
        agent: str = _required_text(arguments=arguments, key="agent")
        session: str = _required_text(arguments=arguments, key="session")
        record: EnvironmentRecord = self._environment_manager.ensure(
            principal=principal,
            agent=agent,
            session=session,
        )
        return {
            "id": record.id,
            "owner": record.owner,
            "agent": record.agent,
            "session": record.session,
            "state": record.state,
            "access": record.policy.access,
            "shell_owner": record.policy.shell_owner,
        }

    def _environment_list(
        self: PipelineMcp,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JsonObject:
        """List the caller's environments.

        Args:
            principal: Authenticated tenant.
            arguments: Tool arguments.

        Returns:
            The caller's environments.

        Raises:
            ServiceError: When environments are not configured.

        """
        if self._environment_manager is None:
            msg: str = "Environments are not configured"
            raise ServiceError(msg)
        del arguments
        records: tuple[EnvironmentRecord, ...] = (
            self._environment_manager.environments(principal=principal)
        )
        return {
            "environments": json_array(
                items=[
                    {"id": r.id, "agent": r.agent, "session": r.session}
                    for r in records
                ],
            ),
        }

    def _environment_get(
        self: PipelineMcp,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JsonObject:
        """Describe one environment.

        Args:
            principal: Authenticated tenant.
            arguments: Tool arguments.

        Returns:
            The environment's identity and state.

        Raises:
            ServiceError: When environments are not configured.

        """
        if self._environment_manager is None:
            msg: str = "Environments are not configured"
            raise ServiceError(msg)
        env_id: str = _required_text(arguments=arguments, key="env_id")
        record: EnvironmentRecord = self._environment_manager.get(
            principal=principal,
            env_id=env_id,
        )
        return {"id": record.id, "state": record.state}

    def _environment_destroy(
        self: PipelineMcp,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JsonObject:
        """Destroy one environment and its workspace.

        Args:
            principal: Authenticated tenant.
            arguments: Tool arguments.

        Returns:
            The destroyed environment identifier.

        Raises:
            ServiceError: When environments are not configured.

        """
        if self._environment_manager is None:
            msg: str = "Environments are not configured"
            raise ServiceError(msg)
        env_id: str = _required_text(arguments=arguments, key="env_id")
        self._environment_manager.destroy(principal=principal, env_id=env_id)
        return {"destroyed": env_id}

    def _environment_set_policy(
        self: PipelineMcp,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JsonObject:
        """Change an environment's policy.

        Args:
            principal: Authenticated tenant.
            arguments: Tool arguments.

        Returns:
            The environment's identity and resulting access.

        Raises:
            ServiceError: When environments are not configured.

        """
        if self._environment_manager is None:
            msg: str = "Environments are not configured"
            raise ServiceError(msg)
        env_id: str = _required_text(arguments=arguments, key="env_id")
        policy: EnvironmentPolicy = EnvironmentPolicy(
            network=str(object=arguments.get("network", "none")),
            cpus=float(str(object=arguments.get("cpus", 1.0))),
            memory_mb=int(str(object=arguments.get("memory_mb", 512))),
            pids=int(str(object=arguments.get("pids", 128))),
            idle_seconds=float(str(object=arguments.get("idle_seconds", 0.0))),
            access=str(object=arguments.get("access", "relay")),
            max_age_seconds=float(
                str(object=arguments.get("max_age_seconds", 0.0)),
            ),
            destroy_on_session_end=cast(
                typ="bool",
                val=arguments.get("destroy_on_session_end", True),
            ),
        )
        record: EnvironmentRecord = self._environment_manager.set_policy(
            principal=principal,
            env_id=env_id,
            policy=policy,
        )
        return {"id": record.id, "access": record.policy.access}

    def _job_start(
        self: PipelineMcp,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JsonObject:
        """Start a command in an environment.

        Args:
            principal: Authenticated tenant.
            arguments: Tool arguments.

        Returns:
            The shell's start document, including the job id.

        Raises:
            ServiceError: When environments are not configured.

        """
        if self._environment_jobs is None:
            msg: str = "Environments are not configured"
            raise ServiceError(msg)
        env_id: str = _required_text(arguments=arguments, key="env_id")
        argv_raw: object = arguments.get("argv", [])
        argv: tuple[str, ...] = tuple(
            str(object=item)
            for item in (argv_raw if isinstance(argv_raw, list) else [])
        )
        request: JobRequest = JobRequest(
            argv=argv,
            job_id=_optional_text(arguments=arguments, key="job_id"),
            cwd=str(object=arguments.get("cwd", "")),
            timeout=float(str(object=arguments.get("timeout", 0.0))),
        )
        return self._environment_jobs.start(
            principal=principal,
            env_id=env_id,
            job=request,
        )

    def _job_status(
        self: PipelineMcp,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JsonObject:
        """Report where an environment job stands.

        Args:
            principal: Authenticated tenant.
            arguments: Tool arguments.

        Returns:
            The job state and, once finished, its exit document.

        Raises:
            ServiceError: When environments are not configured.

        """
        if self._environment_jobs is None:
            msg: str = "Environments are not configured"
            raise ServiceError(msg)
        env_id: str = _required_text(arguments=arguments, key="env_id")
        job_id: str = _required_text(arguments=arguments, key="job_id")
        return self._environment_jobs.status(
            principal=principal,
            env_id=env_id,
            job_id=job_id,
        )

    def _job_stop(
        self: PipelineMcp,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JsonObject:
        """Kill a running environment job.

        Args:
            principal: Authenticated tenant.
            arguments: Tool arguments.

        Returns:
            Whether a running command was signalled.

        Raises:
            ServiceError: When environments are not configured.

        """
        if self._environment_jobs is None:
            msg: str = "Environments are not configured"
            raise ServiceError(msg)
        env_id: str = _required_text(arguments=arguments, key="env_id")
        job_id: str = _required_text(arguments=arguments, key="job_id")
        return self._environment_jobs.stop(
            principal=principal,
            env_id=env_id,
            job_id=job_id,
        )

    def _job_log(
        self: PipelineMcp,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JsonObject:
        """Read a slice of an environment job's output.

        Args:
            principal: Authenticated tenant.
            arguments: Tool arguments.

        Returns:
            The output text and the next offset.

        Raises:
            ServiceError: When environments are not configured.

        """
        if self._environment_jobs is None:
            msg: str = "Environments are not configured"
            raise ServiceError(msg)
        env_id: str = _required_text(arguments=arguments, key="env_id")
        job_id: str = _required_text(arguments=arguments, key="job_id")
        offset: int = _integer(
            arguments=arguments,
            key="offset",
            default=0,
            low=0,
            high=2**62,
        )
        return self._environment_jobs.log(
            principal=principal,
            env_id=env_id,
            job_id=job_id,
            offset=offset,
        )

    def _job_result(
        self: PipelineMcp,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JsonObject:
        """Return an environment job's state and result.

        Args:
            principal: Authenticated tenant.
            arguments: Tool arguments.

        Returns:
            The status document plus the parsed result.

        Raises:
            ServiceError: When environments are not configured.

        """
        if self._environment_jobs is None:
            msg: str = "Environments are not configured"
            raise ServiceError(msg)
        env_id: str = _required_text(arguments=arguments, key="env_id")
        job_id: str = _required_text(arguments=arguments, key="job_id")
        return self._environment_jobs.result(
            principal=principal,
            env_id=env_id,
            job_id=job_id,
        )

    def _job_artifacts(
        self: PipelineMcp,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JsonObject:
        """List an environment job's artifacts.

        Args:
            principal: Authenticated tenant.
            arguments: Tool arguments.

        Returns:
            The artifact paths and sizes.

        Raises:
            ServiceError: When environments are not configured.

        """
        if self._environment_jobs is None:
            msg: str = "Environments are not configured"
            raise ServiceError(msg)
        env_id: str = _required_text(arguments=arguments, key="env_id")
        job_id: str = _required_text(arguments=arguments, key="job_id")
        return self._environment_jobs.artifacts(
            principal=principal,
            env_id=env_id,
            job_id=job_id,
        )

    def _environment_routes(
        self: PipelineMcp,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JsonObject:
        """List the endpoints that reach an environment.

        Args:
            principal: Authenticated tenant.
            arguments: Tool arguments.

        Returns:
            The ordered routes; the caller's address is unknown over MCP.

        Raises:
            ServiceError: When environments are not configured.

        """
        if self._environment_manager is None:
            msg: str = "Environments are not configured"
            raise ServiceError(msg)
        if self._routes is None:
            msg = "Environments are not configured"
            raise ServiceError(msg)
        env_id: str = _required_text(arguments=arguments, key="env_id")
        record: EnvironmentRecord = self._environment_manager.get(
            principal=principal,
            env_id=env_id,
        )
        routes: tuple[Route, ...] = self._routes.routes(
            client=None,
            access=record.policy.access,
        )
        return {"routes": json_array(items=[r.payload() for r in routes])}

    def _environment_invite(
        self: PipelineMcp,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JsonObject:
        """Issue a signed invitation to an environment.

        Args:
            principal: Authenticated tenant.
            arguments: Tool arguments.

        Returns:
            The signed URI, its expiry and the routes it carries.

        Raises:
            ServiceError: When environments are not configured.

        """
        if self._environment_manager is None:
            msg: str = "Environments are not configured"
            raise ServiceError(msg)
        if self._routes is None:
            msg = "Environments are not configured"
            raise ServiceError(msg)
        if self._invitations is None:
            msg = "Environments are not configured"
            raise ServiceError(msg)
        env_id: str = _required_text(arguments=arguments, key="env_id")
        record: EnvironmentRecord = self._environment_manager.get(
            principal=principal,
            env_id=env_id,
        )
        routes: tuple[Route, ...] = self._routes.invitation_routes(
            access=record.policy.access,
        )
        uri, expires = self._invitations.issue(
            subject=record.owner,
            env_id=record.id,
            shell_owner=record.policy.shell_owner,
            routes=routes,
        )
        return {
            "uri": uri,
            "expires_at": expires,
            "routes": json_array(items=[r.payload() for r in routes]),
        }

    def _environment_access(
        self: PipelineMcp,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JsonObject:
        """Issue an access link that opens an environment from a URL.

        Args:
            principal: Authenticated tenant.
            arguments: Tool arguments.

        Returns:
            The script, client and preset URLs, a ``curl`` one-liner,
            the routes and the expiry.

        Raises:
            ServiceError: When environments are not configured.

        """
        if (
            self._environment_manager is None
            or self._routes is None
            or self._invitations is None
        ):
            msg: str = "Environments are not configured"
            raise ServiceError(msg)
        env_id: str = _required_text(arguments=arguments, key="env_id")
        record: EnvironmentRecord = self._environment_manager.get(
            principal=principal,
            env_id=env_id,
        )
        raw: JsonValue = arguments.get("seconds")
        return issue_links(
            desk=self._invitations,
            record=record,
            routes=self._routes.routes(
                client=None,
                access=record.policy.access,
            )
            or self._routes.invitation_routes(access=record.policy.access),
            fallback="",
            seconds=(
                float(raw)
                if isinstance(raw, int | float) and not isinstance(raw, bool)
                else None
            ),
        )

    def _invitation_revoke(
        self,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JsonObject:
        """Revoke a tenant's invitation durably.

        Args:
            principal: Authenticated tenant or administrator.
            arguments: Signed invitation URI.

        Returns:
            Revocation confirmation.

        Raises:
            ServiceError: When invitations are not configured.

        """
        if self._invitations is None:
            msg: str = "Invitations are not configured"
            raise ServiceError(msg)
        self._invitations.revoke(
            uri=_required_text(arguments=arguments, key="uri"),
            principal=principal,
        )
        return {"revoked": True}

    def _invitation_redeem(
        self: PipelineMcp,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JsonObject:
        """Verify and consume an environment invitation.

        Args:
            principal: Authenticated tenant.
            arguments: Tool arguments.

        Returns:
            The environment, its shell owner and the offered routes.

        Raises:
            ServiceError: When environments are not configured.

        """
        if self._invitations is None:
            msg: str = "Environments are not configured"
            raise ServiceError(msg)
        uri: str = _required_text(arguments=arguments, key="uri")
        invitation: Invitation = self._invitations.redeem(
            uri=uri,
            principal=principal,
        )
        return {
            "env_id": invitation.env_id,
            "shell_owner": invitation.shell_owner,
            "expires_at": invitation.expires_at,
            "routes": json_array(
                items=[r.payload() for r in invitation.routes],
            ),
        }

    def _run(
        self: PipelineMcp,
        *,
        principal: Principal,
        arguments: JsonObject,
    ) -> JobRecord:
        """Resolve the run a tool call names, for reading.

        Args:
            principal: Authenticated tenant.
            arguments: Tool arguments carrying ``run_id``.

        Returns:
            The authorized job record.

        """
        return self._service.job(
            principal=principal,
            run_id=_required_text(arguments=arguments, key="run_id"),
            scope="read",
        )


def _describe(*, method: str, params: JsonValue) -> tuple[str, str | None]:
    """Label a request for the audit trail.

    Args:
        method: JSON-RPC method name.
        params: Decoded ``params`` member.

    Returns:
        The action label and the run id the call names, if any. Argument
        values other than the run id are never recorded.

    """
    if not isinstance(params, dict) or method != "tools/call":
        return method, None
    name: JsonValue = params.get("name")
    arguments: JsonValue = params.get("arguments")
    run_id: JsonValue = (
        arguments.get("run_id") if isinstance(arguments, dict) else None
    )
    return (
        f"tools/call:{name}" if isinstance(name, str) else method,
        run_id if isinstance(run_id, str) else None,
    )


def _required_text(*, arguments: JsonObject, key: str) -> str:
    """Read a mandatory non-empty string argument.

    Args:
        arguments: Tool arguments.
        key: Argument name.

    Returns:
        The argument value.

    Raises:
        InvalidRequestError: When it is missing, empty or not a string.

    """
    value: JsonValue = arguments.get(key)
    if not isinstance(value, str) or not value:
        msg: str = f"{key} must be a non-empty string"
        raise InvalidRequestError(msg)
    return value


def _optional_text(*, arguments: JsonObject, key: str) -> str | None:
    """Read an optional string argument.

    Args:
        arguments: Tool arguments.
        key: Argument name.

    Returns:
        The value, or ``None`` when absent or empty.

    Raises:
        InvalidRequestError: When it is present but not a string.

    """
    value: JsonValue = arguments.get(key)
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        msg: str = f"{key} must be a string"
        raise InvalidRequestError(msg)
    return value


def _text_list(*, arguments: JsonObject, key: str) -> tuple[str, ...]:
    """Read an optional list-of-strings argument.

    Args:
        arguments: Tool arguments.
        key: Argument name.

    Returns:
        The items, empty when absent.

    Raises:
        InvalidRequestError: When it is not a list of strings.

    """
    value: JsonValue = arguments.get(key)
    if value is None:
        return ()
    if not isinstance(value, list) or not all(
        isinstance(item, str) for item in value
    ):
        msg: str = f"{key} must be a list of strings"
        raise InvalidRequestError(msg)
    return tuple(item for item in value if isinstance(item, str))


def _integer(
    *,
    arguments: JsonObject,
    key: str,
    default: int,
    low: int,
    high: int,
) -> int:
    """Read a bounded integer argument.

    Args:
        arguments: Tool arguments.
        key: Argument name.
        default: Value when the argument is absent.
        low: Smallest accepted value.
        high: Largest accepted value.

    Returns:
        The value, ``default`` when absent.

    Raises:
        InvalidRequestError: When it is not an integer in range.

    """
    value: JsonValue = arguments.get(key)
    if value is None:
        return default
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not low <= value <= high
    ):
        msg: str = f"{key} must be an integer from {low} to {high}"
        raise InvalidRequestError(msg)
    return value


def _tool_specs() -> tuple[ToolSpec, ...]:
    """Load shared run-tool definitions from the packaged template catalog.

    Returns:
        Validated tool definitions in their declared order.

    Raises:
        TypeError: When the packaged catalog is malformed.

    """
    decoded: JsonValue = cast(
        typ="JsonValue",
        val=loads(
            s=files(anchor="mcp_shipyard.hosting")
            .joinpath(
                "templates",
                "tools.tmd",
            )
            .read_text(encoding="utf-8"),
        ),
    )
    if not isinstance(decoded, list):
        msg: str = "The packaged tool catalog must be an array"
        raise TypeError(msg)
    return tuple(_tool_spec(value=value) for value in decoded)


def _tool_spec(*, value: JsonValue) -> ToolSpec:
    """Validate one packaged tool definition without executing source.

    Args:
        value: Parsed catalog entry.

    Returns:
        Validated shared tool descriptor.

    Raises:
        TypeError: When a descriptor is not an object.
        ValueError: When required descriptor fields are malformed.

    """
    if not isinstance(value, dict):
        msg: str = "Malformed packaged tool definition"
        raise TypeError(msg)
    name: JsonValue = value.get("name")
    description: JsonValue = value.get("description")
    scope: JsonValue = value.get("scope")
    properties: JsonValue = value.get("properties")
    required: JsonValue = value.get("required", [])
    if (
        not isinstance(name, str)
        or not isinstance(description, str)
        or (
            not isinstance(scope, str)
            or not isinstance(properties, dict)
            or not isinstance(required, list)
            or any(not isinstance(item, str) for item in required)
        )
    ):
        msg = "Malformed packaged tool definition fields"
        raise ValueError(msg)
    return ToolSpec(
        name=name,
        description=description,
        scope=scope,
        properties=properties,
        required=tuple(item for item in required if isinstance(item, str)),
    )
