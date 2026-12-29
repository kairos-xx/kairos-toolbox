# Copyright (c) 2026 Project contributors.
"""MCP Streamable HTTP transport for the District web dashboard.

The endpoint serves the same protocol core as the stdio server, so a
remote agent reaching the dashboard through its tunnel, or a local one on
the LAN, sees identical tools, resources and prompts. Requests are plain
JSON ``POST`` calls answered with JSON; sessions are tracked with
``Mcp-Session-Id``. Every request is authenticated by the dashboard's
pairing credentials: an owner session cookie, or the same value sent as
``Authorization: Bearer``.
"""

from __future__ import annotations

from ipaddress import ip_address
from json import JSONDecodeError, loads
from secrets import token_urlsafe
from time import monotonic
from typing import TYPE_CHECKING, Final, Protocol, final

from fastapi import Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse
from starlette.concurrency import run_in_threadpool

from mcp_shipyard.monitoring.telemetry import CallRecord, HistoryQuery, Origin
from mcp_shipyard.monitoring.telemetry import Constants as TelemetryConstants

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from mcp_shipyard.monitoring.endpoint import McpEndpoint
    from mcp_shipyard.monitoring.json_types import JsonObject, JsonValue
    from mcp_shipyard.monitoring.telemetry import McpTelemetry


class PeerClassifier(Protocol):
    """Classify trusted socket peers without choosing an application's LAN."""

    def __call__(self, *, peer: str) -> str:
        """Classify the actual socket address.

        Args:
            peer: Address obtained from the connection, never a proxy header.

        Returns:
            Operator-defined origin classification.

        """
        ...


def classify_peer(*, peer: str) -> str:
    """Recognize loopback without guessing whether other hosts share a LAN.

    Args:
        peer: Actual socket address.

    Returns:
        Loopback or other; applications can inject a richer classifier.

    """
    try:
        return "loopback" if ip_address(address=peer).is_loopback else "other"
    except ValueError:
        return "other"


@final
class Constants:
    """Group HTTP transport names and limits.

    Attributes:
        session_header: Header carrying the MCP session identifier.
        version_header: Header carrying the negotiated protocol revision.
        trace_header: W3C trace context request header.
        trace_fields: Field count of a W3C ``traceparent`` value.
        trace_id_length: Length of the trace id field.
        content_type: Only accepted request media type.
        session_ttl_seconds: Idle time after which a session is dropped.
        session_limit: Most sessions kept at once.
        transport: Transport name recorded in telemetry.
        ok: HTTP status of a served request.
        accepted: HTTP status of a notification.
        no_content: HTTP status of a closed session.
        bad_request: HTTP status of a malformed request.
        unauthorized: HTTP status when no valid credential was sent.
        forbidden: HTTP status when the credential may not do this.
        not_found: HTTP status of an unknown session.
        method_not_allowed: HTTP status of an unsupported verb.
        too_large: HTTP status of an oversized body.
        unsupported_media: HTTP status of a non-JSON body.
        reasons: HTTP status for each access refusal reason.

    """

    session_header: Final[str] = "mcp-session-id"
    version_header: Final[str] = "mcp-protocol-version"
    trace_header: Final[str] = "traceparent"
    trace_fields: Final[int] = 4
    trace_id_length: Final[int] = 32
    content_type: Final[str] = "application/json"
    session_ttl_seconds: Final[float] = 3600.0
    session_limit: Final[int] = 1000
    transport: Final[str] = "http"
    ok: Final[int] = 200
    accepted: Final[int] = 202
    no_content: Final[int] = 204
    bad_request: Final[int] = 400
    unauthorized: Final[int] = 401
    forbidden: Final[int] = 403
    not_found: Final[int] = 404
    method_not_allowed: Final[int] = 405
    too_large: Final[int] = 413
    unsupported_media: Final[int] = 415
    reasons: Final[tuple[tuple[str, int], ...]] = (
        ("unauthorized", 401),
        ("forbidden", 403),
        ("view_only", 403),
    )


class McpAccess(Protocol):
    """Decide whether a request may use the MCP endpoint."""

    def __call__(
        self,
        *,
        headers: Mapping[str, str],
        cookies: Mapping[str, str],
    ) -> str:
        """Check a request's credentials.

        Args:
            headers: Request headers, lower-case keys.
            cookies: Request cookies.

        Returns:
            An empty string when allowed, otherwise ``unauthorized``,
            ``forbidden`` or ``view_only``.

        """
        ...


@final
class McpSessions:
    """Track open MCP sessions with an idle timeout and a hard cap."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] = monotonic,
        ttl: float = Constants.session_ttl_seconds,
        limit: int = Constants.session_limit,
    ) -> None:
        """Create an empty table.

        Args:
            clock: Monotonic clock in seconds.
            ttl: Idle seconds before a session expires.
            limit: Most sessions kept; the oldest is dropped past it.

        """
        self._clock: Callable[[], float] = clock
        self._ttl: float = ttl
        self._limit: int = limit
        self._seen: dict[str, float] = {}

    def open(self) -> str:
        """Create a session.

        Returns:
            A fresh unguessable identifier.

        """
        self._expire()
        while len(self._seen) >= self._limit:
            _ = self._seen.pop(next(iter(self._seen)))
        identifier: str = token_urlsafe(nbytes=16)
        self._seen[identifier] = self._clock()
        return identifier

    def touch(self, *, identifier: str) -> bool:
        """Mark a session as used.

        Args:
            identifier: Session identifier.

        Returns:
            ``False`` when the session is unknown or expired.

        """
        self._expire()
        if identifier not in self._seen:
            return False
        self._seen[identifier] = self._clock()
        return True

    def close(self, *, identifier: str) -> bool:
        """End a session.

        Args:
            identifier: Session identifier.

        Returns:
            Whether the session existed.

        """
        return self._seen.pop(identifier, None) is not None

    def __len__(self) -> int:
        """Count the live sessions.

        Returns:
            Number of unexpired sessions.

        """
        self._expire()
        return len(self._seen)

    def _expire(self) -> None:
        """Drop sessions idle for longer than the timeout."""
        cutoff: float = self._clock() - self._ttl
        for identifier in [
            key for key, seen in self._seen.items() if seen < cutoff
        ]:
            del self._seen[identifier]


@final
class McpHttpRoutes:
    """Serve MCP over HTTP, plus its metrics and statistics."""

    def __init__(
        self,
        *,
        server: McpEndpoint,
        access: McpAccess,
        sessions: McpSessions | None = None,
        classify_peer: PeerClassifier = classify_peer,
        realm: str = "mcp",
    ) -> None:
        """Bind the routes to a protocol core and an access policy.

        Args:
            server: Protocol core shared with the stdio server.
            access: Decides whether a request is allowed.
            sessions: Session table; a fresh one when omitted.
            classify_peer: Operator-supplied origin classifier.
            realm: Authentication realm, independent of the application.

        """
        self._server: McpEndpoint = server
        self._access: McpAccess = access
        self.sessions: McpSessions = sessions or McpSessions()
        self._classify_peer: PeerClassifier = classify_peer
        self._realm: str = realm

    async def post(self, request: Request) -> Response:
        """Handle one JSON-RPC message.

        Args:
            request: Incoming request.

        Returns:
            The JSON-RPC reply, ``202`` for a notification, or an error.

        """
        if (refusal := self._refuse(request=request)) is not None:
            return refusal
        if (invalid := self._preflight(request=request)) is not None:
            return invalid
        body: bytes = await request.body()
        initializing: bool = self._is_initialize(body=body)
        session: str = request.headers.get(Constants.session_header, "")
        if initializing:
            session = self.sessions.open()
        elif session and not self.sessions.touch(identifier=session):
            return self._reject(
                request=request,
                reason="unknown_session",
                status=Constants.not_found,
            )
        reply: JsonObject | None = await run_in_threadpool(
            func=self._server.handle,
            body=body,
            origin=self._origin(request=request, session=session),
        )
        if reply is None:
            return Response(status_code=Constants.accepted)
        failed: bool = isinstance(reply.get("error"), dict)
        if initializing and failed:
            _ = self.sessions.close(identifier=session)
        headers: dict[str, str] = (
            {Constants.session_header: session}
            if initializing and not failed
            else {}
        )
        status: int = (
            Constants.bad_request
            if failed and self._is_framing_error(reply=reply)
            else Constants.ok
        )
        return JSONResponse(
            content=reply,
            status_code=status,
            headers={**headers, "cache-control": "no-store"},
        )

    async def get(self, request: Request) -> Response:
        """Refuse the server-initiated event stream, which is not offered.

        Args:
            request: Incoming request.

        Returns:
            ``405`` naming ``POST`` as the allowed verb.

        """
        if (refusal := self._refuse(request=request)) is not None:
            return refusal
        return Response(
            status_code=Constants.method_not_allowed,
            headers={"allow": "POST, DELETE"},
        )

    async def delete(self, request: Request) -> Response:
        """End the caller's MCP session.

        Args:
            request: Incoming request.

        Returns:
            ``204`` when the session ended, ``404`` when it was unknown.

        """
        if (refusal := self._refuse(request=request)) is not None:
            return refusal
        session: str = request.headers.get(Constants.session_header, "")
        if session and self.sessions.close(identifier=session):
            return Response(status_code=Constants.no_content)
        return self._reject(
            request=request,
            reason="unknown_session",
            status=Constants.not_found,
        )

    async def metrics(self, request: Request) -> Response:
        """Serve this process's counters for Prometheus.

        Args:
            request: Incoming request.

        Returns:
            Prometheus text, or an access refusal.

        """
        if (refusal := self._refuse(request=request)) is not None:
            return refusal
        return PlainTextResponse(
            content=self._server.telemetry.prometheus(),
            media_type="text/plain; version=0.0.4",
            headers={"cache-control": "no-store"},
        )

    async def stats(self, request: Request) -> Response:
        """Serve the telemetry snapshot as JSON.

        Args:
            request: Incoming request.

        Returns:
            Statistics for this process or, with ``?scope=all``, for every
            District MCP server sharing the audit log.

        """
        if (refusal := self._refuse(request=request)) is not None:
            return refusal
        scope: str = (
            "all" if request.query_params.get("scope") == "all" else "process"
        )
        raw: str = request.query_params.get("recent", "")
        snapshot: JsonObject = await run_in_threadpool(
            func=self._server.stats,
            scope=scope,
            recent=(
                min(int(raw), TelemetryConstants.recent_limit)
                if raw.isdigit() and int(raw) > 0
                else TelemetryConstants.snapshot_recent
            ),
        )
        return JSONResponse(
            content={
                **snapshot,
                "scope": scope,
                "sessions": len(self.sessions),
                "read_only": self._server.read_only,
            },
            headers={"cache-control": "no-store"},
        )

    async def history(self, request: Request) -> Response:
        """Search the stored calls of every District MCP server.

        Args:
            request: Incoming request; the query string carries the
                filters ``tool``, ``outcome``, ``client``, ``origin``,
                ``peer``, ``session``, ``text``, ``since``, ``until`` and
                ``limit``.

        Returns:
            Matching calls, newest first, with usage, payload metadata
            and origin.

        """
        if (refusal := self._refuse(request=request)) is not None:
            return refusal
        limit: str = request.query_params.get("limit", "")
        calls: list[JsonObject] = await run_in_threadpool(
            func=self._server.history,
            scope=request.query_params.get("scope", "all"),
            query=HistoryQuery(
                tool=request.query_params.get("tool", ""),
                outcome=request.query_params.get("outcome", ""),
                client=request.query_params.get("client", ""),
                origin=request.query_params.get("origin", ""),
                peer=request.query_params.get("peer", ""),
                session=request.query_params.get("session", ""),
                text=request.query_params.get("text", ""),
                since=request.query_params.get("since", ""),
                until=request.query_params.get("until", ""),
                limit=int(limit)
                if limit.isdigit() and int(limit) > 0
                else 100,
            ),
        )
        return JSONResponse(
            content={"calls": calls, "count": len(calls)},
            headers={"cache-control": "no-store"},
        )

    @staticmethod
    def _is_initialize(*, body: bytes) -> bool:
        """Tell whether a body is an ``initialize`` request.

        Args:
            body: Raw request body.

        Returns:
            ``True`` for a JSON-RPC ``initialize`` request.

        """
        try:
            document: JsonValue = loads(s=body.decode(encoding="utf-8"))
        except (JSONDecodeError, UnicodeDecodeError):
            return False
        return (
            isinstance(document, dict)
            and document.get("method") == "initialize"
        )

    @staticmethod
    def _is_framing_error(*, reply: JsonObject) -> bool:
        """Tell whether a reply reports an unparsable or invalid request.

        Args:
            reply: JSON-RPC reply that carries an error.

        Returns:
            ``True`` for ``-32700`` and ``-32600``.

        """
        error: JsonValue = reply.get("error")
        return isinstance(error, dict) and error.get("code") in {
            -32700,
            -32600,
        }

    @staticmethod
    def _trace(*, request: Request) -> str:
        """Extract the trace id of a W3C ``traceparent`` header.

        Args:
            request: Incoming request.

        Returns:
            The 32-character trace id, or an empty string.

        """
        fields: list[str] = request.headers.get(
            Constants.trace_header,
            "",
        ).split(sep="-")
        return (
            fields[1]
            if len(fields) == Constants.trace_fields
            and len(fields[1]) == Constants.trace_id_length
            else ""
        )

    def _origin(self, *, request: Request, session: str) -> Origin:
        """Describe where a request came from.

        The peer is the socket address the server saw, classified against
        the host's own networks. ``X-Forwarded-For`` is recorded as
        received for the operator's information only; nothing trusts it.

        Args:
            request: Incoming request.
            session: MCP session identifier, if any.

        Returns:
            The request's origin.

        """
        peer: str = request.client.host if request.client else ""
        limit: int = TelemetryConstants.field_limit
        return Origin(
            transport=Constants.transport,
            session=session,
            trace_id=self._trace(request=request),
            peer=peer,
            kind=self._classify_peer(peer=peer),
            user_agent=request.headers.get("user-agent", "")[:limit],
            forwarded_for=request.headers.get("x-forwarded-for", "")[:limit],
        )

    def _preflight(self, *, request: Request) -> Response | None:
        """Check request headers the protocol core cannot describe.

        Args:
            request: Incoming request.

        Returns:
            A rejection response, or ``None`` when the media type,
            protocol version and declared size are all acceptable.

        """
        if (
            request.headers.get("content-type", "")
            .split(sep=";")[0]
            .strip()
            .lower()
            != Constants.content_type
        ):
            return self._reject(
                request=request,
                reason="media_type",
                status=Constants.unsupported_media,
            )
        version: str = request.headers.get(Constants.version_header, "")
        if version and version not in self._server.protocol_versions():
            return self._reject(
                request=request,
                reason="protocol_version",
                status=Constants.bad_request,
            )
        declared: str = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > self._server.request_limit():
            return self._reject(
                request=request,
                reason="too_large",
                status=Constants.too_large,
            )
        return None

    def _refuse(self, *, request: Request) -> Response | None:
        """Turn an access refusal into a response.

        Args:
            request: Incoming request.

        Returns:
            A refusal response, or ``None`` when the request is allowed.

        """
        reason: str = self._access(
            headers=request.headers,
            cookies=request.cookies,
        )
        if not reason:
            return None
        status: int = dict(Constants.reasons).get(
            reason,
            Constants.forbidden,
        )
        response: Response = self._reject(
            request=request,
            reason=reason,
            status=status,
        )
        if status == Constants.unauthorized:
            response.headers["www-authenticate"] = (
                f'Bearer realm="{self._realm}"'
            )
        return response

    def _reject(
        self,
        *,
        request: Request,
        reason: str,
        status: int,
    ) -> Response:
        """Count and describe a request refused before the protocol core.

        Args:
            request: Incoming request.
            reason: Short machine-readable refusal reason.
            status: HTTP status to answer with.

        Returns:
            The JSON refusal response.

        """
        telemetry: McpTelemetry = self._server.telemetry
        telemetry.record(
            record=CallRecord(
                timestamp=telemetry.stamp(),
                transport=Constants.transport,
                method=f"http/{reason}",
                tool="",
                outcome=TelemetryConstants.outcome_rpc_error,
                code=status,
                seconds=0.0,
                request_bytes=0,
                response_bytes=0,
                trace_id=self._trace(request=request),
                client="",
                session=request.headers.get(Constants.session_header, ""),
                peer=request.client.host if request.client else "",
                origin_kind=self._classify_peer(
                    peer=request.client.host if request.client else "",
                ),
                user_agent=request.headers.get("user-agent", "")[
                    : TelemetryConstants.field_limit
                ],
            ),
        )
        return JSONResponse(
            content={"error": reason},
            status_code=status,
            headers={"cache-control": "no-store"},
        )
