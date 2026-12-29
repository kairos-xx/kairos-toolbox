"""HTTP interface of the job service.

:class:`JobApi` is a pure request handler: it authenticates the caller,
enforces scopes and ownership, validates input and talks to the job store.
:func:`serve` binds it to ``http.server`` for single-host use.
"""

from __future__ import annotations

from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from json import JSONDecodeError, dumps, loads
from re import fullmatch
from typing import TYPE_CHECKING, Final, final, override
from urllib.parse import parse_qs, unquote, urlsplit

from tools.conjure.job_ops import render_metrics
from tools.conjure.job_security import PolicyError, validate_image
from tools.conjure.job_store import JobSpec

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from io import BufferedIOBase
    from re import Match
    from urllib.parse import SplitResult

    from tools.conjure.job_json import JsonValue
    from tools.conjure.job_security import Credentials, Principal
    from tools.conjure.job_store import Capacity, JobRecord, JobStore


@final
class Constants:
    """Fixed values of the HTTP interface.

    Attributes:
        max_body: Largest accepted request body in bytes.
        priority_range: Inclusive limits of a job priority.
        default_limit: Log lines returned when no limit is requested.
        max_limit: Most log lines returned per request.
        max_arguments: Most command arguments in one job.
        max_attempts: Attempts granted to every submitted job.
        id_pattern: Shape of a job identifier.
        json_type: Media type of JSON responses.
        text_type: Media type of the metrics response.

    """

    max_body: Final[int] = 1048576
    priority_range: Final[tuple[int, int]] = (-100, 100)
    default_limit: Final[int] = 200
    max_limit: Final[int] = 1000
    max_arguments: Final[int] = 256
    max_attempts: Final[int] = 3
    id_pattern: Final[str] = r"[a-f0-9]{32}"
    json_type: Final[str] = "application/json"
    text_type: Final[str] = "text/plain; version=0.0.4"


@dataclass(frozen=True, slots=True, kw_only=True)
class ApiResponse:
    """An HTTP response ready to send.

    Attributes:
        status: HTTP status code.
        body: Response body.
        content_type: Media type of the body.

    """

    status: int
    body: bytes
    content_type: str


def _json(*, status: int, data: JsonValue) -> ApiResponse:
    """Build a JSON response.

    Args:
        status: HTTP status code.
        data: JSON-serializable body.

    Returns:
        The response.

    """
    return ApiResponse(
        status=status,
        body=dumps(obj=data).encode(encoding="utf-8"),
        content_type=Constants.json_type,
    )


def _view(*, job: JobRecord) -> dict[str, JsonValue]:
    """Describe a job for a client.

    Args:
        job: Stored job.

    Returns:
        Public fields only.

    """
    return {"id": job.id, "status": job.status, "exit_code": job.exit_code}


def _parse(*, body: bytes, pinned: bool) -> tuple[str, list[str], int]:
    """Validate a submission body.

    Args:
        body: JSON request body.
        pinned: Whether the image must be pinned to a digest.

    Returns:
        The image, command arguments and priority.

    Raises:
        PolicyError: When the body is not an object with a valid image,
            command and priority.

    """
    spec: JsonValue = loads(s=body)
    if not isinstance(spec, dict):
        msg: str = "body must be an object"
        raise PolicyError(msg)
    image: JsonValue = spec.get("image")
    command: JsonValue = spec.get("command")
    priority: JsonValue = spec.get("priority", 0)
    low, high = Constants.priority_range
    if (
        not isinstance(image, str)
        or not isinstance(command, list)
        or len(command) > Constants.max_arguments
        or not isinstance(priority, int)
        or isinstance(priority, bool)
        or not low <= priority <= high
    ):
        msg = "invalid image, command or priority"
        raise PolicyError(msg)
    arguments: list[str] = [i for i in command if isinstance(i, str)]
    if len(arguments) != len(command):
        msg = "invalid image, command or priority"
        raise PolicyError(msg)
    validate_image(image=image, required=pinned)
    return image, arguments, priority


class JobApi:
    """Route authenticated requests to the job store."""

    def __init__(
        self,
        *,
        store: JobStore,
        credentials: Credentials,
        need: Capacity,
        require_pinned: bool = True,
    ) -> None:
        """Create the handler.

        Args:
            store: Queue and log storage.
            credentials: Registry that authenticates callers.
            need: Resources every submitted job reserves.
            require_pinned: Whether images must be pinned to a digest.

        """
        self._store: JobStore = store
        self._credentials: Credentials = credentials
        self._need: Capacity = need
        self._pinned: bool = require_pinned

    def handle(
        self,
        *,
        method: str,
        target: str,
        headers: Mapping[str, str],
        body: bytes,
    ) -> ApiResponse:
        """Answer one request.

        Args:
            method: HTTP method.
            target: Request path and query.
            headers: Request headers, names lower-cased.
            body: Request body.

        Returns:
            The response; errors never raise.

        """
        header: str = headers.get("authorization", "")
        token: str | None = (
            header.removeprefix("Bearer ")
            if header.startswith("Bearer ")
            else None
        )
        principal: Principal | None = self._credentials.authenticate(
            token=token,
        )
        if principal is None:
            return _json(status=401, data={"error": "unauthorized"})
        if len(body) > Constants.max_body:
            return _json(status=413, data={"error": "body too large"})
        parts: SplitResult = urlsplit(url=target)
        path: str = unquote(string=parts.path)
        if method == "GET" and path == "/metrics":
            return self._metrics(principal=principal)
        if method == "POST" and path == "/jobs":
            return self._submit(
                principal=principal,
                headers=headers,
                body=body,
            )
        match: Match[str] | None = fullmatch(
            pattern=rf"/jobs/({Constants.id_pattern})(/cancel|/logs)?",
            string=path,
        )
        if match is None:
            return _json(status=404, data={"error": "not found"})
        return self._job_route(
            principal=principal,
            method=method,
            job_id=match.group(1),
            action=match.group(2) or "",
            query=parts.query,
        )

    def _metrics(self, *, principal: Principal) -> ApiResponse:
        """Render metrics for administrators.

        Args:
            principal: Authenticated caller.

        Returns:
            Prometheus text, or 403.

        """
        if not principal.permits(scope="admin"):
            return _json(status=403, data={"error": "forbidden"})
        return ApiResponse(
            status=200,
            body=render_metrics(counts=self._store.count_by_status()).encode(
                encoding="utf-8",
            ),
            content_type=Constants.text_type,
        )

    def _submit(
        self,
        *,
        principal: Principal,
        headers: Mapping[str, str],
        body: bytes,
    ) -> ApiResponse:
        """Validate and queue a job.

        Args:
            principal: Authenticated caller.
            headers: Request headers, names lower-cased.
            body: JSON request body.

        Returns:
            201 with the job, or an error status.

        """
        if not principal.permits(scope="submit"):
            return _json(status=403, data={"error": "forbidden"})
        try:
            image, command, priority = _parse(body=body, pinned=self._pinned)
        except (JSONDecodeError, PolicyError) as error:
            return _json(status=400, data={"error": str(object=error)})
        job: JobRecord = self._store.submit(
            spec=JobSpec(
                owner=principal.name,
                payload=dumps(obj={"image": image, "command": command}),
                priority=priority,
                idempotency_key=headers.get("idempotency-key"),
                capacity=self._need,
                max_attempts=Constants.max_attempts,
            ),
        )
        return _json(status=201, data=_view(job=job))

    def _job_route(
        self,
        *,
        principal: Principal,
        method: str,
        job_id: str,
        action: str,
        query: str,
    ) -> ApiResponse:
        """Serve a request about one job the caller may reach.

        Args:
            principal: Authenticated caller.
            method: HTTP method.
            job_id: Job identifier.
            action: ``""``, ``"/cancel"`` or ``"/logs"``.
            query: Query string.

        Returns:
            The response; another tenant's job looks like a missing one.

        """
        scope: str = {"": "read", "/logs": "read", "/cancel": "cancel"}[action]
        job: JobRecord | None = self._store.get(job_id=job_id)
        if job is None or not principal.permits(scope=scope, owner=job.owner):
            return _json(status=404, data={"error": "not found"})
        if action == "/cancel" and method == "POST":
            _ = self._store.cancel(job_id=job_id)
        elif action == "/logs" and method == "GET":
            return self._logs(job_id=job_id, query=query)
        elif not (action == "" and method == "GET"):
            return _json(status=405, data={"error": "method not allowed"})
        current: JobRecord | None = self._store.get(job_id=job_id)
        return _json(status=200, data=_view(job=current or job))

    def _logs(self, *, job_id: str, query: str) -> ApiResponse:
        """Return a page of log lines.

        Args:
            job_id: Job identifier.
            query: Query string with ``after`` and ``limit``.

        Returns:
            The lines and the next cursor.

        """
        values: dict[str, list[str]] = parse_qs(qs=query)
        try:
            after: int = max(int(values.get("after", ["0"])[0]), 0)
            limit: int = int(
                values.get("limit", [str(object=Constants.default_limit)])[0],
            )
        except ValueError:
            return _json(status=400, data={"error": "invalid cursor"})
        lines, cursor = self._store.read_logs(
            job_id=job_id,
            after=after,
            limit=min(max(limit, 1), Constants.max_limit),
        )
        return _json(
            status=200,
            data={
                "lines": [[seq, text] for seq, text in lines],
                "cursor": cursor,
            },
        )


def serve(*, api: JobApi, host: str, port: int) -> ThreadingHTTPServer:
    """Bind a :class:`JobApi` to an HTTP server.

    The caller runs ``serve_forever`` and ``shutdown``; the server owns no
    thread of its own.

    Args:
        api: Request handler.
        host: Address to listen on; use loopback unless behind TLS.
        port: Port to listen on; zero picks a free one.

    Returns:
        The bound, not yet running, server.

    """

    class Handler(BaseHTTPRequestHandler):
        """Adapt ``http.server`` requests to :class:`JobApi`."""

        def do_get(self) -> None:
            """Serve a GET request."""
            self._answer()

        def do_post(self) -> None:
            """Serve a POST request."""
            self._answer()

        @override
        def log_message(self, format: str, *args: str | int) -> None:
            """Silence the default per-request console logging.

            Args:
                format: Log format string.
                *args: Format arguments.

            """
            del format, args

        def __getattr__(self, name: str) -> Callable[[], None]:
            """Map the uppercase dispatch names to the lowercase handlers.

            Args:
                name: Attribute being resolved.

            Returns:
                ``do_get`` for ``do_GET`` and ``do_post`` for ``do_POST``.

            Raises:
                AttributeError: For every other missing attribute.

            """
            if name == "do_GET":
                return self.do_get
            if name == "do_POST":
                return self.do_post
            raise AttributeError(name)

        def _answer(self) -> None:
            """Read the request, call the API and write the response."""
            declared: int = int(self.headers.get("Content-Length") or 0)
            source: BufferedIOBase = self.rfile
            body: bytes = source.read(min(declared, Constants.max_body + 1))
            response: ApiResponse = api.handle(
                method=self.command,
                target=self.path,
                headers={k.lower(): v for k, v in self.headers.items()},
                body=body,
            )
            self.send_response(code=response.status)
            self.send_header(
                keyword="Content-Type",
                value=response.content_type,
            )
            self.send_header(
                keyword="Content-Length",
                value=str(object=len(response.body)),
            )
            self.end_headers()
            _ = self.wfile.write(response.body)

    return ThreadingHTTPServer((host, port), Handler)
