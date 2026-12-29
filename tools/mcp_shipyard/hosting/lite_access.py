# Copyright (c) 2026 Project contributors.
"""Access links: let an agent drive an environment from a single URL.

``POST /v1/environments/{id}/access`` (or the ``environment_access`` MCP
tool) returns a signed, time-limited link. Anyone holding it can:

* ``curl -fsSL '<script url>' | sh`` to download and run a District lite
  client already pointed at that environment, or fetch the ``client.pyz``
  itself;
* call the ``/v1/access/jobs`` routes with the token as a bearer to run
  commands in the environment and read their output.

The link is a capability: it names one tenant and one environment, expires
within a day, and cannot be used as an API key or as an invitation. Every
proxied call re-checks that the environment still exists and still belongs
to the link's tenant. The monitor records request paths only, so the token
in a download URL's query string is never stored; an HTTP server's own
access log may still hold it, which is why the token travels in the
``Authorization`` header for every call after the download.

There is no live terminal attach: commands run as District lite jobs, as
documented in ``tools/district_lite/access.py``.
"""

from __future__ import annotations

from json import JSONDecodeError, loads
from typing import TYPE_CHECKING, Annotated, Final, Protocol, cast, final
from urllib.parse import quote

from fastapi import Query, Request, Response
from fastapi.responses import PlainTextResponse

from mcp_shipyard.hosting.client import require_client
from mcp_shipyard.hosting.environment_jobs import JobRequest
from mcp_shipyard.hosting.errors import InvalidRequestError, UnauthorizedError
from mcp_shipyard.hosting.models import json_array
from tools.conjure.job_security import Principal

if TYPE_CHECKING:
    from mcp_shipyard.hosting.context import ApiContext
    from mcp_shipyard.hosting.environments import EnvironmentRecord
    from mcp_shipyard.hosting.models import JsonObject, JsonValue
    from mcp_shipyard.hosting.routes import AccessGrant, InvitationDesk, Route


@final
class Constants:
    """Fixed values of access links.

    Attributes:
        prefix: Path prefix of the capability routes.
        archive_name: File name of the downloadable client.
        scopes: Operations a link may perform on its environment.
        max_argv: Most arguments one command may have.
        max_argument: Longest single argument, in characters.
        max_timeout: Longest job time limit, in seconds.

    """

    prefix: Final[str] = "/v1/access"
    archive_name: Final[str] = "client.pyz"
    scopes: Final[frozenset[str]] = frozenset({"submit", "read", "cancel"})
    max_argv: Final[int] = 256
    max_argument: Final[int] = 8192
    max_timeout: Final[float] = 86400.0


class Authorizer(Protocol):
    """Check that an API-key principal holds a scope."""

    def __call__(self, *, request: Request, scope: str) -> Principal:
        """Authorize one request.

        Args:
            request: Incoming request, already authenticated.
            scope: Permission the route needs.

        Returns:
            The authenticated principal.

        """
        ...


class Locator(Protocol):
    """Locate the caller relative to the broker."""

    def __call__(self, *, request: Request) -> str | None:
        """Find the caller's address.

        Args:
            request: Incoming request.

        Returns:
            The client address, or ``None`` when unknown.

        """
        ...


def issue_links(
    *,
    desk: InvitationDesk,
    record: EnvironmentRecord,
    routes: tuple[Route, ...],
    fallback: str,
    seconds: float | None = None,
) -> JsonObject:
    """Mint an access link and describe how to use it.

    Args:
        desk: Signs and verifies links.
        record: Environment the link opens.
        routes: Broker endpoints for this caller, best first.
        fallback: Base URL to use when ``routes`` is empty.
        seconds: Requested lifetime; the default, capped at a day, when
            omitted.

    Returns:
        The URLs, the ``curl`` one-liner, the routes and the expiry.

    Raises:
        InvalidRequestError: When there is no endpoint to point at.

    """
    bases: tuple[str, ...] = tuple(
        route.url.rstrip("/") for route in routes
    ) or ((fallback.rstrip("/"),) if fallback else ())
    if not bases:
        msg: str = "No broker endpoint is configured to point the link at"
        raise InvalidRequestError(msg)
    token, expires = desk.issue_access(
        subject=record.owner,
        env_id=record.id,
        seconds=seconds,
    )
    encoded: str = quote(string=token, safe="")
    urls: JsonObject = {
        label: f"{bases[0]}{Constants.prefix}/{name}?t={encoded}"
        for label, name in (
            ("script", "client.sh"),
            ("client", Constants.archive_name),
            ("preset", "preset"),
        )
    }
    return {
        "env_id": record.id,
        "expires_at": expires,
        "urls": urls,
        "curl": f"curl -fsSL '{urls['script']}' | sh",
        "routes": json_array(items=list(bases)),
        "token": token,
        "note": (
            "Treat these URLs like a password. The client runs commands "
            "in the environment as jobs; it is not an attached terminal."
        ),
    }


@final
class AccessRoutes:
    """Issue access links and serve what they unlock."""

    def __init__(
        self,
        *,
        context: ApiContext,
        authorize: Authorizer,
        locate: Locator,
    ) -> None:
        """Bind the routes to the service.

        Args:
            context: Shared service collaborators.
            authorize: API-key scope check shared with the other routes.
            locate: Finds the caller's address for route ordering.

        """
        self._context: ApiContext = context
        self._authorize: Authorizer = authorize
        self._locate: Locator = locate

    async def issue(
        self,
        request: Request,
        env_id: str,
        seconds: Annotated[float | None, Query(gt=0)] = None,
    ) -> JsonObject:
        """Issue an access link for one of the caller's environments.

        Args:
            request: Incoming request.
            env_id: Environment identifier.
            seconds: Requested lifetime, capped at one day.

        Returns:
            The URLs, the ``curl`` one-liner, the routes and the expiry.

        """
        principal: Principal = self._authorize(request=request, scope="submit")
        record: EnvironmentRecord = self._context.environment_manager.get(
            principal=principal,
            env_id=env_id,
        )
        return issue_links(
            desk=self._context.invitations,
            record=record,
            routes=self._context.routes.routes(
                client=self._locate(request=request),
                access=record.policy.access,
            ),
            fallback=str(object=request.base_url),
            seconds=seconds,
        )

    async def client_script(self, request: Request) -> Response:
        """Serve the bootstrap shell script.

        Args:
            request: Incoming request carrying the link.

        Returns:
            A POSIX shell script that downloads and runs the client.

        """
        grant, record = self._open(request=request)
        token: str = self._token(request=request)
        base: str = self._bases(request=request, record=record)[0]
        return PlainTextResponse(
            content=require_client(client=self._context.client).build_script(
                env_id=grant.env_id,
                digest=require_client(client=self._context.client).digest(
                    preset=self._preset(
                        request=request,
                        grant=grant,
                        record=record,
                    ),
                ),
                archive_url=(
                    f"{base}{Constants.prefix}/{Constants.archive_name}"
                    f"?t={quote(string=token, safe='')}"
                ),
            ),
            media_type="text/x-shellscript",
            headers={"cache-control": "no-store"},
        )

    async def client_archive(self, request: Request) -> Response:
        """Serve the District lite client with its preset inside.

        Args:
            request: Incoming request carrying the link.

        Returns:
            The ``client.pyz`` zipapp.

        """
        grant, record = self._open(request=request)
        return Response(
            content=require_client(client=self._context.client).build_client(
                preset=self._preset(
                    request=request,
                    grant=grant,
                    record=record,
                ),
            ),
            media_type="application/octet-stream",
            headers={
                "cache-control": "no-store",
                "content-disposition": (
                    f'attachment; filename="{Constants.archive_name}"'
                ),
            },
        )

    async def preset(self, request: Request) -> JsonObject:
        """Describe what the link opens.

        Args:
            request: Incoming request carrying the link.

        Returns:
            The environment, its routes and the expiry; never the token.

        """
        grant, record = self._open(request=request)
        document: JsonObject = self._preset(
            request=request,
            grant=grant,
            record=record,
        )
        del document["token"]
        return document

    async def job_start(self, request: Request) -> JsonObject:
        """Start a command in the environment.

        Args:
            request: Incoming request with a JSON body.

        Returns:
            The shell's start document, including the job ``id``.

        """
        grant, _ = self._open(request=request)
        job: JobRequest = _job_of(body=await request.body())
        return self._context.environment_jobs.start(
            principal=self._principal(grant=grant),
            env_id=grant.env_id,
            job=job,
        )

    async def job_status(self, request: Request, job_id: str) -> JsonObject:
        """Report where a job stands.

        Args:
            request: Incoming request carrying the link.
            job_id: Job identifier.

        Returns:
            ``state`` and, once finished, the exit document.

        """
        grant, _ = self._open(request=request)
        return self._context.environment_jobs.status(
            principal=self._principal(grant=grant),
            env_id=grant.env_id,
            job_id=job_id,
        )

    async def job_stop(self, request: Request, job_id: str) -> JsonObject:
        """Kill a running job.

        Args:
            request: Incoming request carrying the link.
            job_id: Job identifier.

        Returns:
            Whether a running command was signalled.

        """
        grant, _ = self._open(request=request)
        return self._context.environment_jobs.stop(
            principal=self._principal(grant=grant),
            env_id=grant.env_id,
            job_id=job_id,
        )

    async def job_log(
        self,
        request: Request,
        job_id: str,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> JsonObject:
        """Read a slice of a job's output.

        Args:
            request: Incoming request carrying the link.
            job_id: Job identifier.
            offset: First byte to read.

        Returns:
            ``text`` and the ``next`` offset to resume from.

        """
        grant, _ = self._open(request=request)
        return self._context.environment_jobs.log(
            principal=self._principal(grant=grant),
            env_id=grant.env_id,
            job_id=job_id,
            offset=offset,
        )

    async def job_result(self, request: Request, job_id: str) -> JsonObject:
        """Read a finished job's result document.

        Args:
            request: Incoming request carrying the link.
            job_id: Job identifier.

        Returns:
            The parsed ``result.json`` and its status.

        """
        grant, _ = self._open(request=request)
        return self._context.environment_jobs.result(
            principal=self._principal(grant=grant),
            env_id=grant.env_id,
            job_id=job_id,
        )

    @staticmethod
    def _token(*, request: Request) -> str:
        """Extract the link from a request.

        Args:
            request: Incoming request.

        Returns:
            The bearer token, or the ``t`` query value.

        Raises:
            UnauthorizedError: When the request carries neither.

        """
        scheme, _, value = request.headers.get("authorization", "").partition(
            " ",
        )
        token: str = (
            value.strip()
            if scheme.lower() == "bearer" and value.strip()
            else request.query_params.get("t", "")
        )
        if not token:
            msg: str = "An access link is required"
            raise UnauthorizedError(msg)
        return token

    @staticmethod
    def _principal(*, grant: AccessGrant) -> Principal:
        """Act as the link's tenant with the scopes a link carries.

        Args:
            grant: Verified link.

        Returns:
            The principal job calls run as.

        """
        return Principal(name=grant.subject, scopes=Constants.scopes)

    def _open(
        self,
        *,
        request: Request,
    ) -> tuple[AccessGrant, EnvironmentRecord]:
        """Verify the link and that its environment is still the tenant's.

        Args:
            request: Incoming request.

        Returns:
            The grant and the environment it opens.

        """
        grant: AccessGrant = self._context.invitations.check_access(
            token=self._token(request=request),
        )
        record: EnvironmentRecord = self._context.environment_manager.get(
            principal=self._principal(grant=grant),
            env_id=grant.env_id,
        )
        return grant, record

    def _bases(
        self,
        *,
        request: Request,
        record: EnvironmentRecord,
    ) -> tuple[str, ...]:
        """List the broker endpoints this caller should use, best first.

        Args:
            request: Incoming request.
            record: Environment the link opens.

        Returns:
            Base URLs; the request's own base when none is configured.

        """
        return tuple(
            route.url.rstrip("/")
            for route in self._context.routes.routes(
                client=self._locate(request=request),
                access=record.policy.access,
            )
        ) or (str(object=request.base_url).rstrip("/"),)

    def _preset(
        self,
        *,
        request: Request,
        grant: AccessGrant,
        record: EnvironmentRecord,
    ) -> JsonObject:
        """Build the document the client archive is preset with.

        Args:
            request: Incoming request.
            grant: Verified link.
            record: Environment it opens.

        Returns:
            Environment, routes best first for this caller, token, expiry.

        """
        return {
            "env_id": grant.env_id,
            "routes": json_array(
                items=list(self._bases(request=request, record=record)),
            ),
            "token": self._token(request=request),
            "expires_at": grant.expires_at,
        }


def _job_of(*, body: bytes) -> JobRequest:
    """Validate a job-start body.

    Args:
        body: Raw JSON request body.

    Returns:
        The job to start.

    Raises:
        InvalidRequestError: When the body is not a valid job document.

    """
    try:
        document: JsonValue = cast(
            typ="JsonValue",
            val=loads(s=body.decode(encoding="utf-8") or "null"),
        )
    except (JSONDecodeError, UnicodeDecodeError):
        document = None
    msg: str = "Body must be {argv: [str...], cwd?: str, timeout?: number}"
    if not isinstance(document, dict):
        raise InvalidRequestError(msg)
    argv: JsonValue = document.get("argv")
    cwd: JsonValue = document.get("cwd", "")
    timeout: JsonValue = document.get("timeout", 0)
    if (
        not isinstance(argv, list)
        or not argv
        or len(argv) > Constants.max_argv
        or not all(
            isinstance(item, str) and len(item) <= Constants.max_argument
            for item in argv
        )
        or not isinstance(cwd, str)
        or isinstance(timeout, bool)
        or not isinstance(timeout, int | float)
        or not 0 <= timeout <= Constants.max_timeout
    ):
        raise InvalidRequestError(msg)
    return JobRequest(
        argv=tuple(str(object=item) for item in argv),
        cwd=cwd,
        timeout=float(timeout),
    )
