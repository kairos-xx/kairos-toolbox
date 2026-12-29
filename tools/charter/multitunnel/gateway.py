# Copyright (c) 2026 MultiTunnel contributors.
"""Fail-closed ASGI HTTP streaming/WebSocket reverse proxy + OAuth gateway."""

from __future__ import annotations

from asyncio import FIRST_COMPLETED as ASYNCIO_FIRST_COMPLETED
from asyncio import Event as asyncio_Event
from asyncio import Task as asyncio_Task
from asyncio import create_task as asyncio_create_task
from asyncio import gather as asyncio_gather
from asyncio import sleep as asyncio_sleep
from asyncio import wait as asyncio_wait
from contextlib import suppress
from dataclasses import dataclass
from ipaddress import ip_address
from typing import TYPE_CHECKING, Final, cast, final

from httpx import AsyncClient as httpx_AsyncClient
from httpx import HTTPError as httpx_HTTPError
from httpx import Request as httpx_Request
from httpx import Response as httpx_Response
from httpx import Timeout as httpx_Timeout
from starlette.applications import Starlette
from starlette.background import BackgroundTask
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed
from websockets.typing import Subprotocol

from tools.charter.multitunnel.auth import (
    OAuthHandler,
    Principal,
    SessionStore,
    authorized,
)
from tools.charter.multitunnel.operations import OperationsStore
from tools.charter.multitunnel.policy import PolicyStore
from tools.charter.multitunnel.telemetry import trace_from_header

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Mapping

    from starlette.requests import Request
    from websockets.asyncio.client import ClientConnection

    from tools.charter.multitunnel.config import Config, Service


def has_body(*, request: Request) -> bool:
    """Tell whether a request carries a message body (RFC 9110 section 6.4.1).

    Args:
        request: Inbound HTTP request.

    Returns:
        ``True`` for a non-zero ``Content-Length`` or any
        ``Transfer-Encoding``; bodyless requests must not be forwarded as
        chunked uploads.

    """
    length: str = request.headers.get("content-length", "")
    return "transfer-encoding" in request.headers or (
        length.isdigit() and int(length) > 0
    )


class Constants:
    """Group module-level constants.

    Attributes:
        hop_headers: Grouped module constant.
        spoof_headers: Grouped module constant.

    """

    hop_headers: Final[frozenset[str]] = frozenset(
        {
            "connection",
            "keep-alive",
            "proxy-authenticate",
            "proxy-authorization",
            "te",
            "trailer",
            "transfer-encoding",
            "upgrade",
            "host",
        },
    )
    spoof_headers: Final[frozenset[str]] = frozenset(
        {
            "forwarded",
            "x-forwarded-for",
            "x-forwarded-host",
            "x-forwarded-proto",
            "x-real-ip",
            "x-authenticated-email",
            "x-authenticated-subject",
            "x-authenticated-user",
        },
    )


def trusted_client_address(
    *,
    headers: list[tuple[bytes, bytes]],
    provider: str,
) -> str | None:
    """Return the client address the tunnel provider itself observed.

    The gateway listens only on loopback, so every request comes from the
    provider's tunnel client. Cloudflare states the client in
    ``CF-Connecting-IP``; the other providers append it as the last
    ``X-Forwarded-For`` hop. Entries a caller put earlier in that header are
    never read.

    Args:
        headers: Incoming ASGI raw headers.
        provider: Tunnel provider fronting the service.

    Returns:
        Canonical client address, or ``None`` when none is trustworthy.

    """
    hops: list[str] = []
    authoritative: str = ""
    for key, value in headers:
        name: str = key.decode(encoding="latin1").lower()
        text: str = value.decode(encoding="latin1")
        if name == "x-forwarded-for":
            hops.extend(part.strip() for part in text.split(sep=","))
        elif name == "cf-connecting-ip" and provider == "cloudflare":
            authoritative = text.strip()
    try:
        return str(
            object=ip_address(
                address=authoritative or (hops[-1] if hops else ""),
            ),
        )
    except ValueError:
        return None


def upstream_headers(
    *,
    headers: list[tuple[bytes, bytes]],
    principal: Principal | None,
    provider: str,
    websocket: bool = False,
) -> list[tuple[bytes, bytes]]:
    """Drop hop-by-hop metadata, caller-supplied identity and gateway cookies.

    Args:
        headers: Incoming ASGI raw headers.
        principal: Verified gateway session identity.
        provider: Tunnel provider, which decides where the real client
            address is read from.
        websocket: Whether the request uses the WebSocket protocol.

    Returns:
        Filtered raw headers with trustworthy identity metadata, the real
        client address and the public scheme.

    """
    forbidden: frozenset[str] = (
        Constants.hop_headers
        | Constants.spoof_headers
        | (
            {
                "sec-websocket-key",
                "sec-websocket-version",
                "sec-websocket-extensions",
                "sec-websocket-protocol",
            }
            if websocket
            else {"content-length"}
        )
    )
    filtered: list[tuple[bytes, bytes]] = []
    for key, value in headers:
        name: str = key.decode(encoding="latin1").lower()
        if name in forbidden or name.startswith(
            ("x-authenticated-", "x-forwarded-"),
        ):
            continue
        if name == "cookie":
            cookies: list[bytes] = [
                part.strip()
                for part in value.split(sep=b";")
                if not part.strip().startswith((b"mt_session=", b"mt_oauth="))
            ]
            if cookies:
                filtered.append((key, b"; ".join(cookies)))
        elif name != "authorization":
            filtered.append((key, value))
    filtered.append((b"x-forwarded-proto", b"https"))
    if (
        client := trusted_client_address(headers=headers, provider=provider)
    ) is not None:
        filtered.append((b"x-forwarded-for", client.encode(encoding="ascii")))
    if principal is not None:
        filtered.append(
            (
                b"x-authenticated-subject",
                principal.subject.encode(encoding="utf-8"),
            ),
        )
        if principal.email:
            filtered.append(
                (
                    b"x-authenticated-email",
                    principal.email.encode(encoding="utf-8"),
                ),
            )
    return filtered


def response_headers(
    *,
    headers: list[tuple[bytes, bytes]],
    service: Service,
) -> list[tuple[bytes, bytes]]:
    """Filter unsafe headers and rewrite upstream-local redirects.

    Args:
        headers: Upstream raw response headers.
        service: Service origin used for redirect rewriting.

    Returns:
        Response headers preserved in raw form, including repeated cookies.

    """
    result: list[tuple[bytes, bytes]] = []
    for key, value in headers:
        name: str = key.decode(encoding="latin1").lower()
        if name == "set-cookie" and value.lower().lstrip().startswith(
            (b"mt_session=", b"mt_oauth="),
        ):
            continue
        if name in Constants.hop_headers or name in {
            "content-length",
            "content-encoding",
        }:
            if name == "content-encoding":
                result.append((key, value))
            continue
        if name == "location":
            location: str = value.decode(encoding="latin1")
            prefix: str = f"http://127.0.0.1:{service.upstream_port}"
            if location.startswith(prefix + "/"):
                result.append(
                    (
                        key,
                        (service.public_url + location[len(prefix) :]).encode(
                            encoding="latin1",
                        ),
                    ),
                )
                continue
        result.append((key, value))
    return result


async def _forward_downstream(
    *,
    websocket: WebSocket,
    upstream: ClientConnection,
) -> None:
    """Pass browser frames to the upstream WebSocket.

    Args:
        websocket: Client connection.
        upstream: Connected upstream socket.

    """
    message: Mapping[str, str | bytes | None]
    payload: str | bytes | None
    while True:
        message = await websocket.receive()
        payload = message.get("bytes")
        binary: bytes | None = payload if isinstance(payload, bytes) else None
        payload = message.get("text")
        text: str | None = payload if isinstance(payload, str) else None
        if message["type"] == "websocket.disconnect":
            return
        if message["type"] == "websocket.receive":
            if isinstance(binary, bytes):
                await upstream.send(message=binary)
            elif isinstance(text, str):
                await upstream.send(message=text)


async def _forward_upstream(
    *,
    websocket: WebSocket,
    upstream: ClientConnection,
) -> None:
    """Pass upstream text/binary frames to the browser.

    Args:
        websocket: Browser connection.
        upstream: Connected upstream socket.

    """
    async for message in upstream:
        if isinstance(message, bytes):
            await websocket.send_bytes(data=message)
        else:
            await websocket.send_text(data=message)


async def _watch_session(
    *,
    websocket: WebSocket,
    store: SessionStore,
    revoked: asyncio_Event,
) -> None:
    """Signal revocation so the proxy can cleanly shut down both connections.

    Args:
        websocket: Authenticated browser connection.
        store: Durable service session database.
        revoked: Per-WebSocket revocation signal.

    """
    while True:
        await asyncio_sleep(delay=1.0)
        token: str = websocket.cookies.get("mt_session", "")
        if store.get(secret=token) is None:
            revoked.set()
            return


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Gateway:
    """Runtime bindings for one independently published service.

    Attributes:
        service: Public hostname and upstream.
        auth: Browser OAuth handler.
        store: Durable sessions.
        operations: Durable audit events and rate-limit buckets.
        policies: Optional route authorization policies.

    """

    service: Service
    auth: OAuthHandler
    store: SessionStore
    operations: OperationsStore
    policies: PolicyStore | None = None

    def principal_from_cookie(
        self,
        *,
        cookies: dict[str, str],
    ) -> Principal | None:
        """Look up an unexpired revocable user session.

        Args:
            cookies: Browser-provided request cookies.

        Returns:
            The resulting validated value.

        """
        return self.store.get(secret=cookies.get("mt_session", ""))

    async def login(self, request: Request) -> Response:
        """Redirect a browser to the selected OAuth provider.

        Args:
            request: Inbound HTTP request.

        Returns:
            The generated HTTP response.

        """
        if not self.operations.allow(
            category="oauth_login",
            identity=request.client.host if request.client else "unknown",
            limit=30,
        ):
            return JSONResponse(
                content={"error": "Too many login attempts"},
                status_code=429,
                headers={"Retry-After": "60"},
            )
        self.operations.audit(
            action="oauth_login",
            service=self.service.name,
            actor=request.client.host if request.client else "unknown",
            outcome="started",
        )
        try:
            return await self.auth.login(
                request=request,
                provider=cast(typ="str", val=request.path_params["provider"]),
            )
        except (ValueError, httpx_HTTPError):
            return JSONResponse(
                content={
                    "error": (
                        "OAuth provider unavailable or incorrectly configured"
                    ),
                },
                status_code=503,
            )

    async def callback(self, request: Request) -> Response:
        """Handle one OAuth callback, including Apple's form_post mode.

        Args:
            request: Inbound HTTP request.

        Returns:
            The generated HTTP response.

        """
        if not self.operations.allow(
            category="oauth_callback",
            identity=request.client.host if request.client else "unknown",
            limit=60,
        ):
            return JSONResponse(
                content={"error": "Too many callbacks"},
                status_code=429,
            )
        self.operations.audit(
            action="oauth_callback",
            service=self.service.name,
            actor=request.client.host if request.client else "unknown",
            outcome="attempt",
        )
        return await self.auth.callback(
            request=request,
            provider=cast(typ="str", val=request.path_params["provider"]),
        )

    async def logout(self, request: Request) -> Response:
        """Revoke the current session with a same-origin POST only.

        Args:
            request: Inbound HTTP request.

        Returns:
            The generated HTTP response.

        """
        if request.headers.get("origin", "") != self.service.public_url:
            return JSONResponse(
                content={"error": "Cross-origin logout rejected"},
                status_code=403,
            )
        self.operations.audit(
            action="logout",
            service=self.service.name,
            actor=request.client.host if request.client else "unknown",
            outcome="revoked",
        )
        return await self.auth.logout(request=request)

    async def status(self, request: Request) -> Response:
        """Return identity state and supported login endpoints.

        Args:
            request: Inbound HTTP request.

        Returns:
            The generated HTTP response.

        """
        principal: Principal | None = self.principal_from_cookie(
            cookies=request.cookies,
        )
        return JSONResponse(
            content={
                "authenticated": principal is not None,
                "subject": principal.subject if principal else None,
                "email": principal.email if principal else None,
                "policy": self.service.policy,
                "login_providers": list(self.service.identities),
            },
        )

    def http_rejection(
        self,
        *,
        request: Request,
        principal: Principal | None,
    ) -> Response | None:
        """Return an explicit HTTP denial before connecting to an upstream.

        Args:
            request: Browser HTTP request.
            principal: Verified session identity, when present.

        Returns:
            HTTP error or None when forwarding is permitted.

        """
        if not self.operations.allow(
            category=f"http:{self.service.name}",
            identity=request.client.host if request.client else "unknown",
            limit=600,
        ):
            return JSONResponse(
                content={"error": "Rate limit exceeded"},
                status_code=429,
                headers={"Retry-After": "60"},
            )
        base_allowed: bool = authorized(
            service=self.service,
            principal=principal,
        )
        route_allowed: bool = self.policies is None or self.policies.permits(
            service=self.service.name,
            method=request.method,
            path=request.url.path,
            principal=principal,
        )
        if not base_allowed or not route_allowed:
            self.operations.increment(name=f"denied:{self.service.name}")
            self.operations.audit(
                action="http_access",
                service=self.service.name,
                actor=principal.subject if principal else "anonymous",
                outcome="denied",
            )
            return JSONResponse(
                content={
                    "error": "Authentication required"
                    if principal is None
                    else "Access denied",
                    "login_providers": list(self.service.identities),
                },
                status_code=401 if principal is None else 403,
            )
        if request.url.path.startswith("/_auth/"):
            return JSONResponse(
                content={"error": "Unknown authentication route"},
                status_code=404,
            )
        if principal is not None and request.method not in {
            "GET",
            "HEAD",
            "OPTIONS",
        }:
            origin: str = request.headers.get("origin", "")
            if (origin and origin != self.service.public_url) or (
                not origin
                and request.headers.get("sec-fetch-site", "") == "cross-site"
            ):
                return JSONResponse(
                    content={"error": "Cross-origin request blocked"},
                    status_code=403,
                )
        try:
            content_length: int = int(
                request.headers.get("content-length", "0"),
            )
        except ValueError:
            return JSONResponse(
                content={"error": "Malformed content length"},
                status_code=400,
            )
        return (
            JSONResponse(
                content={"error": "Request too large"},
                status_code=413,
            )
            if content_length > self.service.max_body_bytes
            else None
        )

    async def proxy(self, request: Request) -> Response:
        """Stream a request and upstream response, enforcing service policy.

        Args:
            request: Inbound HTTP request.

        Returns:
            The generated HTTP response.

        Raises:
            ValueError: Invalid request metadata.

        """
        principal: Principal | None = self.principal_from_cookie(
            cookies=request.cookies,
        )
        self.operations.increment(name=f"requests:{self.service.name}")
        if rejection := self.http_rejection(
            request=request,
            principal=principal,
        ):
            return rejection
        client: httpx_AsyncClient = httpx_AsyncClient(
            timeout=httpx_Timeout(timeout=45.0, connect=10.0),
            follow_redirects=False,
            trust_env=False,
        )
        target: str = (
            f"http://127.0.0.1:{self.service.upstream_port}{request.url.path}"
        )
        if request.url.query:
            target = f"{target}?{request.url.query}"

        async def request_body() -> AsyncIterator[bytes]:
            """Forward request bytes without buffering large uploads.

            Yields:
                The next generated item or streamed content chunk.

            Raises:
                ValueError: The supplied value violates validation
                    requirements.

            """
            msg: str
            total: int = 0
            async for chunk in request.stream():
                total += len(chunk)
                if total > self.service.max_body_bytes:
                    msg = "Request exceeds body limit"
                    raise ValueError(msg)
                yield chunk

        try:
            upstream_request: httpx_Request = client.build_request(
                method=request.method,
                url=target,
                headers=[
                    *upstream_headers(
                        headers=[
                            item
                            for item in request.headers.raw
                            if item[0].lower() != b"traceparent"
                        ],
                        principal=principal,
                        provider=self.service.provider,
                    ),
                    (
                        b"traceparent",
                        trace_from_header(
                            incoming=request.headers.get("traceparent", ""),
                        ).header.encode(encoding="ascii"),
                    ),
                ],
                content=request_body() if has_body(request=request) else None,
            )
            upstream_response: httpx_Response = await client.send(
                request=upstream_request,
                stream=True,
            )
        except (httpx_HTTPError, ValueError):
            await client.aclose()
            return JSONResponse(
                content={"error": "Upstream request failed"},
                status_code=502,
            )
        self.operations.increment(
            name=(
                f"response:{self.service.name}:{upstream_response.status_code}"
            ),
        )
        response: StreamingResponse = StreamingResponse(
            content=upstream_response.aiter_raw(),
            status_code=upstream_response.status_code,
            background=BackgroundTask(_close_http, upstream_response, client),
        )
        response.raw_headers = response_headers(
            headers=list(upstream_response.headers.raw),
            service=self.service,
        )
        _ = response.headers.setdefault(
            key="X-Content-Type-Options",
            value="nosniff",
        )
        _ = response.headers.setdefault(
            key="Referrer-Policy",
            value="no-referrer",
        )
        return response

    async def websocket_rejection(
        self,
        *,
        websocket: WebSocket,
        principal: Principal | None,
    ) -> bool:
        """Close rejected WebSocket handshakes without contacting the upstream.

        Args:
            websocket: Browser WebSocket handshake.
            principal: Verified gateway session, when present.

        Returns:
            True when the client was rejected.

        """
        if not self.operations.allow(
            category=f"ws:{self.service.name}",
            identity=websocket.client.host if websocket.client else "unknown",
            limit=120,
        ):
            await websocket.close(code=4429)
            return True
        if not authorized(service=self.service, principal=principal):
            self.operations.increment(name=f"ws_denied:{self.service.name}")
            await websocket.close(code=4401 if principal is None else 4403)
            return True
        if self.policies is not None and not self.policies.permits(
            service=self.service.name,
            method="WEBSOCKET",
            path=websocket.url.path,
            principal=principal,
        ):
            await websocket.close(code=4401 if principal is None else 4403)
            return True
        if websocket.url.path.startswith("/_auth/"):
            await websocket.close(code=4404)
            return True
        origin: str = websocket.headers.get("origin", "")
        if origin and origin != self.service.public_url:
            await websocket.close(code=4403)
            return True
        return False

    async def websocket(self, websocket: WebSocket) -> None:
        """Bidirectionally forward authenticated WebSocket text/binary frames.

        Args:
            websocket: Inbound WebSocket connection.

        """
        principal: Principal | None = self.principal_from_cookie(
            cookies=websocket.cookies,
        )
        if await self.websocket_rejection(
            websocket=websocket,
            principal=principal,
        ):
            return
        self.operations.increment(name=f"ws_accepted:{self.service.name}")
        destination: str = (
            f"ws://127.0.0.1:{self.service.upstream_port}{websocket.url.path}"
        )
        if websocket.url.query:
            destination = f"{destination}?{websocket.url.query}"
        requested_protocols: list[Subprotocol] = [
            Subprotocol(item)
            for item in websocket.headers.get(
                "sec-websocket-protocol",
                "",
            ).split(sep=",")
            if item.strip()
        ]
        headers: list[tuple[str, str]] = [
            (key.decode(encoding="latin1"), value.decode(encoding="latin1"))
            for key, value in upstream_headers(
                headers=list(websocket.headers.raw),
                principal=principal
                if self.service.policy != "public"
                else None,
                provider=self.service.provider,
                websocket=True,
            )
        ]
        try:
            async with connect(
                uri=destination,
                additional_headers=headers,
                subprotocols=requested_protocols or None,
                open_timeout=10,
                close_timeout=5,
                max_size=self.service.max_body_bytes,
                proxy=None,
            ) as upstream:
                await websocket.accept(subprotocol=upstream.subprotocol)
                revoked: asyncio_Event = asyncio_Event()
                tasks: set[asyncio_Task[None]] = {
                    asyncio_create_task(
                        coro=_forward_downstream(
                            websocket=websocket,
                            upstream=upstream,
                        ),
                    ),
                    asyncio_create_task(
                        coro=_forward_upstream(
                            websocket=websocket,
                            upstream=upstream,
                        ),
                    ),
                }
                if self.service.policy != "public":
                    tasks.add(
                        asyncio_create_task(
                            coro=_watch_session(
                                websocket=websocket,
                                store=self.store,
                                revoked=revoked,
                            ),
                        ),
                    )
                done, pending = await asyncio_wait(
                    fs=tasks,
                    return_when=ASYNCIO_FIRST_COMPLETED,
                )
                for task in pending:
                    _ = task.cancel()
                _ = await asyncio_gather(*tasks, return_exceptions=True)
                if revoked.is_set():
                    await upstream.close(code=1000)
                    await websocket.close(code=4403)
                for task in done:
                    if task.cancelled():
                        continue
                    exception: BaseException | None = task.exception()
                    if exception is not None and not isinstance(
                        exception,
                        (ConnectionClosed, WebSocketDisconnect),
                    ):
                        raise exception
        except (
            OSError,
            ConnectionClosed,
            TimeoutError,
            WebSocketDisconnect,
            ValueError,
        ):
            with suppress(RuntimeError):
                await websocket.close(code=1011)


def create_gateway(*, config: Config, service: Service) -> Starlette:
    """Create a secure loopback-only authentication-aware ASGI proxy.

    Args:
        config: All provider settings and persistent state path.
        service: One validated service.

    Returns:
        ASGI application with HTTP and WebSocket handlers.

    """
    store: SessionStore = SessionStore(
        path=config.state_dir / f"{service.name}.sessions.sqlite",
    )
    gateway: Gateway = Gateway(
        service=service,
        auth=OAuthHandler(
            service=service,
            identities=config.identities,
            store=store,
        ),
        store=store,
        operations=OperationsStore(
            path=config.state_dir / "operations.sqlite",
        ),
        policies=PolicyStore(path=config.state_dir / "policies.sqlite"),
    )
    routes: list[Route | WebSocketRoute] = [
        Route(
            path="/_auth/login/{provider}",
            endpoint=gateway.login,
            methods=["GET"],
        ),
        Route(
            path="/_auth/callback/{provider}",
            endpoint=gateway.callback,
            methods=["GET", "POST"],
        ),
        Route(path="/_auth/logout", endpoint=gateway.logout, methods=["POST"]),
        Route(path="/_auth/status", endpoint=gateway.status, methods=["GET"]),
        WebSocketRoute(path="/{path:path}", endpoint=gateway.websocket),
        Route(
            path="/{path:path}",
            endpoint=gateway.proxy,
            methods=[
                "GET",
                "POST",
                "PUT",
                "PATCH",
                "DELETE",
                "HEAD",
                "OPTIONS",
            ],
        ),
    ]
    return Starlette(routes=routes)


async def _close_http(
    response: httpx_Response,
    client: httpx_AsyncClient,
) -> None:
    """Release the upstream response stream and its private connection pool.

    Args:
        client: Connected HTTP client.
        response: Upstream HTTP response.

    """
    await response.aclose()
    await client.aclose()
