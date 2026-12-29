"""Typed client for the job service's REST interface.

The client builds requests and decodes responses; sending them is delegated
to a :class:`Transport`, so tests need no network and callers may bring their
own HTTP stack. :class:`HttpTransport` is the dependency-free default.
"""

from __future__ import annotations

from dataclasses import dataclass
from http.client import HTTPConnection, HTTPSConnection
from json import JSONDecodeError, dumps, loads
from typing import TYPE_CHECKING, Final, Protocol, final
from urllib.parse import quote, urlsplit

if TYPE_CHECKING:
    from http.client import HTTPResponse
    from urllib.parse import SplitResult

    from tools.conjure.job_json import JsonValue


class ClientError(RuntimeError):
    """Raised when the service answers with an error or invalid JSON."""


@final
class Constants:
    """Fixed values of the client.

    Attributes:
        ok_limit: First status code that is not a success.
        timeout: Seconds before a request is abandoned.
        content_type: Media type of request bodies.
        pair_length: Fields in one log entry, the sequence and the text.

    """

    ok_limit: Final[int] = 300
    timeout: Final[float] = 30.0
    content_type: Final[str] = "application/json"
    pair_length: Final[int] = 2


@dataclass(frozen=True, slots=True, kw_only=True)
class Reply:
    """A transport response.

    Attributes:
        status: HTTP status code.
        body: Raw response body.

    """

    status: int
    body: bytes


@dataclass(frozen=True, slots=True, kw_only=True)
class JobView:
    """A job as the service reports it.

    Attributes:
        id: Job identifier.
        status: Current status.
        exit_code: Final exit status, if finished.

    """

    id: str
    status: str
    exit_code: int | None


@dataclass(frozen=True, slots=True, kw_only=True)
class LogPage:
    """A page of log lines.

    Attributes:
        lines: ``(sequence, text)`` pairs in order.
        cursor: Value to pass as ``after`` for the next page.

    """

    lines: tuple[tuple[int, str], ...]
    cursor: int


class Transport(Protocol):
    """Sends one HTTP request."""

    def send(
        self,
        *,
        method: str,
        path: str,
        headers: dict[str, str],
        body: bytes | None,
    ) -> Reply:
        """Perform the request and return the reply.

        Args:
            method: HTTP method.
            path: Path and query beginning with ``/``.
            headers: Request headers.
            body: Request body, if any.

        Returns:
            The status and body, including for error statuses.

        """
        ...


class HttpTransport:
    """Transport built on ``http.client``, restricted to HTTP(S) URLs."""

    def __init__(self, *, base_url: str) -> None:
        """Create the transport.

        Args:
            base_url: Service root such as ``https://jobs.example``.

        Raises:
            ClientError: When the URL is not HTTP or HTTPS, or has no host.

        """
        parts: SplitResult = urlsplit(url=base_url)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            msg: str = "Service URL must be an http or https URL with a host"
            raise ClientError(msg)
        self._secure: bool = parts.scheme == "https"
        self._host: str = parts.hostname
        self._port: int | None = parts.port
        self._prefix: str = parts.path.rstrip("/")

    def send(
        self,
        *,
        method: str,
        path: str,
        headers: dict[str, str],
        body: bytes | None,
    ) -> Reply:
        """Perform the request.

        Args:
            method: HTTP method.
            path: Path and query beginning with ``/``.
            headers: Request headers.
            body: Request body, if any.

        Returns:
            The status and body, including for error statuses.

        """
        connection: HTTPConnection = (
            HTTPSConnection if self._secure else HTTPConnection
        )(host=self._host, port=self._port, timeout=Constants.timeout)
        try:
            connection.request(
                method=method,
                url=self._prefix + path,
                body=body,
                headers=headers,
            )
            response: HTTPResponse = connection.getresponse()
            return Reply(status=response.status, body=response.read())
        finally:
            connection.close()


class JobClient:
    """High-level operations against the job service."""

    def __init__(self, *, transport: Transport, api_key: str) -> None:
        """Create the client.

        Args:
            transport: How requests reach the service.
            api_key: Credential sent as a bearer token.

        """
        self._transport: Transport = transport
        self._headers: dict[str, str] = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": Constants.content_type,
        }

    def submit(
        self,
        *,
        image: str,
        command: list[str],
        priority: int = 0,
        idempotency_key: str | None = None,
    ) -> JobView:
        """Queue a job.

        Args:
            image: Image reference to run.
            command: Command and arguments.
            priority: Larger runs first.
            idempotency_key: Key making a retried submission safe.

        Returns:
            The queued job.

        """
        payload: dict[str, JsonValue] = {
            "image": image,
            "command": [*command],
            "priority": priority,
        }
        extra: dict[str, str] = (
            {}
            if idempotency_key is None
            else {"Idempotency-Key": idempotency_key}
        )
        return self._job(
            data=self._call(
                method="POST",
                path="/jobs",
                body=dumps(obj=payload).encode(encoding="utf-8"),
                extra=extra,
            ),
        )

    def get(self, *, job_id: str) -> JobView:
        """Fetch a job.

        Args:
            job_id: Job identifier.

        Returns:
            The job.

        """
        return self._job(
            data=self._call(
                method="GET",
                path=f"/jobs/{quote(string=job_id, safe='')}",
            ),
        )

    def cancel(self, *, job_id: str) -> JobView:
        """Cancel a job.

        Args:
            job_id: Job identifier.

        Returns:
            The job after cancellation.

        """
        return self._job(
            data=self._call(
                method="POST",
                path=f"/jobs/{quote(string=job_id, safe='')}/cancel",
            ),
        )

    def logs(
        self,
        *,
        job_id: str,
        after: int = 0,
        limit: int = 200,
    ) -> LogPage:
        """Read log lines after a cursor.

        Args:
            job_id: Job identifier.
            after: Last sequence number already seen.
            limit: Most lines to return.

        Returns:
            The lines and the next cursor.

        Raises:
            ClientError: When the response is not shaped as expected.

        """
        name: str = quote(string=job_id, safe="")
        data: dict[str, JsonValue] = self._call(
            method="GET",
            path=f"/jobs/{name}/logs?after={after}&limit={limit}",
        )
        lines: JsonValue = data.get("lines")
        cursor: JsonValue = data.get("cursor")
        if not isinstance(lines, list) or not isinstance(cursor, int):
            msg: str = "Unexpected log response"
            raise ClientError(msg)
        pairs: list[tuple[int, str]] = []
        for item in lines:
            if (
                not isinstance(item, list)
                or len(item) != Constants.pair_length
                or not isinstance(item[0], int)
                or not isinstance(item[1], str)
            ):
                msg = "Unexpected log response"
                raise ClientError(msg)
            pairs.append((item[0], item[1]))
        return LogPage(lines=tuple(pairs), cursor=cursor)

    @staticmethod
    def _job(*, data: dict[str, JsonValue]) -> JobView:
        """Build a job view from a decoded object.

        Args:
            data: Decoded response.

        Returns:
            The job view.

        Raises:
            ClientError: When required fields are missing or mistyped.

        """
        job_id: JsonValue = data.get("id")
        status: JsonValue = data.get("status")
        code: JsonValue = data.get("exit_code")
        if (
            not isinstance(job_id, str)
            or not isinstance(status, str)
            or not (code is None or isinstance(code, int))
        ):
            msg: str = "Unexpected job response"
            raise ClientError(msg)
        return JobView(id=job_id, status=status, exit_code=code)

    def _call(
        self,
        *,
        method: str,
        path: str,
        body: bytes | None = None,
        extra: dict[str, str] | None = None,
    ) -> dict[str, JsonValue]:
        """Send a request and decode the JSON object it returns.

        Args:
            method: HTTP method.
            path: Path and query.
            body: Request body, if any.
            extra: Additional headers.

        Returns:
            The decoded response object.

        Raises:
            ClientError: On an error status or a body that is not a JSON
                object.

        """
        reply: Reply = self._transport.send(
            method=method,
            path=path,
            headers={**self._headers, **(extra or {})},
            body=body,
        )
        if reply.status >= Constants.ok_limit:
            msg: str = f"Service returned HTTP {reply.status}"
            raise ClientError(msg)
        try:
            data: JsonValue = loads(s=reply.body)
        except JSONDecodeError as error:
            msg = "Service returned invalid JSON"
            raise ClientError(msg) from error
        if not isinstance(data, dict):
            msg = "Service returned a non-object response"
            raise ClientError(msg)
        return data
