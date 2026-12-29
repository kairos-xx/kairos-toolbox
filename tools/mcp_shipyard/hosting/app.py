# Copyright (c) 2026 Project contributors.
"""FastAPI application for the public application MCP service.

A pure-ASGI middleware authenticates every HTTP request except the
health probe *before* any body is read, enforces the request-size
ceiling and records the call in the global monitor. :class:`RestApi`
then registers the routes, each of which checks its own scope.
Typed service errors map to the matching HTTP status.

This module deliberately omits ``from __future__ import annotations``:
FastAPI resolves route annotations at runtime, so every annotated type
is imported for real.
"""

from dataclasses import dataclass
from json import loads
from time import monotonic
from typing import TYPE_CHECKING, Annotated, Final, cast, final

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    Query,
    Request,
    Response,
    UploadFile,
    WebSocket,
)
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from mcp_shipyard.hosting.base64_submit import Base64Routes
from mcp_shipyard.hosting.context import ApiContext
from mcp_shipyard.hosting.environment_jobs import JobRequest
from mcp_shipyard.hosting.environments import (
    EnvironmentPolicy,
    EnvironmentRecord,
)
from mcp_shipyard.hosting.errors import (
    ForbiddenError,
    InvalidRequestError,
    NotFoundError,
    ServiceError,
    UnauthorizedError,
)
from mcp_shipyard.hosting.lite_access import AccessRoutes
from mcp_shipyard.hosting.models import (
    AccessEvent,
    JsonObject,
    JsonValue,
    Submission,
    json_array,
)
from mcp_shipyard.hosting.routes import Constants as RouteConstants
from mcp_shipyard.hosting.routes import Invitation, Route
from mcp_shipyard.hosting.settings import Constants as SettingsConstants
from mcp_shipyard.hosting.ws import monitor_websocket, run_websocket
from tools.conjure.job_security import Principal
from tools.conjure.job_store import JobRecord

if TYPE_CHECKING:
    from mcp_shipyard.hosting.hooks import HookRecord
    from mcp_shipyard.hosting.models import RunView
    from mcp_shipyard.hosting.service import RunService
    from mcp_shipyard.hosting.submitter import Submitted


@final
class Constants:
    """Fixed values of the HTTP surface.

    Attributes:
        title: OpenAPI application title.
        version: Service version reported by ``/health`` and ``/mcp``.
        bearer_prefix: Authorization scheme prefix.
        binary_media: Media type of binary report downloads.
        health_path: Unauthenticated liveness route.
        server_error: First HTTP status counted as a server error.
        denied: HTTP statuses recorded as denied accesses.
        too_large: HTTP status of an oversized request.
        unauthorized: HTTP status of an unauthenticated request.
        access_prefix: Path prefix of the capability-token routes, which
            authenticate themselves instead of using an API key.
        body_slack: Bytes allowed above the upload limit for framing.
        max_page: Most rows any list route returns.
        run_id_index: Position of the run id in a split ``/v1/runs`` path.

    """

    title: Final[str] = "application MCP"
    version: Final[str] = SettingsConstants.version
    bearer_prefix: Final[str] = "Bearer "
    binary_media: Final[str] = "application/zip"
    health_path: Final[str] = "/health"
    server_error: Final[int] = 500
    denied: Final[frozenset[int]] = frozenset({401, 403})
    too_large: Final[int] = 413
    unauthorized: Final[int] = 401
    access_prefix: Final[str] = "/v1/access/"
    body_slack: Final[int] = 1048576
    max_page: Final[int] = 1000
    run_id_index: Final[int] = 3


@dataclass(kw_only=True)
class SubmitOptions:
    """Form fields accompanying an uploaded project archive.

    Attributes:
        pipeline: Named pipeline to run.
        tools: Comma-separated tool names to run.
        includes: Comma-separated include globs.
        excludes: Comma-separated exclude globs.
        priority: Scheduling priority.
        idempotency_key: Caller dedupe key.
        webhook_url: Delivery target for run events.
        webhook_secret: Signing secret, generated when omitted.
        webhook_progress: Whether ``job.progress`` events fire.

    """

    pipeline: Annotated[str | None, Form()] = None
    tools: Annotated[str | None, Form()] = None
    includes: Annotated[str | None, Form()] = None
    excludes: Annotated[str | None, Form()] = None
    priority: Annotated[int, Form(ge=-100, le=100)] = 0
    idempotency_key: Annotated[str | None, Form()] = None
    webhook_url: Annotated[str | None, Form()] = None
    webhook_secret: Annotated[str | None, Form()] = None
    webhook_progress: Annotated[bool, Form()] = False


@final
class MonitorMiddleware:
    """Pure-ASGI gate: authenticate, bound the body, record the call."""

    def __init__(self, app: ASGIApp, *, context: ApiContext) -> None:
        """Wrap an ASGI app.

        Args:
            app: Wrapped application.
            context: Shared service collaborators.

        """
        self._app: ASGIApp = app
        self._context: ApiContext = context
        self._max_body: int = (
            context.settings.upload_max_bytes * 4 // 3 + Constants.body_slack
        )

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        """Gate and time one HTTP request.

        Unauthenticated requests (other than the health probe) and
        oversized ones are answered here, before the application reads
        any body.

        Args:
            scope: ASGI connection scope.
            receive: ASGI receive channel.
            send: ASGI send channel.

        """
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        started: float = monotonic()
        headers: Headers = Headers(scope=scope)
        principal: Principal | None = self._context.credentials.authenticate(
            token=token_of(headers=headers),
        )
        status: list[int] = [0]

        async def send_status(message: Message) -> None:
            """Remember the status the application answered with.

            Args:
                message: ASGI event about to be sent.

            """
            if message["type"] == "http.response.start":
                status[0] = int(message["status"])
            await send(message)

        try:
            refusal: Response | None = self._refusal(
                scope=scope,
                headers=headers,
                principal=principal,
            )
            if refusal is not None:
                await refusal(scope=scope, receive=receive, send=send_status)
                return
            scope.setdefault("state", {})["principal"] = principal
            await self._app(scope, receive, send_status)
        finally:
            self._record(
                scope=scope,
                principal=principal,
                status=status[0] or Constants.server_error,
                started=started,
            )

    def _refusal(
        self,
        *,
        scope: Scope,
        headers: Headers,
        principal: Principal | None,
    ) -> Response | None:
        """Decide whether to refuse a request before the app sees it.

        Args:
            scope: ASGI connection scope.
            headers: Request headers.
            principal: Authenticated tenant, if any.

        Returns:
            A ready response, or ``None`` to let the request through.

        """
        if (
            principal is None
            and scope["path"] != Constants.health_path
            and not scope["path"].startswith(Constants.access_prefix)
        ):
            return JSONResponse(
                status_code=Constants.unauthorized,
                content={"detail": "Unauthorized"},
                headers={"WWW-Authenticate": "Bearer"},
            )
        declared: str = dict(headers).get("content-length", "0")
        if declared.isdigit() and int(declared) > self._max_body:
            return JSONResponse(
                status_code=Constants.too_large,
                content={"detail": "Request body too large"},
            )
        return None

    def _record(
        self,
        *,
        scope: Scope,
        principal: Principal | None,
        status: int,
        started: float,
    ) -> None:
        """Record one handled request in the monitor.

        Args:
            scope: ASGI connection scope.
            principal: Authenticated tenant, if any.
            status: HTTP status answered.
            started: Monotonic start time of the request.

        """
        path: str = scope["path"]
        client: tuple[str, int] | None = scope.get("client")
        label: str = (
            "denied"
            if status in Constants.denied
            else "ok"
            if status < Constants.server_error
            else "error"
        )
        _ = self._context.monitor.record_access(
            event=AccessEvent(
                principal=principal.name if principal else "",
                transport="rest",
                action=f"{scope['method']} {path}",
                run_id=run_id_of(path=path),
                http_status=status,
                status=label,
                latency_ms=round(
                    number=(monotonic() - started) * 1000.0,
                    ndigits=3,
                ),
                client=f"{client[0]}:{client[1]}" if client else "",
            ),
        )


@final
class RestApi:
    """The REST, MCP and WebSocket routes of the service."""

    def __init__(self, *, context: ApiContext) -> None:
        """Bind the routes to their collaborators.

        Args:
            context: Shared service collaborators.

        """
        self._context: ApiContext = context
        self._base64: Base64Routes = Base64Routes(
            context=context,
            authorize=self._authorize,
        )
        self._access: AccessRoutes = AccessRoutes(
            context=context,
            authorize=self._authorize,
            locate=self._locate,
        )

    @staticmethod
    async def health() -> JsonObject:
        """Report liveness.

        Returns:
            Service status and version.

        """
        return {"status": "ok", "version": Constants.version}

    @staticmethod
    async def mcp_get() -> Response:
        """Refuse SSE reads on the MCP endpoint.

        Returns:
            A 405 response.

        """
        return Response(status_code=405)

    def build(self) -> FastAPI:
        """Assemble the FastAPI application.

        Returns:
            The configured application, middleware included.

        """
        app: FastAPI = FastAPI(
            title=self._context.service.application.identity.name,
            version=self._context.service.application.identity.version,
        )
        app.add_exception_handler(
            exc_class_or_status_code=ServiceError,
            handler=self._service_error,
        )
        for path, endpoint, methods in (
            ("/health", self.health, ["GET"]),
            ("/v1/runs", self.submit_run, ["POST"]),
            ("/v1/submit", self._base64.submit, ["GET"]),
            ("/v1/submit/chunk", self._base64.chunk, ["GET"]),
            ("/v1/submit/commit", self._base64.commit, ["GET"]),
            ("/v1/submit/abort", self._base64.abort, ["GET"]),
            (
                "/v1/environments/{env_id}/access",
                self._access.issue,
                ["POST"],
            ),
            ("/v1/access/client.sh", self._access.client_script, ["GET"]),
            ("/v1/access/client.pyz", self._access.client_archive, ["GET"]),
            ("/v1/access/preset", self._access.preset, ["GET"]),
            ("/v1/access/jobs", self._access.job_start, ["POST"]),
            ("/v1/access/jobs/{job_id}", self._access.job_status, ["GET"]),
            ("/v1/access/jobs/{job_id}/stop", self._access.job_stop, ["POST"]),
            ("/v1/access/jobs/{job_id}/log", self._access.job_log, ["GET"]),
            (
                "/v1/access/jobs/{job_id}/result",
                self._access.job_result,
                ["GET"],
            ),
            ("/v1/runs", self.list_runs, ["GET"]),
            ("/v1/runs/{run_id}", self.get_run, ["GET"]),
            ("/v1/runs/{run_id}", self.delete_run, ["DELETE"]),
            ("/v1/runs/{run_id}/cancel", self.cancel_run, ["POST"]),
            ("/v1/runs/{run_id}/result", self.run_result, ["GET"]),
            ("/v1/runs/{run_id}/logs", self.run_logs, ["GET"]),
            ("/v1/runs/{run_id}/progress", self.run_progress, ["GET"]),
            ("/v1/runs/{run_id}/reports", self.run_reports, ["GET"]),
            ("/v1/runs/{run_id}/reports.zip", self.run_zip, ["GET"]),
            (
                "/v1/runs/{run_id}/reports/{path:path}",
                self.run_report,
                ["GET"],
            ),
            ("/v1/hooks", self.list_hooks, ["GET"]),
            ("/v1/hooks/{run_id}", self.delete_hook, ["DELETE"]),
            ("/v1/environments", self.list_environments, ["GET"]),
            (
                "/v1/environments/{env_id}/policy",
                self.set_environment_policy,
                ["PUT"],
            ),
            (
                "/v1/environments/{agent}/{session}",
                self.ensure_environment,
                ["PUT"],
            ),
            ("/v1/environments/{env_id}", self.get_environment, ["GET"]),
            (
                "/v1/environments/{env_id}",
                self.destroy_environment,
                ["DELETE"],
            ),
            (
                "/v1/environments/{env_id}/routes",
                self.environment_routes,
                ["GET"],
            ),
            (
                "/v1/environments/{env_id}/invitation",
                self.environment_invitation,
                ["POST"],
            ),
            ("/v1/invitations/redeem", self.redeem_invitation, ["POST"]),
            ("/v1/invitations/revoke", self.revoke_invitation, ["POST"]),
            (
                "/v1/environments/{env_id}/jobs",
                self.start_environment_job,
                ["POST"],
            ),
            (
                "/v1/environments/{env_id}/jobs/{job_id}",
                self.get_environment_job,
                ["GET"],
            ),
            (
                "/v1/environments/{env_id}/jobs/{job_id}/stop",
                self.stop_environment_job,
                ["POST"],
            ),
            (
                "/v1/environments/{env_id}/jobs/{job_id}/log",
                self.environment_job_log,
                ["GET"],
            ),
            (
                "/v1/environments/{env_id}/jobs/{job_id}/result",
                self.environment_job_result,
                ["GET"],
            ),
            (
                "/v1/environments/{env_id}/jobs/{job_id}/artifacts",
                self.environment_job_artifacts,
                ["GET"],
            ),
            (
                "/v1/environments/{env_id}/jobs/{job_id}"
                "/artifacts/{path:path}",
                self.environment_job_artifact,
                ["GET"],
            ),
            ("/v1/monitor/summary", self.monitor_summary, ["GET"]),
            ("/v1/monitor/accesses", self.monitor_accesses, ["GET"]),
            ("/v1/monitor/telemetry", self.monitor_telemetry, ["GET"]),
            ("/mcp", self.mcp_endpoint, ["POST"]),
            ("/mcp", self.mcp_get, ["GET"]),
        ):
            app.add_api_route(
                path=path,
                endpoint=endpoint,
                methods=methods,
                response_model=None,
            )
        app.add_api_websocket_route(
            path="/v1/runs/{run_id}/ws",
            endpoint=self.run_ws,
        )
        app.add_api_websocket_route(
            path="/v1/monitor/ws",
            endpoint=self.monitor_ws,
        )
        app.add_middleware(
            middleware_class=MonitorMiddleware,
            context=self._context,
        )
        if self._context.managed is not None:
            app.add_api_route(
                path="/v1/workers/profiles",
                endpoint=self._context.managed.profiles,
                methods=["GET"],
                response_model=None,
            )
            app.add_api_route(
                path="/v1/workers/{operation}",
                endpoint=self._context.managed.http,
                methods=["POST"],
                response_model=None,
            )
        return app

    async def submit_run(
        self,
        request: Request,
        archive: Annotated[UploadFile, File()],
        options: Annotated[SubmitOptions, Depends()],
    ) -> JsonObject:
        """Accept one uploaded project archive as a new run.

        Args:
            request: Incoming request.
            archive: Uploaded zip/tar(.gz) project archive.
            options: Run options sent as form fields.

        Returns:
            The new run id, follow URLs and any generated webhook secret.

        """
        principal: Principal = self._authorize(request=request, scope="submit")
        submitted: Submitted = self._context.submitter.submit(
            principal=principal,
            submission=Submission(
                data=await archive.read(),
                pipeline=options.pipeline or None,
                tools=_csv(value=options.tools),
                includes=_csv(value=options.includes),
                excludes=_csv(value=options.excludes),
                priority=options.priority,
                idempotency_key=options.idempotency_key or None,
                webhook_url=options.webhook_url or None,
                webhook_secret=options.webhook_secret or None,
                webhook_progress=options.webhook_progress,
            ),
            via="rest",
        )
        result: JsonObject = {
            "run_id": submitted.job.id,
            "status": submitted.job.status,
            "urls": self._context.service.urls(run_id=submitted.job.id),
        }
        if submitted.webhook_secret:
            result["webhook_secret"] = submitted.webhook_secret
        return result

    async def list_runs(
        self,
        request: Request,
        limit: Annotated[int, Query(ge=1, le=Constants.max_page)] = 100,
    ) -> JsonObject:
        """List the caller's runs, newest first.

        Args:
            request: Incoming request.
            limit: Most runs returned.

        Returns:
            The run views.

        """
        principal: Principal = self._authorize(request=request, scope="read")
        views: tuple[RunView, ...] = self._context.service.list_runs(
            principal=principal,
            limit=limit,
        )
        return {"runs": json_array(items=[view.payload() for view in views])}

    async def get_run(self, request: Request, run_id: str) -> JsonObject:
        """Describe one run with its consolidated progress.

        Args:
            request: Incoming request.
            run_id: Job identifier.

        Returns:
            The run view plus its overall progress.

        """
        job: JobRecord = self._job(request=request, run_id=run_id)
        service: RunService = self._context.service
        payload: JsonObject = service.view(job=job).payload()
        payload["progress"] = service.activity(job=job).payload()["overall"]
        return payload

    async def cancel_run(self, request: Request, run_id: str) -> JsonObject:
        """Cancel one run.

        Args:
            request: Incoming request.
            run_id: Job identifier.

        Returns:
            The updated run view.

        """
        principal: Principal = self._authorize(request=request, scope="cancel")
        job: JobRecord = self._context.service.cancel(
            principal=principal,
            run_id=run_id,
        )
        return self._context.service.view(job=job).payload()

    async def delete_run(self, request: Request, run_id: str) -> JsonObject:
        """Destroy a finished run's environment.

        Args:
            request: Incoming request.
            run_id: Job identifier.

        Returns:
            The run id and the number of directories removed.

        """
        principal: Principal = self._authorize(request=request, scope="cancel")
        return self._context.service.purge(principal=principal, run_id=run_id)

    async def run_result(self, request: Request, run_id: str) -> JsonObject:
        """Return a run's result document.

        Args:
            request: Incoming request.
            run_id: Job identifier.

        Returns:
            Status, exit code, progress and every artifact with its URL.

        """
        job: JobRecord = self._job(request=request, run_id=run_id)
        return self._context.service.result(job=job)

    async def run_logs(
        self,
        request: Request,
        run_id: str,
        after: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=Constants.max_page)] = 200,
    ) -> JsonObject:
        """Read a run's log tail.

        Args:
            request: Incoming request.
            run_id: Job identifier.
            after: Last sequence number already seen.
            limit: Most lines returned.

        Returns:
            Log lines and the next cursor.

        """
        return self._context.service.logs(
            job=self._job(request=request, run_id=run_id),
            after=after,
            limit=limit,
        )

    async def run_progress(self, request: Request, run_id: str) -> JsonObject:
        """Read a run's consolidated ``@activity.json`` progress.

        Args:
            request: Incoming request.
            run_id: Job identifier.

        Returns:
            The consolidated activity payload.

        """
        job: JobRecord = self._job(request=request, run_id=run_id)
        return self._context.service.activity(job=job).payload()

    async def run_reports(self, request: Request, run_id: str) -> JsonObject:
        """List a run's report files.

        Args:
            request: Incoming request.
            run_id: Job identifier.

        Returns:
            Path and size of every produced file.

        """
        job: JobRecord = self._job(request=request, run_id=run_id)
        return {
            "files": json_array(items=self._context.service.reports(job=job)),
        }

    async def run_report(
        self,
        request: Request,
        run_id: str,
        path: str,
    ) -> PlainTextResponse:
        """Return one report's text content.

        Args:
            request: Incoming request.
            run_id: Job identifier.
            path: Report path relative to the results root.

        Returns:
            The report text.

        """
        job: JobRecord = self._job(request=request, run_id=run_id)
        return PlainTextResponse(
            content=self._context.service.report(job=job, path=path),
        )

    async def run_zip(self, request: Request, run_id: str) -> Response:
        """Download every report of a run as one ZIP archive.

        Args:
            request: Incoming request.
            run_id: Job identifier.

        Returns:
            The archive bytes.

        """
        job: JobRecord = self._job(request=request, run_id=run_id)
        return Response(
            content=self._context.service.application.archive(
                run_dir=self._context.service.run_dir(job=job),
            ),
            media_type=Constants.binary_media,
            headers={
                "Content-Disposition": (
                    f'attachment; filename="reports-{job.id}.zip"'
                ),
            },
        )

    async def list_hooks(self, request: Request) -> JsonObject:
        """List the caller's webhook subscriptions.

        Args:
            request: Incoming request.

        Returns:
            Subscription payloads, secrets excluded.

        """
        principal: Principal = self._authorize(request=request, scope="read")
        hooks: list[HookRecord] = self._context.registry.list(
            owner=None if principal.permits(scope="admin") else principal.name,
        )
        return {"hooks": json_array(items=[hook.payload() for hook in hooks])}

    async def delete_hook(self, request: Request, run_id: str) -> JsonObject:
        """Remove one run's webhook subscription.

        Args:
            request: Incoming request.
            run_id: Watched run.

        Returns:
            Whether a subscription was removed.

        Raises:
            NotFoundError: When the run has no subscription.
            ForbiddenError: When the subscription belongs to another
                tenant.

        """
        principal: Principal = self._authorize(request=request, scope="read")
        hook: HookRecord | None = self._context.registry.get(run_id=run_id)
        if hook is None:
            msg: str = f"Hook not found: {run_id}"
            raise NotFoundError(msg)
        if not principal.permits(scope="read", owner=hook.owner):
            msg = "Missing the required ownership"
            raise ForbiddenError(msg)
        return {"removed": self._context.registry.unregister(run_id=run_id)}

    async def list_environments(self, request: Request) -> JsonObject:
        """List the caller's environments.

        Args:
            request: Incoming request.

        Returns:
            The environment records.

        """
        principal: Principal = self._authorize(request=request, scope="read")
        records: tuple[EnvironmentRecord, ...] = (
            self._context.environment_manager.environments(
                principal=principal,
            )
        )
        return {
            "environments": json_array(
                items=[
                    self._payload(request=request, record=record)
                    for record in records
                ],
            ),
        }

    async def ensure_environment(
        self,
        request: Request,
        agent: str,
        session: str,
    ) -> JsonObject:
        """Return or create the environment of a session.

        Args:
            request: Incoming request.
            agent: Agent type.
            session: Agent session identifier.

        Returns:
            The environment record with access and routes.

        """
        principal: Principal = self._authorize(request=request, scope="submit")
        record: EnvironmentRecord = self._context.environment_manager.ensure(
            principal=principal,
            agent=agent,
            session=session,
        )
        return self._payload(request=request, record=record)

    async def get_environment(
        self,
        request: Request,
        env_id: str,
    ) -> JsonObject:
        """Describe one environment.

        Args:
            request: Incoming request.
            env_id: Environment identifier.

        Returns:
            The environment record.

        """
        principal: Principal = self._authorize(request=request, scope="read")
        record: EnvironmentRecord = self._context.environment_manager.get(
            principal=principal,
            env_id=env_id,
        )
        return self._payload(request=request, record=record)

    async def destroy_environment(
        self,
        request: Request,
        env_id: str,
    ) -> JsonObject:
        """Remove an environment and its workspace.

        Args:
            request: Incoming request.
            env_id: Environment identifier.

        Returns:
            Confirmation.

        """
        principal: Principal = self._authorize(request=request, scope="cancel")
        self._context.environment_manager.destroy(
            principal=principal,
            env_id=env_id,
        )
        return {"destroyed": env_id}

    async def set_environment_policy(
        self,
        request: Request,
        env_id: str,
    ) -> JsonObject:
        """Change an environment's policy.

        Args:
            request: Incoming request.
            env_id: Environment identifier.

        Returns:
            The updated record.

        """
        principal: Principal = self._authorize(request=request, scope="submit")
        body: bytes = await request.body()
        values: dict[str, object] = loads(s=body) if body else {}
        policy: EnvironmentPolicy = EnvironmentPolicy(
            network=str(object=values.get("network", "none")),
            cpus=float(str(object=values.get("cpus", 1.0))),
            memory_mb=int(str(object=values.get("memory_mb", 512))),
            pids=int(str(object=values.get("pids", 128))),
            idle_seconds=float(str(object=values.get("idle_seconds", 0.0))),
            access=str(object=values.get("access", "relay")),
            max_age_seconds=float(
                str(object=values.get("max_age_seconds", 0.0)),
            ),
            destroy_on_session_end=cast(
                typ="bool",
                val=values.get("destroy_on_session_end", True),
            ),
        )
        record: EnvironmentRecord = (
            self._context.environment_manager.set_policy(
                principal=principal,
                env_id=env_id,
                policy=policy,
            )
        )
        return self._payload(request=request, record=record)

    async def start_environment_job(
        self,
        request: Request,
        env_id: str,
    ) -> JsonObject:
        """Start a command in an environment.

        Args:
            request: Incoming request.
            env_id: Environment identifier.

        Returns:
            The shell's start document.

        """
        principal: Principal = self._authorize(request=request, scope="submit")
        body: bytes = await request.body()
        values: dict[str, object] = loads(s=body) if body else {}
        argv_raw: object = values.get("argv", [])
        argv: tuple[str, ...] = ()
        if isinstance(argv_raw, list):
            typed_list: list[object] = cast(typ="list[object]", val=argv_raw)
            collected: list[str] = []
            index: int = 0
            while index < len(typed_list):
                item: object = typed_list[index]
                collected.append(str(object=item))
                index += 1
            argv = tuple(collected)
        job_id_value: object = values.get("job_id")
        job_request: JobRequest = JobRequest(
            argv=argv,
            job_id=(
                str(object=job_id_value)
                if "job_id" in values and job_id_value is not None
                else None
            ),
            cwd=str(object=values.get("cwd", "")),
            timeout=float(str(object=values.get("timeout", 0.0))),
        )
        return self._context.environment_jobs.start(
            principal=principal,
            env_id=env_id,
            job=job_request,
        )

    async def get_environment_job(
        self,
        request: Request,
        env_id: str,
        job_id: str,
    ) -> JsonObject:
        """Report where a job stands.

        Args:
            request: Incoming request.
            env_id: Environment identifier.
            job_id: Job identifier.

        Returns:
            The job status document.

        """
        principal: Principal = self._authorize(request=request, scope="read")
        return self._context.environment_jobs.status(
            principal=principal,
            env_id=env_id,
            job_id=job_id,
        )

    async def stop_environment_job(
        self,
        request: Request,
        env_id: str,
        job_id: str,
    ) -> JsonObject:
        """Kill a running job.

        Args:
            request: Incoming request.
            env_id: Environment identifier.
            job_id: Job identifier.

        Returns:
            Whether a command was signalled.

        """
        principal: Principal = self._authorize(request=request, scope="cancel")
        return self._context.environment_jobs.stop(
            principal=principal,
            env_id=env_id,
            job_id=job_id,
        )

    async def environment_job_log(
        self,
        request: Request,
        env_id: str,
        job_id: str,
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int | None, Query(ge=1)] = None,
    ) -> JsonObject:
        """Read a slice of a job's output.

        Args:
            request: Incoming request.
            env_id: Environment identifier.
            job_id: Job identifier.
            offset: First byte to read.
            limit: Most bytes to read.

        Returns:
            Text and next offset.

        """
        principal: Principal = self._authorize(request=request, scope="read")
        return self._context.environment_jobs.log(
            principal=principal,
            env_id=env_id,
            job_id=job_id,
            offset=offset,
            limit=limit,
        )

    async def environment_job_result(
        self,
        request: Request,
        env_id: str,
        job_id: str,
    ) -> JsonObject:
        """Return a job's result document.

        Args:
            request: Incoming request.
            env_id: Environment identifier.
            job_id: Job identifier.

        Returns:
            The job status document and its optional ``result``.

        """
        principal: Principal = self._authorize(request=request, scope="read")
        return self._context.environment_jobs.result(
            principal=principal,
            env_id=env_id,
            job_id=job_id,
        )

    async def environment_job_artifacts(
        self,
        request: Request,
        env_id: str,
        job_id: str,
    ) -> JsonObject:
        """List a job's artifacts.

        Args:
            request: Incoming request.
            env_id: Environment identifier.
            job_id: Job identifier.

        Returns:
            The artifact paths and sizes.

        """
        principal: Principal = self._authorize(request=request, scope="read")
        return self._context.environment_jobs.artifacts(
            principal=principal,
            env_id=env_id,
            job_id=job_id,
        )

    async def environment_job_artifact(
        self,
        request: Request,
        env_id: str,
        job_id: str,
        path: str,
    ) -> FileResponse:
        """Download one artifact of a job.

        Args:
            request: Incoming request.
            env_id: Environment identifier.
            job_id: Job identifier.
            path: Artifact path below the job's artifacts directory.

        Returns:
            The file content.

        """
        principal: Principal = self._authorize(request=request, scope="read")
        return FileResponse(
            path=self._context.environment_jobs.artifact_path(
                principal=principal,
                env_id=env_id,
                job_id=job_id,
                relative=path,
            ),
        )

    async def environment_routes(
        self,
        request: Request,
        env_id: str,
    ) -> JsonObject:
        """List the endpoints that reach an environment, for this caller.

        Args:
            request: Incoming request.
            env_id: Environment identifier.

        Returns:
            Where the caller is (``location``) and the ordered routes.

        """
        principal: Principal = self._authorize(request=request, scope="read")
        record: EnvironmentRecord = self._context.environment_manager.get(
            principal=principal,
            env_id=env_id,
        )
        client: str | None = _client_of(
            request=request,
            trust_forwarded=self._context.settings.trust_forwarded,
        )
        return {
            "location": self._context.routes.classify(client=client),
            "routes": json_array(
                items=[
                    route.payload()
                    for route in self._context.routes.routes(
                        client=client,
                        access=record.policy.access,
                    )
                ],
            ),
        }

    async def environment_invitation(
        self,
        request: Request,
        env_id: str,
    ) -> JsonObject:
        """Issue a signed, single-use invitation to an environment.

        Args:
            request: Incoming request.
            env_id: Environment identifier.

        Returns:
            The signed ``uri``, its expiry and the routes it carries.

        """
        principal: Principal = self._authorize(
            request=request,
            scope="submit",
        )
        record: EnvironmentRecord = self._context.environment_manager.get(
            principal=principal,
            env_id=env_id,
        )
        routes: tuple[Route, ...] = self._context.routes.invitation_routes(
            access=record.policy.access,
        )
        uri, expires = self._context.invitations.issue(
            subject=record.owner,
            env_id=record.id,
            shell_owner=record.policy.shell_owner,
            routes=routes,
        )
        return {
            "uri": uri,
            "expires_at": expires,
            "routes": json_array(items=[route.payload() for route in routes]),
        }

    async def revoke_invitation(self, request: Request) -> JsonObject:
        """Revoke an invitation before it is redeemed.

        Args:
            request: Authenticated JSON request carrying ``uri``.

        Returns:
            Confirmation that the invitation is no longer redeemable.

        Raises:
            InvalidRequestError: When the request has no invitation URI.

        """
        principal: Principal = self._authorize(request=request, scope="submit")
        values: JsonValue = loads(s=await request.body() or b"{}")
        if not isinstance(values, dict) or not isinstance(
            uri := values.get("uri"),
            str,
        ):
            msg: str = "Body must carry a uri"
            raise InvalidRequestError(msg)
        self._context.invitations.revoke(uri=uri, principal=principal)
        return {"revoked": True}

    async def redeem_invitation(self, request: Request) -> JsonObject:
        """Verify and consume an invitation.

        Args:
            request: Incoming request with a JSON ``uri`` field.

        Returns:
            The environment, its shell owner and the routes ordered for
            this caller.

        Raises:
            InvalidRequestError: When the body carries no ``uri``.

        """
        principal: Principal = self._authorize(request=request, scope="read")
        values: dict[str, object] = loads(s=await request.body() or b"{}")
        uri: object = values.get("uri")
        if not isinstance(uri, str):
            msg: str = "Body must carry a uri"
            raise InvalidRequestError(msg)
        invitation: Invitation = self._context.invitations.redeem(
            uri=uri,
            principal=principal,
        )
        client: str | None = _client_of(
            request=request,
            trust_forwarded=self._context.settings.trust_forwarded,
        )
        allowed: set[str] = {route.kind for route in invitation.routes}
        ordered: tuple[Route, ...] = tuple(
            route
            for route in self._context.routes.routes(
                client=client,
                access="both",
            )
            if route.kind in allowed
        )
        return {
            "env_id": invitation.env_id,
            "shell_owner": invitation.shell_owner,
            "expires_at": invitation.expires_at,
            "routes": json_array(items=[route.payload() for route in ordered]),
        }

    async def monitor_summary(self, request: Request) -> JsonObject:
        """Return the monitor overview.

        Args:
            request: Incoming request.

        Returns:
            Totals, transports, statuses and the latest telemetry.

        """
        _ = self._authorize(request=request, scope="admin")
        payload: JsonObject = self._context.monitor.summary()
        payload["active_runs"] = self._context.active_runs()
        return payload

    async def monitor_accesses(
        self,
        request: Request,
        after: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=Constants.max_page)] = 200,
        transport: str | None = None,
        run_id: str | None = None,
    ) -> JsonObject:
        """Read the access history.

        Args:
            request: Incoming request.
            after: Last sequence number already seen.
            limit: Most rows returned.
            transport: Filter to one transport.
            run_id: Filter to one run.

        Returns:
            Rows and the next cursor.

        """
        _ = self._authorize(request=request, scope="admin")
        rows, cursor = self._context.monitor.accesses(
            after=after,
            limit=limit,
            transport=transport,
            run_id=run_id,
        )
        return {"rows": json_array(items=rows), "cursor": cursor}

    async def monitor_telemetry(
        self,
        request: Request,
        since_ms: Annotated[int, Query(ge=0)] = 0,
        after: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=Constants.max_page)] = 200,
    ) -> JsonObject:
        """Read the telemetry history.

        Args:
            request: Incoming request.
            since_ms: Earliest row timestamp in epoch milliseconds.
            after: Last sequence number already seen.
            limit: Most rows returned.

        Returns:
            Rows and the next cursor.

        """
        _ = self._authorize(request=request, scope="admin")
        rows, cursor = self._context.monitor.telemetry(
            since_ms=since_ms,
            after=after,
            limit=limit,
        )
        return {"rows": json_array(items=rows), "cursor": cursor}

    async def mcp_endpoint(self, request: Request) -> Response:
        """Handle one MCP JSON-RPC request.

        Args:
            request: Incoming request.

        Returns:
            The JSON-RPC response, or an empty 202 for notifications.

        """
        reply, status = self._context.mcp.handle(
            body=await request.body(),
            principal=request.state.principal,
        )
        if reply is None:
            return Response(status_code=status)
        return JSONResponse(content=reply, status_code=status)

    async def run_ws(self, websocket: WebSocket, run_id: str) -> None:
        """Serve one run's live progress socket.

        Args:
            websocket: Incoming socket.
            run_id: Run to follow.

        """
        await run_websocket(
            websocket=websocket,
            run_id=run_id,
            context=self._context,
        )

    async def monitor_ws(self, websocket: WebSocket) -> None:
        """Serve the global monitor feed.

        Args:
            websocket: Incoming socket.

        """
        await monitor_websocket(websocket=websocket, context=self._context)

    @staticmethod
    async def _service_error(
        _request: Request,
        error: Exception,
    ) -> JSONResponse:
        """Map typed service errors to HTTP statuses.

        Args:
            _request: Failed request.
            error: The raised exception, always a ``ServiceError``.

        Returns:
            The JSON problem body.

        """
        status: int = (
            error.status_code if isinstance(error, ServiceError) else 500
        )
        return JSONResponse(
            status_code=status,
            content={"detail": str(object=error)},
        )

    @staticmethod
    def _authorize(*, request: Request, scope: str) -> Principal:
        """Check the authenticated principal holds a scope.

        Args:
            request: Incoming request, already authenticated by the
                middleware.
            scope: Permission the route needs.

        Returns:
            The authenticated principal.

        Raises:
            UnauthorizedError: When no principal was authenticated.
            ForbiddenError: When the principal lacks the scope.

        """
        principal: Principal | None = getattr(request.state, "principal", None)
        if principal is None:
            msg: str = "Unauthorized"
            raise UnauthorizedError(msg)
        if not principal.permits(scope=scope):
            msg = "Forbidden"
            raise ForbiddenError(msg)
        return principal

    def _locate(self, *, request: Request) -> str | None:
        """Find the caller's address for route ordering.

        Args:
            request: Incoming request.

        Returns:
            The client address honoring the forwarded-header policy.

        """
        return _client_of(
            request=request,
            trust_forwarded=self._context.settings.trust_forwarded,
        )

    def _payload(
        self,
        *,
        request: Request,
        record: EnvironmentRecord,
    ) -> JsonObject:
        """Serialize an environment for the caller making the request.

        Args:
            request: Incoming request, which fixes the route order.
            record: The environment record.

        Returns:
            Its JSON form with routes ordered for this caller.

        """
        return _environment_payload(
            record=record,
            routes=self._context.routes.routes(
                client=_client_of(
                    request=request,
                    trust_forwarded=self._context.settings.trust_forwarded,
                ),
                access=record.policy.access,
            ),
        )

    def _job(self, *, request: Request, run_id: str) -> JobRecord:
        """Resolve a run the caller may read.

        Args:
            request: Incoming request.
            run_id: Job identifier.

        Returns:
            The authorized job record.

        """
        return self._context.service.job(
            principal=self._authorize(request=request, scope="read"),
            run_id=run_id,
            scope="read",
        )


def create_app(*, context: ApiContext) -> FastAPI:
    """Build the service's FastAPI application.

    Args:
        context: Shared service collaborators.

    Returns:
        The configured FastAPI application.

    """
    return RestApi(context=context).build()


def token_of(*, headers: Headers) -> str | None:
    """Extract the API key from request headers.

    Args:
        headers: Request headers.

    Returns:
        The bearer token or ``X-API-Key`` value, or ``None``.

    """
    fields: dict[str, str] = dict(headers)
    header: str = fields.get("authorization", "")
    if header.startswith(Constants.bearer_prefix):
        return header.removeprefix(Constants.bearer_prefix).strip()
    return fields.get("x-api-key")


def run_id_of(*, path: str) -> str | None:
    """Extract a run id from a request path.

    Args:
        path: URL path.

    Returns:
        The run id segment of ``/v1/runs/<id>/...``, or ``None``.

    """
    parts: list[str] = path.split(sep="/")
    if (
        parts[1:3] == ["v1", "runs"]
        and len(parts) > Constants.run_id_index
        and parts[Constants.run_id_index]
    ):
        return parts[Constants.run_id_index]
    return None


def _environment_payload(
    *,
    record: EnvironmentRecord,
    routes: tuple[Route, ...],
) -> JsonObject:
    """Serialize an environment record with the routes offered.

    Args:
        record: The environment record.
        routes: Endpoints offered to this caller, most direct first.

    Returns:
        Its JSON form; ``container_endpoint`` explains why no direct
        container endpoint exists when the policy asks for one.

    """
    document: JsonObject = {
        "id": record.id,
        "owner": record.owner,
        "agent": record.agent,
        "session": record.session,
        "state": record.state,
        "policy": {
            "network": record.policy.network,
            "cpus": record.policy.cpus,
            "memory_mb": record.policy.memory_mb,
            "pids": record.policy.pids,
            "idle_seconds": record.policy.idle_seconds,
            "max_age_seconds": record.policy.max_age_seconds,
            "destroy_on_session_end": record.policy.destroy_on_session_end,
            "access": record.policy.access,
        },
        "shell_owner": record.policy.shell_owner,
        "access": record.policy.access,
        "routes": json_array(items=[route.payload() for route in routes]),
        "created": record.created,
        "seen": record.seen,
    }
    if record.policy.access in {"direct", "both"}:
        document["container_endpoint"] = {
            "available": False,
            "reason": RouteConstants.no_container_endpoint,
        }
    return document


def _client_of(*, request: Request, trust_forwarded: bool) -> str | None:
    """Name the caller's network address.

    Args:
        request: Incoming request.
        trust_forwarded: Whether ``X-Forwarded-For`` may be believed.

    Returns:
        The first forwarded address when trusted and present, otherwise
        the socket peer; ``None`` when neither is known.

    """
    forwarded: str = request.headers.get("x-forwarded-for", "")
    if trust_forwarded and forwarded:
        return forwarded.split(sep=",", maxsplit=1)[0].strip()
    return request.client.host if request.client else None


def _csv(*, value: str | None) -> tuple[str, ...]:
    """Split a comma-separated form field.

    Args:
        value: Raw field value.

    Returns:
        Trimmed non-empty items.

    """
    if not value:
        return ()
    return tuple(item.strip() for item in value.split(sep=",") if item.strip())
