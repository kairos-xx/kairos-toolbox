# Copyright (c) 2026 MultiTunnel contributors.
"""ASGI gateway integration tests against local HTTP.

ASGI gateway integration tests against local HTTP and WebSocket
upstreams.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from json import dumps as json_dumps
from textwrap import dedent
from threading import Thread
from typing import TYPE_CHECKING, Protocol, cast, override
from urllib.parse import parse_qs, urlsplit

import pytest
from starlette.requests import Request
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from websockets.sync.server import Server, ServerConnection, serve

from tools.charter.multitunnel import auth as module
from tools.charter.multitunnel.auth import (
    Login,
    OAuthHandler,
    Principal,
    SessionStore,
)
from tools.charter.multitunnel.gateway import (
    create_gateway,
    has_body,
    response_headers,
    trusted_client_address,
    upstream_headers,
)

from .support import Constants, config, expect, service

if TYPE_CHECKING:
    from collections.abc import Callable, Generator
    from io import BufferedIOBase
    from pathlib import Path

    from tools.charter.multitunnel.config import Config, Service


class ResponseHeaders(Protocol):
    """Represent response-header operations shared by HTTP client versions."""

    def get_list(self, key: str, *, split_commas: bool = False) -> list[str]:
        """Return all response-header values with the specified name.

        Args:
            key: Header name.
            split_commas: Whether to split comma-separated values.

        Returns:
            All matching header values.

        """
        ...

    def __getitem__(self, key: str) -> str:
        """Look up a response header by name.

        Args:
            key: Case-insensitive header name.

        Returns:
            Header value.

        """
        ...


class ResponseLike(Protocol):
    """Represent the response interface supported by httpx and httpx2."""

    @property
    def status_code(self) -> int:
        """Return the HTTP response status.

        Returns:
            Status code.

        """
        ...

    @property
    def headers(self) -> ResponseHeaders:
        """Return typed response headers.

        Returns:
            Response header mapping.

        """
        ...

    def json(self) -> dict[str, str | bool]:
        """Decode the JSON object returned by the local test upstream.

        Returns:
            Test upstream response body.

        """
        ...


class EchoHandler(BaseHTTPRequestHandler):
    """Local HTTP service exercising proxy header and redirect behavior."""

    def do_get(self) -> None:
        """Respond with request metadata, redirects, or repeated cookies."""
        if self.path.startswith("/redirect"):
            self.send_response(code=302)
            port: int = cast(
                typ="ThreadingHTTPServer",
                val=self.server,
            ).server_port
            self.send_header(
                keyword="Location",
                value=f"http://127.0.0.1:{port}/resource",
            )
            self.end_headers()
            return
        if self.path.startswith("/cookie"):
            self.send_response(code=200)
            self.send_header(
                keyword="Set-Cookie",
                value="mt_session=forged; Path=/",
            )
            self.send_header(
                keyword="Set-Cookie",
                value="upstream=valid; Path=/",
            )
            self.end_headers()
            _ = self.wfile.write(b"cookies")
            return
        self._reply()

    def do_post(self) -> None:
        """Respond with body bytes and selected headers."""
        self._reply()

    @override
    def log_message(self, format: str, *args: str | int) -> None:
        """Silence ephemeral test server logs.

        Args:
            args: Positional arguments supplied by the caller.
            format: Logging format string.

        """

    def __getattr__(self, name: str) -> Callable[[], None]:
        """Delegate the handler's uppercase dispatch name to do_get or do_post.

        Args:
            name: Attribute being resolved.

        Returns:
            The ``do_get`` or ``do_post`` handlers for ``do_GET``
            and ``do_POST`` respectively.

        Raises:
            AttributeError: For every other missing attribute.

        """
        if name == "do_GET":
            return self.do_get
        if name == "do_POST":
            return self.do_post
        raise AttributeError(name)

    def _reply(self) -> None:
        """Return useful metadata about the forwarded request."""
        length: int = int(self.headers.get("Content-Length", "0"))
        reader: BufferedIOBase = self.rfile
        body: bytes = reader.read(length) if length else b""
        if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
            parts: list[bytes] = []
            while True:
                chunk_size: int = int(
                    self.rfile.readline().split(sep=b";", maxsplit=1)[0],
                    base=16,
                )
                if chunk_size == 0:
                    _ = self.rfile.readline()
                    break
                parts.append(reader.read(chunk_size))
                _ = reader.read(2)
            body = b"".join(parts)
        payload: bytes = json_dumps(
            obj={
                "method": self.command,
                "path": self.path,
                "email": self.headers.get("x-authenticated-email", ""),
                "subject": self.headers.get("x-authenticated-subject", ""),
                "forwarded": self.headers.get("x-forwarded-for", ""),
                "cookie": self.headers.get("cookie", ""),
                "body": body.decode(encoding="utf-8"),
            },
        ).encode(encoding="utf-8")
        self.send_response(code=200)
        self.send_header(keyword="Content-Type", value="application/json")
        self.send_header(
            keyword="Content-Length",
            value=str(object=len(payload)),
        )
        self.end_headers()
        _ = self.wfile.write(payload)


@contextmanager
def local_http() -> Generator[int]:
    """Serve a real loopback upstream without accessing the internet.

    Yields:
        The next generated item or streamed content chunk.

    """
    server: ThreadingHTTPServer = ThreadingHTTPServer(
        server_address=("127.0.0.1", 0),
        RequestHandlerClass=EchoHandler,
    )
    worker: Thread = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


@contextmanager
def local_websocket() -> Generator[int]:
    """Serve a real loopback WebSocket upstream.

    Serve a real loopback WebSocket upstream and echo text and binary
    frames.

    Yields:
        The next generated item or streamed content chunk.

    """

    def echo(connection: ServerConnection) -> None:
        """Echo frames to the authenticated gateway client.

        Args:
            connection: Incoming WebSocket connection.

        """
        for message in connection:
            connection.send(message=message)

    server: Server = serve(handler=echo, host="127.0.0.1", port=0)
    worker: Thread = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield server.socket.getsockname()[1]
    finally:
        server.shutdown()
        worker.join(timeout=5)


def test_proxy_policy_and_headers(*, tmp_path: Path) -> None:
    """Block anonymous clients; forward verified identities.

    Block anonymous clients; forward verified identities with no spoofed
    headers.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    cookies: ResponseLike
    posted: ResponseLike
    redirect: ResponseLike
    response: ResponseLike
    with local_http() as port:
        s: Service = service(upstream_port=port)
        c: Config = config(tmp_path=tmp_path, services=(s,))
        with TestClient(
            app=create_gateway(config=c, service=s),
            base_url=s.public_url,
        ) as client:
            expect(
                condition=(
                    client.get(url="/resource").status_code
                    == HTTPStatus.UNAUTHORIZED
                ),
                expression='client.get(url="/resource").status_code == 401',
            )
            expect(
                condition=(
                    cast(
                        typ="dict[str, str | bool]",
                        val=client.get(url="/_auth/status").json(),
                    )["authenticated"]
                    is False
                ),
                expression=(
                    'cast("dict[str, str | bool]", client.get(url="'
                    "/_auth/stat..."
                ),
            )
            token: str = SessionStore(
                path=c.state_dir / "dashboard.sessions.sqlite",
            ).create(
                principal=Principal(
                    subject="github:123",
                    email="me@example.com",
                ),
            )
            client.cookies.set(
                name="mt_session",
                value=token,
                domain=s.hostname,
            )
            response = client.get(
                url="/resource?x=1",
                headers={
                    "x-authenticated-email": "evil@example.com",
                    "x-forwarded-for": "fake",
                    "cookie": f"mt_session={token}; app=1",
                },
            )
            expect(
                condition=(response.status_code == HTTPStatus.OK),
                expression="response.status_code == 200",
            )
            data: dict[str, str] = cast(
                typ="dict[str, str]",
                val=cast(typ="dict[str, str | bool]", val=response.json()),
            )
            expect(
                condition=(
                    data["email"] == "me@example.com"
                    and data["subject"] == "github:123"
                ),
                expression=(
                    'data["email"] == "me@example.com" and '
                    'data["subject"] == ...'
                ),
            )
            expect(
                condition=(
                    data["forwarded"] == "" and data["cookie"] == "app=1"
                ),
                expression=(
                    'data["forwarded"] == "" and data["cookie"] == "app=1"'
                ),
            )
            expect(
                condition=(data["path"] == "/resource?x=1"),
                expression='data["path"] == "/resource?x=1"',
            )
            expect(
                condition=(
                    response.headers["x-content-type-options"] == "nosniff"
                ),
                expression=(
                    'response.headers["x-content-type-options"] == "nosniff"'
                ),
            )
            expect(
                condition=(
                    cast(
                        typ="dict[str, str | bool]",
                        val=client.get(url="/_auth/status").json(),
                    )["authenticated"]
                    is True
                ),
                expression=(
                    'cast("dict[str, str | bool]", client.get(url="'
                    "/_auth/stat..."
                ),
            )
            expect(
                condition=(
                    client.get(url="/_auth/undefined").status_code
                    == HTTPStatus.NOT_FOUND
                ),
                expression=(
                    'client.get(url="/_auth/undefined").status_code == 404'
                ),
            )
            expect(
                condition=(
                    client.post(
                        url="/resource",
                        headers={"Origin": "https://evil.example.com"},
                        content=b"body",
                    ).status_code
                    == HTTPStatus.FORBIDDEN
                ),
                expression=(
                    dedent(
                        text="""\
    client.post(
                        url="/resource", headers...""",
                    )
                ),
            )
            expect(
                condition=(
                    client.post(
                        url="/resource",
                        headers={"Sec-Fetch-Site": "cross-site"},
                        content=b"body",
                    ).status_code
                    == HTTPStatus.FORBIDDEN
                ),
                expression=(
                    dedent(
                        text="""\
    client.post(
                        url="/resource", headers...""",
                    )
                ),
            )
            posted = client.post(
                url="/resource",
                headers={"Origin": s.public_url},
                content=b"payload",
            )
            expect(
                condition=(
                    posted.status_code == HTTPStatus.OK
                    and cast(typ="dict[str, str | bool]", val=posted.json())[
                        "body"
                    ]
                    == "payload"
                ),
                expression=(
                    'posted.status_code == 200 and cast("dict[str, '
                    "str | bool]..."
                ),
            )
            redirect = client.get(url="/redirect", follow_redirects=False)
            expect(
                condition=(
                    redirect.headers["location"] == f"{s.public_url}/resource"
                ),
                expression=(
                    'redirect.headers["location"] == f"{s.public'
                    '_url}/resource"'
                ),
            )
            cookies = client.get(url="/cookie")
            expect(
                condition=(
                    any(
                        "upstream=valid" in value
                        for value in cookies.headers.get_list(key="set-cookie")
                    )
                ),
                expression=(
                    dedent(
                        text="""\
    any(
                    "upstream=valid" in value for value ...""",
                    )
                ),
            )
            expect(
                condition=(
                    not any(
                        "mt_session=forged" in value
                        for value in cookies.headers.get_list(key="set-cookie")
                    )
                ),
                expression=(
                    dedent(
                        text="""\
    not any(
                    "mt_session=forged" in value for...""",
                    )
                ),
            )
            expect(
                condition=(
                    client.post(
                        url="/_auth/logout",
                        headers={"Origin": "https://evil.example.com"},
                    ).status_code
                    == HTTPStatus.FORBIDDEN
                ),
                expression=(
                    dedent(
                        text="""\
    client.post(
                        url="/_auth/logout", hea...""",
                    )
                ),
            )
            expect(
                condition=(
                    client.post(
                        url="/_auth/logout",
                        headers={"Origin": s.public_url},
                        follow_redirects=False,
                    ).status_code
                    == HTTPStatus.SEE_OTHER
                ),
                expression=(
                    dedent(
                        text="""\
    client.post(
                        url="/_auth/logout", hea...""",
                    )
                ),
            )
            expect(
                condition=(
                    client.get(url="/resource").status_code
                    == HTTPStatus.UNAUTHORIZED
                ),
                expression='client.get(url="/resource").status_code == 401',
            )


def test_public_gateway_and_limits(*, tmp_path: Path) -> None:
    """Public routes work without sessions.

    Public routes work without sessions, block oversized bodies and
    forged identities.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    response: ResponseLike
    with local_http() as port:
        s: Service = service(
            policy="public",
            upstream_port=port,
            max_body_bytes=4,
            identities=(),
        )
        c: Config = config(tmp_path=tmp_path, services=(s,))
        with TestClient(
            app=create_gateway(config=c, service=s),
            base_url=s.public_url,
        ) as client:
            response = client.get(
                url="/resource",
                headers={"X-Authenticated-Subject": "fake"},
            )
            expect(
                condition=(
                    response.status_code == HTTPStatus.OK
                    and cast(typ="dict[str, str | bool]", val=response.json())[
                        "subject"
                    ]
                    == ""
                ),
                expression=(
                    "response.status_code == 200 and "
                    'cast("dict[str, str | boo...'
                ),
            )
            expect(
                condition=(
                    client.post(
                        url="/resource",
                        content=b"0123456789",
                    ).status_code
                    == HTTPStatus.REQUEST_ENTITY_TOO_LARGE
                ),
                expression=(
                    'client.post(url="/resource", '
                    'content=b"0123456789").statu...'
                ),
            )
            expect(
                condition=(
                    cast(
                        typ="dict[str, str | bool]",
                        val=client.post(
                            url="/resource",
                            content=b"abc",
                        ).json(),
                    )["body"]
                    == "abc"
                ),
                expression=(
                    'cast("dict[str, str | bool]", '
                    'client.post(url="/resource"...'
                ),
            )
            expect(
                condition=(
                    client.get(url="/_auth/login/missing").status_code
                    == HTTPStatus.NOT_FOUND
                ),
                expression=(
                    'client.get(url="/_auth/login/missing").status_code == 404'
                ),
            )
            expect(
                condition=(
                    client.get(url="/_auth/callback/missing").status_code
                    == HTTPStatus.NOT_FOUND
                ),
                expression=(
                    'client.get(url="/_auth/callback'
                    '/missing").status_code == 404'
                ),
            )
            expect(
                condition=(
                    cast(
                        typ="dict[str, str | bool]",
                        val=client.get(url="/_auth/status").json(),
                    )["policy"]
                    == "public"
                ),
                expression=(
                    'cast("dict[str, str | bool]", client.get(url="'
                    "/_auth/stat..."
                ),
            )


@pytest.mark.parametrize(
    argnames=("provider", "headers", "expected"),
    argvalues=[
        (
            "cloudflare",
            [
                (b"cf-connecting-ip", b"203.0.113.7"),
                (b"x-forwarded-for", b"198.51.100.1, 192.0.2.9"),
            ],
            "203.0.113.7",
        ),
        (
            "tailscale",
            [(b"x-forwarded-for", b"10.9.9.9, 203.0.113.8")],
            "203.0.113.8",
        ),
        ("zrok", [(b"cf-connecting-ip", b"203.0.113.7")], None),
        ("ngrok", [(b"x-forwarded-for", b"not-an-address")], None),
        ("ngrok", [], None),
        ("ngrok", [(b"x-forwarded-for", b"2001:db8::1")], "2001:db8::1"),
    ],
)
def test_client_address_comes_from_the_provider_not_the_caller(
    provider: str,
    headers: list[tuple[bytes, bytes]],
    expected: str | None,
) -> None:
    """Read only the hop the provider appended, never a caller's claim.

    Args:
        provider: Tunnel provider fronting the service.
        headers: Incoming raw headers.
        expected: Client address the gateway should forward.

    """
    expect(
        condition=(
            trusted_client_address(headers=headers, provider=provider)
            == expected
        ),
        expression="trusted_client_address(...) == expected",
    )
    forwarded: list[bytes] = [
        value
        for key, value in upstream_headers(
            headers=headers,
            principal=None,
            provider=provider,
        )
        if key == b"x-forwarded-for"
    ]
    expect(
        condition=forwarded
        == ([] if expected is None else [expected.encode()]),
        expression="forwarded == expected",
    )


def test_proxy_header_filter() -> None:
    """Remove browser-supplied gateway identity and transport headers."""
    cleaned: list[tuple[bytes, bytes]]
    headers: list[tuple[bytes, bytes]] = [
        (b"host", b"spoof"),
        (b"x-forwarded-for", b"spoof"),
        (b"x-authenticated-subject", b"spoof"),
        (b"authorization", b"Bearer fake"),
        (b"cookie", b"mt_session=fake; mt_oauth=fake; session=real"),
        (b"x-custom", b"okay"),
    ]
    cleaned = upstream_headers(
        headers=headers,
        principal=None,
        provider="zrok",
    )
    expect(
        condition=(
            cleaned
            == [
                (b"cookie", b"session=real"),
                (b"x-custom", b"okay"),
                (b"x-forwarded-proto", b"https"),
            ]
        ),
        expression=(
            'cleaned == [(b"cookie", b"session=real"), (b"x-custom", b...'
        ),
    )
    expect(
        condition=(
            (b"x-authenticated-subject", b"github:123")
            in upstream_headers(
                headers=[],
                principal=Principal(subject="github:123", email=""),
                provider="zrok",
            )
        ),
        expression=(
            '(b"x-authenticated-subject", b"github:123") in upstream_h...'
        ),
    )
    expect(
        condition=(
            (b"sec-websocket-key", b"key")
            not in upstream_headers(
                headers=[(b"sec-websocket-key", b"key")],
                principal=None,
                provider="zrok",
                websocket=True,
            )
        ),
        expression=(
            '(b"sec-websocket-key", b"key") not in upstream_headers(\n ...'
        ),
    )
    expect(
        condition=(
            response_headers(
                headers=[
                    (b"connection", b"close"),
                    (b"content-length", b"123"),
                    (b"set-cookie", b"mt_oauth=bad"),
                    (b"set-cookie", b"session=good"),
                ],
                service=service(),
            )
            == [(b"set-cookie", b"session=good")]
        ),
        expression=(
            'response_headers(\n        headers=[\n            (b"connec...'
        ),
    )


def test_websocket_auth_and_echo(*, tmp_path: Path) -> None:
    """Proxy authorized text and binary frames; reject strangers.

    Proxy authorized text and binary frames; reject strangers and
    hostile origins.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    with local_websocket() as port:
        s: Service = service(upstream_port=port)
        c: Config = config(tmp_path=tmp_path, services=(s,))
        with TestClient(
            app=create_gateway(config=c, service=s),
            base_url=s.public_url,
        ) as client:
            with (
                pytest.raises(
                    expected_exception=WebSocketDisconnect,
                ) as missing,
                client.websocket_connect(
                    url="/socket",
                    headers={"origin": s.public_url},
                ),
            ):
                pass
            expect(
                condition=(
                    missing.value.code == Constants.websocket_unauthenticated
                ),
                expression="missing.value.code == 4401",
            )
            token: str = SessionStore(
                path=c.state_dir / "dashboard.sessions.sqlite",
            ).create(
                principal=Principal(
                    subject="github:123",
                    email="me@example.com",
                ),
            )
            client.cookies.set(
                name="mt_session",
                value=token,
                domain=s.hostname,
            )
            with (
                pytest.raises(
                    expected_exception=WebSocketDisconnect,
                ) as denied,
                client.websocket_connect(
                    url="/socket",
                    headers={
                        "origin": "https://hostile.example.com",
                        "cookie": f"mt_session={token}",
                    },
                ),
            ):
                pass
            expect(
                condition=(denied.value.code == Constants.websocket_forbidden),
                expression="denied.value.code == 4403",
            )
            with client.websocket_connect(
                url="/socket",
                headers={
                    "origin": s.public_url,
                    "cookie": f"mt_session={token}",
                },
            ) as ws:
                ws.send_text(data="hello")
                expect(
                    condition=(ws.receive_text() == "hello"),
                    expression='ws.receive_text() == "hello"',
                )
                ws.send_bytes(data=b"bytes")
                expect(
                    condition=(ws.receive_bytes() == b"bytes"),
                    expression='ws.receive_bytes() == b"bytes"',
                )


def test_oauth_browser_login_callback_and_revoke(
    *,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise browser redirect.

    Exercise browser redirect, PKCE state, callback, revocation and
    replay protection.

    Args:
        monkeypatch: Pytest fixture used to isolate dependency changes.
        tmp_path: Temporary directory supplied by pytest.

    """
    callback: ResponseLike
    done: ResponseLike
    redirect: ResponseLike
    wrong: ResponseLike
    monkeypatch.setenv(name="OAUTH_GITHUB_CLIENT_ID", value="test-client")
    monkeypatch.setenv(name="OAUTH_GITHUB_CLIENT_SECRET", value="test-secret")

    async def verified(
        _self: OAuthHandler,
        *,
        identity: object,
        code: str,
        login: Login,
    ) -> Principal:
        """Return a verified identity without external network traffic.

        Args:
            _self: Mocked instance receiver.
            code: Provider authorization code.
            identity: Configured OAuth provider identity.
            login: Pending browser login transaction.

        Returns:
            The resulting validated value.

        """
        expect(
            condition=(
                identity is not None and bool(code) and bool(login.nonce)
            ),
            expression=(
                "isinstance(self, OAuthHandler) and identity is not None a..."
            ),
        )
        return Principal(subject="github:123", email="me@example.com")

    monkeypatch.setattr(target=OAuthHandler, name="exchange", value=verified)
    s: Service = service()
    c: Config = config(tmp_path=tmp_path, services=(s,))
    with local_http() as port:
        s = replace(s, upstream_port=port)
        with TestClient(
            app=create_gateway(config=c, service=s),
            base_url=s.public_url,
        ) as client:
            redirect = client.get(
                url="/_auth/login/github?next=%2Faccount",
                follow_redirects=False,
            )
            expect(
                condition=(redirect.status_code == HTTPStatus.SEE_OTHER),
                expression="redirect.status_code == 303",
            )
            expect(
                condition=(
                    redirect.headers["location"].startswith(
                        "https://github.com/login/oauth/authorize?",
                    )
                ),
                expression=(
                    dedent(
                        text="""\
    redirect.headers["location"].startswith(
                    ...""",
                    )
                ),
            )
            expect(
                condition=(
                    "HttpOnly" in redirect.headers["set-cookie"]
                    and "SameSite=none" in redirect.headers["set-cookie"]
                ),
                expression="HTTP cookie security flags",
            )
            query: dict[str, list[str]] = parse_qs(
                qs=urlsplit(url=redirect.headers["location"]).query,
            )
            expect(
                condition=(query["code_challenge_method"] == ["S256"]),
                expression='query["code_challenge_method"] == ["S256"]',
            )
            callback = client.get(
                url=(
                    f"/_auth/callback/github?state={query['state'][0]}"
                    "&code=testing"
                ),
                follow_redirects=False,
            )
            expect(
                condition=(
                    callback.status_code == HTTPStatus.SEE_OTHER
                    and callback.headers["location"] == "/account"
                ),
                expression="OAuth callback redirect",
            )
            expect(
                condition=(
                    client.get(url="/resource").status_code == HTTPStatus.OK
                ),
                expression='client.get(url="/resource").status_code == 200',
            )
            expect(
                condition=(
                    client.get(
                        url=(
                            f"/_auth/callback/github?state={query['state'][0]}"
                            "&code=testing"
                        ),
                    ).status_code
                    == HTTPStatus.BAD_REQUEST
                ),
                expression="OAuth state replay rejected",
            )
            expect(
                condition=(
                    client.post(
                        url="/_auth/logout",
                        headers={"origin": s.public_url},
                        follow_redirects=False,
                    ).status_code
                    == HTTPStatus.SEE_OTHER
                ),
                expression="OAuth logout redirect",
            )
            expect(
                condition=(
                    client.get(url="/resource").status_code
                    == HTTPStatus.UNAUTHORIZED
                ),
                expression='client.get(url="/resource").status_code == 401',
            )
            wrong = client.get(
                url="/_auth/login/github?next=https%3A%2F%2Fevil.example.com",
                follow_redirects=False,
            )
            expect(
                condition=(wrong.status_code == HTTPStatus.SEE_OTHER),
                expression="wrong.status_code == 303",
            )
            wrong_state: str = parse_qs(
                qs=urlsplit(url=wrong.headers["location"]).query,
            )["state"][0]
            done = client.get(
                url=f"/_auth/callback/github?state={wrong_state}&code=o",
                follow_redirects=False,
            )
            expect(
                condition=(done.headers["location"] == "/"),
                expression='done.headers["location"] == "/"',
            )


def test_oauth_callback_authorization_errors(
    *,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject unauthorized identities.

    Reject unauthorized identities, failed token exchanges and missing
    state.

    Args:
        monkeypatch: Pytest fixture used to isolate dependency changes.
        tmp_path: Temporary directory supplied by pytest.

    """
    login: ResponseLike
    monkeypatch.setenv(name="OAUTH_GITHUB_CLIENT_ID", value="test-client")
    monkeypatch.setenv(name="OAUTH_GITHUB_CLIENT_SECRET", value="test-secret")

    async def denied(
        _self: OAuthHandler,
        *,
        identity: object,
        code: str,
        login: Login,
    ) -> Principal:
        """Return a verified but disallowed identity.

        Args:
            _self: Mocked instance receiver.
            code: Provider authorization code.
            identity: Configured OAuth provider identity.
            login: Pending browser login transaction.

        Returns:
            The resulting validated value.

        """
        expect(
            condition=(
                identity is not None and bool(code) and bool(login.nonce)
            ),
            expression="OAuth identity, code and nonce",
        )
        return Principal(subject="github:777", email="other@example.com")

    monkeypatch.setattr(target=OAuthHandler, name="exchange", value=denied)
    s: Service = service()
    with TestClient(
        app=create_gateway(config=config(tmp_path=tmp_path), service=s),
        base_url=s.public_url,
    ) as client:
        expect(
            condition=(
                client.get(
                    url="/_auth/callback/github?state=forged&code=code",
                ).status_code
                == HTTPStatus.BAD_REQUEST
            ),
            expression="Forged OAuth callback rejected",
        )
        login = client.get(url="/_auth/login/github", follow_redirects=False)
        state: str = parse_qs(
            qs=urlsplit(url=login.headers["location"]).query,
        )["state"][0]
        expect(
            condition=(
                client.get(
                    url=f"/_auth/callback/github?state={state}&code=code",
                ).status_code
                == HTTPStatus.FORBIDDEN
            ),
            expression="Invalid OAuth code rejected",
        )
        expect(
            condition=(
                client.post(
                    url="/_auth/callback/github",
                    content=b"state=test",
                ).status_code
                == HTTPStatus.BAD_REQUEST
            ),
            expression="OAuth POST callback rejected",
        )


def test_apple_form_post(
    *,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Handle Apple's cross-site form POST with a browser-bound OAuth cookie.

    Args:
        monkeypatch: Pytest fixture used to isolate dependency changes.
        tmp_path: Temporary directory supplied by pytest.

    """
    callback: ResponseLike
    login: ResponseLike
    monkeypatch.setenv(name="OAUTH_APPLE_CLIENT_ID", value="example.bundle")
    monkeypatch.setenv(
        name="OAUTH_APPLE_CLIENT_SECRET",
        value="jwt-client-secret",
    )

    async def discovery(*, identity: object, http: object) -> dict[str, str]:
        """Avoid external discovery during the browser redirect test.

        Args:
            http: Async HTTP transport.
            identity: Configured OAuth provider identity.

        Returns:
            The resulting validated value.

        """
        expect(
            condition=(identity is not None and http is not None),
            expression="identity is not None and http is not None",
        )
        return {
            "issuer": "https://appleid.apple.com",
            "authorization_endpoint": (
                "https://appleid.apple.com/auth/authorize"
            ),
            "token_endpoint": "https://appleid.apple.com/auth/token",
            "jwks_uri": "https://appleid.apple.com/auth/keys",
        }

    async def verified(
        _self: OAuthHandler,
        *,
        identity: object,
        code: str,
        login: Login,
    ) -> Principal:
        """Return an Apple-verified identity.

        Args:
            _self: Mocked instance receiver.
            code: Provider authorization code.
            identity: Configured OAuth provider identity.
            login: Pending browser login transaction.

        Returns:
            The resulting validated value.

        """
        expect(
            condition=(
                identity is not None and bool(code) and bool(login.nonce)
            ),
            expression="OAuth identity, code and nonce",
        )
        return Principal(subject="apple:123", email="me@example.com")

    monkeypatch.setattr(target=module, name="metadata", value=discovery)
    monkeypatch.setattr(
        target=module.OAuthHandler,
        name="exchange",
        value=verified,
    )
    s: Service = service(identities=("apple",))
    with TestClient(
        app=create_gateway(config=config(tmp_path=tmp_path), service=s),
        base_url=s.public_url,
    ) as client:
        login = client.get(url="/_auth/login/apple", follow_redirects=False)
        expect(
            condition=(login.status_code == HTTPStatus.SEE_OTHER),
            expression="login.status_code == 303",
        )
        state: str = parse_qs(
            qs=urlsplit(url=login.headers["location"]).query,
        )["state"][0]
        callback = client.post(
            url="/_auth/callback/apple",
            data={"state": state, "code": "auth-code"},
            follow_redirects=False,
        )
        expect(
            condition=(callback.status_code == HTTPStatus.SEE_OTHER),
            expression="callback.status_code == 303",
        )
        expect(
            condition=(
                client.get(
                    url=f"/_auth/callback/apple?state={state}&code=auth-code",
                ).status_code
                == HTTPStatus.BAD_REQUEST
            ),
            expression="Invalid Apple callback rejected",
        )


def test_active_websocket_session_revocation(*, tmp_path: Path) -> None:
    """Disconnect authenticated WebSockets.

    Disconnect authenticated WebSockets after their server-side session
    is revoked.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    with local_websocket() as port:
        protected: Service = service(upstream_port=port)
        settings: Config = config(tmp_path=tmp_path, services=(protected,))
        store: SessionStore = SessionStore(
            path=settings.state_dir / "dashboard.sessions.sqlite",
        )
        token: str = store.create(
            principal=Principal(subject="github:123", email="me@example.com"),
        )
        with (
            TestClient(
                app=create_gateway(config=settings, service=protected),
                base_url=protected.public_url,
            ) as client,
            client.websocket_connect(
                url="/socket",
                headers={
                    "origin": protected.public_url,
                    "cookie": f"mt_session={token}",
                },
            ) as websocket,
        ):
            websocket.send_text(data="before-revocation")
            expect(
                condition=(websocket.receive_text() == "before-revocation"),
                expression='websocket.receive_text() == "before-revocation"',
            )
            store.revoke(secret=token)
            with pytest.raises(
                expected_exception=WebSocketDisconnect,
            ) as disconnect:
                _ = websocket.receive_text()
            expect(
                condition=(
                    disconnect.value.code == Constants.websocket_forbidden
                ),
                expression="disconnect.value.code == 4403",
            )


@pytest.mark.parametrize(
    argnames=("headers", "expected"),
    argvalues=[
        ([], False),
        ([(b"content-length", b"0")], False),
        ([(b"content-length", b"x")], False),
        ([(b"content-length", b"7")], True),
        ([(b"transfer-encoding", b"chunked")], True),
    ],
)
def test_only_requests_with_a_body_are_forwarded_with_one(
    headers: list[tuple[bytes, bytes]],
    *,
    expected: bool,
) -> None:
    """A bodyless GET is not turned into a chunked upload.

    Args:
        headers: Raw request headers.
        expected: Whether a body is forwarded.

    """
    request: Request = Request(
        scope={"type": "http", "method": "GET", "headers": headers},
    )
    expect(
        condition=has_body(request=request) is expected,
        expression="body presence follows RFC 9110",
    )
