# Copyright (c) 2026 Project contributors.
"""Tests for the FastAPI guard."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final, Protocol, final

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from local_access.errors import LocalAccessError
from local_access.guard import add_local_route, check_signature, inject_local
from local_access.policy import LanPolicy
from local_access.transport import private_listener

from .helpers import expect

if TYPE_CHECKING:
    from starlette.types import ASGIApp, Receive, Scope, Send


class HttpResponse(Protocol):
    """Expose the status and JSON body independent of test-client backend."""

    def json(self) -> dict[str, bool]:
        """Decode endpoint JSON.

        Returns:
            JSON classification.

        """
        ...


@final
class Constants:
    """Group the fixtures of this module.

    Attributes:
        host: Listener address.
        client: LAN client address.
        router: Excluded peer.

    """

    host: Final[str] = "192.168.1.23"
    client: Final[str] = "192.168.1.50"
    router: Final[str] = "192.168.1.1"


def _policy() -> LanPolicy:
    """Build the standard test policy.

    Returns:
        A /24 policy.

    """
    return LanPolicy.from_values(
        networks=["192.168.1.0/24"],
        destinations=[Constants.host],
        excluded_peers=[Constants.router],
    )


def _app() -> FastAPI:
    """Build an application with open, protected and routed endpoints.

    Returns:
        The application.

    """
    app: FastAPI = FastAPI()
    policy: LanPolicy = _policy()

    @app.get(path="/open")
    @inject_local(policy=policy)
    async def open_route(*, local_accessed: bool) -> dict[str, bool]:
        """Report the classification.

        Args:
            local_accessed: Injected classification.

        Returns:
            The flag.

        """
        return {"local_accessed": local_accessed}

    @app.get(path="/sync")
    @inject_local(policy=policy)
    def sync_route(*, local_accessed: bool) -> dict[str, bool]:
        """Report the classification from a synchronous endpoint.

        Args:
            local_accessed: Injected classification.

        Returns:
            The flag.

        """
        return {"local_accessed": local_accessed}

    @app.get(path="/private")
    @inject_local(required=True, policy=policy)
    async def private_route(*, local_accessed: bool) -> dict[str, bool]:
        """Serve LAN clients only.

        Args:
            local_accessed: Injected classification.

        Returns:
            The flag.

        """
        return {"local_accessed": local_accessed}

    @app.get(path="/private-sync")
    @inject_local(required=True, policy=policy)
    def private_sync(*, local_accessed: bool) -> dict[str, bool]:
        """Serve LAN clients only, synchronously.

        Args:
            local_accessed: Injected classification.

        Returns:
            The flag.

        """
        return {"local_accessed": local_accessed}

    _ = (open_route, sync_route, private_route, private_sync)
    router: APIRouter = APIRouter()

    @inject_local(policy=policy)
    def routed(*, local_accessed: bool) -> dict[str, bool]:
        """Serve through explicit registration.

        Args:
            local_accessed: Injected classification.

        Returns:
            The flag.

        """
        return {"local_accessed": local_accessed}

    add_local_route(app=router, path="/routed", endpoint=routed)
    add_local_route(
        app=app,
        path="/routed-post",
        endpoint=routed,
        methods=["POST"],
    )
    app.include_router(router=router)
    return app


def _client(*, peer: str, vouch: bool) -> TestClient:
    """Build a test client reaching the app from a given peer.

    Args:
        peer: Client address seen by the server.
        vouch: Whether a private-listener adapter vouches the destination.

    Returns:
        The client.

    """
    app: ASGIApp = (
        private_listener(app=_app(), address=Constants.host)
        if vouch
        else _app()
    )
    server_aware: _WithServer = _WithServer(app=app)
    return TestClient(app=server_aware, client=(peer, 50000))


class _WithServer:
    """ASGI wrapper that sets the server address like a real server."""

    def __init__(self, *, app: ASGIApp) -> None:
        """Wrap an application.

        Args:
            app: Application receiving the adjusted scope.

        """
        self.application: ASGIApp = app

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        """Set the server address and delegate.

        Args:
            scope: ASGI scope.
            receive: ASGI receive callable.
            send: ASGI send callable.

        """
        if scope["type"] == "http":
            scope["server"] = (Constants.host, 8765)
        await self.application(scope, receive, send)


@pytest.mark.parametrize(argnames="path", argvalues=["/open", "/sync"])
def test_flag_is_true_for_a_verified_lan_peer(path: str) -> None:
    """A vouched destination and an allowed peer inject ``True``.

    Args:
        path: Endpoint under test.

    """
    reply: HttpResponse = _client(peer=Constants.client, vouch=True).get(
        url=path,
    )
    expect(actual=reply.json(), expected={"local_accessed": True})


@pytest.mark.parametrize(
    argnames=("peer", "vouch"),
    argvalues=[
        (Constants.client, False),
        (Constants.router, True),
        ("10.9.9.9", True),
    ],
)
def test_flag_is_false_without_proof(peer: str, *, vouch: bool) -> None:
    """Missing proof or a foreign peer inject ``False``.

    Args:
        peer: Client address.
        vouch: Whether the destination is vouched for.

    """
    reply: HttpResponse = _client(peer=peer, vouch=vouch).get(url="/open")
    expect(actual=reply.json(), expected={"local_accessed": False})


def test_required_endpoints_hide_from_non_lan_clients() -> None:
    """Refused requests look like a missing route."""
    denied: TestClient = _client(peer="10.9.9.9", vouch=True)
    expect(actual=denied.get(url="/private").status_code, expected=404)
    expect(actual=denied.get(url="/private-sync").status_code, expected=404)
    allowed: TestClient = _client(peer=Constants.client, vouch=True)
    expect(
        actual=allowed.get(url="/private").json(),
        expected={"local_accessed": True},
    )
    expect(
        actual=allowed.get(url="/private-sync").json(),
        expected={"local_accessed": True},
    )


def test_registered_routes_are_injected() -> None:
    """``add_local_route`` keeps the injected dependency."""
    client: TestClient = _client(peer=Constants.client, vouch=True)
    expect(
        actual=client.get(url="/routed").json(),
        expected={"local_accessed": True},
    )
    expect(actual=client.post(url="/routed-post").status_code, expected=200)


def test_direct_calls_fail_closed() -> None:
    """Unprotected calls get ``False``; protected calls are refused."""

    @inject_local(policy=_policy())
    def open_call(*, local_accessed: bool) -> bool:
        """Echo the flag.

        Args:
            local_accessed: Injected flag.

        Returns:
            The flag.

        """
        return local_accessed

    @inject_local(required=True, policy=_policy())
    def closed_call(*, local_accessed: bool) -> bool:
        """Echo the flag.

        Args:
            local_accessed: Injected flag.

        Returns:
            The flag.

        """
        return local_accessed

    expect(actual=open_call(), expected=False)
    with pytest.raises(expected_exception=PermissionError):
        _ = closed_call()


@pytest.mark.anyio
async def test_direct_async_calls_fail_closed() -> None:
    """Async protected endpoints also refuse direct calls."""

    @inject_local(required=True, policy=_policy())
    async def closed_call(*, local_accessed: bool) -> bool:
        """Echo the flag.

        Args:
            local_accessed: Injected flag.

        Returns:
            The flag.

        """
        return local_accessed

    with pytest.raises(expected_exception=PermissionError):
        _ = await closed_call()


def test_bad_endpoint_signatures_are_rejected() -> None:
    """The leading ``local_accessed: bool`` parameter is mandatory."""

    def no_params() -> None:
        """Take nothing."""

    def wrong_name(*, flag: bool) -> bool:
        """Name the flag wrongly.

        Args:
            flag: Flag.

        Returns:
            The flag.

        """
        return flag

    def defaulted(*, local_accessed: bool = False) -> bool:
        """Provide a default for the flag.

        Args:
            local_accessed: Flag.

        Returns:
            The flag.

        """
        return local_accessed

    def wrong_type(local_accessed: str) -> str:
        """Annotate the flag wrongly.

        Args:
            local_accessed: Flag.

        Returns:
            The flag.

        """
        return local_accessed

    for function in (no_params, wrong_name, defaulted, wrong_type):
        with pytest.raises(expected_exception=LocalAccessError):
            check_signature(function=function)
