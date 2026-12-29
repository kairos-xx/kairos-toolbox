# Copyright (c) 2026 Project contributors.
"""Route advertisement and signed invitations, as units and over HTTP."""

from __future__ import annotations

from ipaddress import IPv4Address, IPv4Interface
from sqlite3 import Connection, connect
from typing import TYPE_CHECKING, Final, cast, final

import pytest
from fastapi.testclient import TestClient
from mcp_shipyard.hosting.errors import ForbiddenError, InvalidRequestError
from mcp_shipyard.hosting.routes import (
    InvitationDesk,
    Route,
    RouteAdvisor,
    host_interfaces,
)

from mcp.external.exactus.runtime import Runtime
from mcp.external.exactus.settings import ServiceSettings
from tests.mcp.external.exactus.test_environments import LocalBackends
from tests.tools.stationer.helpers import check, expect
from tools.conjure.job_security import Principal

if TYPE_CHECKING:
    from pathlib import Path

    from mcp_shipyard.hosting.models import JsonObject, JsonValue
    from mcp_shipyard.hosting.routes import Invitation


@final
class Constants:
    """Fixed values of the routing tests.

    Attributes:
        lan_host: A LAN address the fake interface owns.
        lan_peer: Another host on that network.
        remote: An address on no local network.
        public: The configured public base URL.
        wildcard: The all-interfaces bind address.
        owner: Authorization header of the environment's owner.
        stranger: Authorization header of another tenant.
        admin: Authorization header of the administrator.

    """

    lan_host: Final[str] = "192.168.1.20"
    lan_peer: Final[str] = "192.168.1.77"
    remote: Final[str] = "8.8.8.8"
    public: Final[str] = "https://broker.example.test"
    wildcard: Final[str] = str(object=IPv4Address(address=0))
    owner: Final[dict[str, str]] = {
        "Authorization": "Bearer alice-alice-alice-alice",
    }
    stranger: Final[dict[str, str]] = {
        "Authorization": "Bearer bobby-bobby-bobby-bobby",
    }
    admin: Final[dict[str, str]] = {
        "Authorization": "Bearer root-root-root-root-root",
    }


def _interfaces() -> tuple[IPv4Interface, ...]:
    """Stand in for the host's network interfaces.

    Returns:
        One LAN interface.

    """
    return (IPv4Interface(address=f"{Constants.lan_host}/24"),)


def _settings(
    *,
    root: Path,
    host: str,
    public: bool = True,
) -> ServiceSettings:
    """Build settings for a bind address.

    Args:
        root: Data root.
        host: The address the broker listens on.
        public: Whether a public URL is configured.

    Returns:
        The settings.

    """
    return ServiceSettings(
        admin_key="k" * 24,
        data_root=str(object=root),
        host=host,
        port=8730,
        public_url=Constants.public if public else "",
    )


def _urls(*, routes: tuple[Route, ...]) -> list[str]:
    """Reduce routes to their URLs.

    Args:
        routes: The routes.

    Returns:
        Their base URLs, in order.

    """
    return [route.url for route in routes]


def test_routes_are_ordered_by_where_the_caller_is(tmp_path: Path) -> None:
    """Local callers get local endpoints first; remote ones only public.

    Args:
        tmp_path: Per-test directory.

    """
    advisor: RouteAdvisor = RouteAdvisor(
        settings=_settings(root=tmp_path, host=Constants.wildcard),
        interfaces=_interfaces,
    )
    loop: str = "http://127.0.0.1:8730"
    lan: str = f"http://{Constants.lan_host}:8730"
    cases: dict[str | None, tuple[str, list[str]]] = {
        "127.0.0.1": ("loopback", [loop, lan, Constants.public]),
        Constants.lan_peer: ("lan", [lan, Constants.public]),
        Constants.remote: ("remote", [Constants.public]),
        None: ("unknown", [lan, Constants.public]),
        "not-an-address": ("unknown", [lan, Constants.public]),
    }
    for client, (place, expected) in cases.items():
        expect(actual=advisor.classify(client=client), expected=place)
        expect(
            actual=_urls(routes=advisor.routes(client=client, access="both")),
            expected=expected,
        )
    expect(
        actual=_urls(routes=advisor.invitation_routes(access="relay")),
        expected=[lan, Constants.public],
    )


def test_direct_access_never_offers_the_public_endpoint(
    tmp_path: Path,
) -> None:
    """A ``direct`` environment is not offered to remote callers.

    Args:
        tmp_path: Per-test directory.

    """
    advisor: RouteAdvisor = RouteAdvisor(
        settings=_settings(root=tmp_path, host=Constants.wildcard),
        interfaces=_interfaces,
    )
    expect(
        actual=advisor.routes(client=Constants.remote, access="direct"),
        expected=(),
    )
    expect(
        actual=_urls(
            routes=advisor.routes(client=Constants.lan_peer, access="direct"),
        ),
        expected=[f"http://{Constants.lan_host}:8730"],
    )


def test_bind_address_decides_which_endpoints_exist(tmp_path: Path) -> None:
    """Loopback-only and single-address binds advertise only what is real.

    Args:
        tmp_path: Per-test directory.

    """
    local: RouteAdvisor = RouteAdvisor(
        settings=_settings(root=tmp_path, host="127.0.0.1", public=False),
        interfaces=_interfaces,
    )
    expect(
        actual=_urls(routes=local.routes(client=None, access="both")),
        expected=["http://127.0.0.1:8730"],
    )
    expect(
        actual=local.routes(client=Constants.remote, access="both"),
        expected=(),
    )
    single: RouteAdvisor = RouteAdvisor(
        settings=_settings(root=tmp_path, host=Constants.lan_host),
        interfaces=_interfaces,
    )
    expect(
        actual=_urls(routes=single.routes(client="127.0.0.1", access="both")),
        expected=[f"http://{Constants.lan_host}:8730", Constants.public],
    )
    check(
        condition=all(not i.ip.is_loopback for i in host_interfaces()),
        reason="the host interface list must exclude loopback",
    )


def _desk(*, root: Path) -> InvitationDesk:
    """Create an invitation desk rooted in a directory.

    Args:
        root: Data root holding the signing key.

    Returns:
        The desk.

    """
    return InvitationDesk(
        settings=_settings(root=root, host=Constants.wildcard),
    )


def test_invitations_are_signed_single_use_and_tenant_bound(
    tmp_path: Path,
) -> None:
    """Round trip, replay, forgery, foreign tenant and admin override.

    Args:
        tmp_path: Per-test directory.

    """
    desk: InvitationDesk = _desk(root=tmp_path / "a")
    alice: Principal = Principal(name="alice", scopes=frozenset({"read"}))
    bob: Principal = Principal(name="bob", scopes=frozenset({"read"}))
    root: Principal = Principal(name="root", scopes=frozenset({"admin"}))
    routes: tuple[Route, ...] = (
        Route(kind="lan", url="http://192.168.1.20:8730"),
        Route(kind="public", url=Constants.public),
    )

    def fresh() -> str:
        """Issue an invitation for alice.

        Returns:
            The signed URI.

        """
        return desk.issue(
            subject="alice",
            env_id="env-1",
            shell_owner="host",
            routes=routes,
        )[0]

    uri: str = fresh()
    got: Invitation = desk.redeem(uri=uri, principal=alice)
    expect(
        actual=(got.env_id, got.subject, got.shell_owner),
        expected=(
            "env-1",
            "alice",
            "host",
        ),
    )
    expect(actual=got.routes, expected=routes)
    with pytest.raises(expected_exception=InvalidRequestError):
        _ = desk.redeem(uri=uri, principal=alice)
    restarted: InvitationDesk = _desk(root=tmp_path / "a")
    with pytest.raises(expected_exception=InvalidRequestError):
        _ = restarted.redeem(uri=uri, principal=alice)
    revoked: str = fresh()
    with pytest.raises(expected_exception=ForbiddenError):
        desk.revoke(uri=revoked, principal=bob)
    desk.revoke(uri=revoked, principal=alice)
    with pytest.raises(expected_exception=InvalidRequestError):
        _ = _desk(root=tmp_path / "a").redeem(uri=revoked, principal=alice)
    with pytest.raises(expected_exception=ForbiddenError):
        _ = desk.redeem(uri=fresh(), principal=bob)
    expect(
        actual=desk.redeem(uri=fresh(), principal=root).env_id,
        expected="env-1",
    )
    forged: str = fresh()[:-4] + "AAAA"
    for bad in (forged, "exactus://request/v1/garbage", "https://x/y", ""):
        with pytest.raises(expected_exception=InvalidRequestError):
            _ = desk.redeem(uri=bad, principal=alice)
    other: InvitationDesk = _desk(root=tmp_path / "b")
    foreign: str = other.issue(
        subject="alice",
        env_id="env-1",
        shell_owner="host",
        routes=routes,
    )[0]
    with pytest.raises(expected_exception=InvalidRequestError):
        _ = desk.redeem(uri=foreign, principal=alice)


def test_future_replay_schema_is_not_downgraded(tmp_path: Path) -> None:
    """Refuse future replay formats without overwriting their version.

    Args:
        tmp_path: Isolated broker data root.

    """
    database: Path = tmp_path / "invitation-nonces.sqlite3"
    connection: Connection = connect(database=database)
    try:
        connection.execute("PRAGMA user_version = 99")
        with pytest.raises(expected_exception=InvalidRequestError):
            _ = _desk(root=tmp_path)
        expect(
            actual=connection.execute("PRAGMA user_version").fetchone()[0],
            expected=99,
        )
    finally:
        connection.close()


def test_expired_invitations_and_key_persistence(tmp_path: Path) -> None:
    """Old invitations fail; the key survives restarts and is private.

    Args:
        tmp_path: Per-test directory.

    """
    settings: ServiceSettings = ServiceSettings(
        admin_key="k" * 24,
        data_root=str(object=tmp_path),
        invitation_seconds=-30.0,
    )
    alice: Principal = Principal(name="alice", scopes=frozenset({"read"}))
    stale: InvitationDesk = InvitationDesk(settings=settings)
    uri: str = stale.issue(
        subject="alice",
        env_id="env-1",
        shell_owner="host",
        routes=(),
    )[0]
    with pytest.raises(expected_exception=InvalidRequestError):
        _ = stale.redeem(uri=uri, principal=alice)
    key: Path = tmp_path / "invitation.key"
    expect(actual=key.stat().st_mode & 0o777, expected=0o600)
    first: bytes = key.read_bytes()
    _ = InvitationDesk(settings=settings)
    expect(actual=key.read_bytes(), expected=first)
    _ = key.write_bytes(data=b"short")
    with pytest.raises(
        expected_exception=ValueError,
        match="Invalid invitation key length",
    ):
        _ = InvitationDesk(settings=settings)


def _runtime(*, root: Path) -> Runtime:
    """Build a runtime with a LAN bind, a public URL and three tenants.

    Args:
        root: Data root.

    Returns:
        The runtime over local sandboxes.

    """
    return Runtime(
        settings=ServiceSettings(
            api_keys=(
                "alice|submit,read|alice-alice-alice-alice",
                "bob|submit,read|bobby-bobby-bobby-bobby",
                "root|admin|root-root-root-root-root",
            ),
            data_root=str(object=root),
            host=Constants.lan_host,
            port=8730,
            public_url=Constants.public,
            trust_forwarded=True,
        ),
        backend_factory=LocalBackends(),
    )


def _from(*, address: str, base: dict[str, str]) -> dict[str, str]:
    """Add a forwarded-for header to authorization.

    Args:
        address: The client address to claim.
        base: Authorization headers.

    Returns:
        The combined headers.

    """
    return {**base, "X-Forwarded-For": address}


def _call(
    *,
    client: TestClient,
    name: str,
    arguments: JsonObject,
    headers: dict[str, str] = Constants.owner,
) -> JsonObject:
    """Call one MCP tool.

    Args:
        client: The test client.
        name: Tool name.
        arguments: Tool arguments.
        headers: Authorization.

    Returns:
        The tool result object.

    """
    answer: JsonObject = client.post(
        url="/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
    ).json()
    return cast(typ="JsonObject", val=answer["result"])


def test_http_routes_invitations_and_direct_policy(tmp_path: Path) -> None:
    """Routes follow the caller; invitations bind tenants; direct hides.

    Args:
        tmp_path: Per-test data root.

    """
    runtime: Runtime = _runtime(root=tmp_path)
    try:
        with TestClient(app=runtime.app) as client:
            made: JsonObject = client.put(
                url="/v1/environments/claude/r1",
                headers=_from(address="127.0.0.1", base=Constants.owner),
            ).json()
            env_id: str = str(object=made["id"])
            kinds: list[str] = [
                str(object=r["kind"])
                for r in cast(typ="list[JsonObject]", val=made["routes"])
            ]
            expect(actual=kinds, expected=["lan", "public"])
            remote: JsonObject = client.get(
                url=f"/v1/environments/{env_id}/routes",
                headers=_from(address=Constants.remote, base=Constants.owner),
            ).json()
            expect(actual=remote["location"], expected="remote")
            expect(
                actual=[
                    r["url"]
                    for r in cast(typ="list[JsonObject]", val=remote["routes"])
                ],
                expected=[Constants.public],
            )
            invited: JsonObject = client.post(
                url=f"/v1/environments/{env_id}/invitation",
                headers=Constants.owner,
            ).json()
            uri: str = str(object=invited["uri"])
            check(condition=uri.startswith("exactus://"), reason=uri)
            expect(
                actual=client.post(
                    url="/v1/invitations/redeem",
                    headers=Constants.stranger,
                    json={"uri": uri},
                ).status_code,
                expected=403,
            )
            redeemed: JsonObject = client.post(
                url="/v1/invitations/redeem",
                headers=_from(
                    address=Constants.lan_peer,
                    base=Constants.owner,
                ),
                json={"uri": uri},
            ).json()
            expect(actual=redeemed["env_id"], expected=env_id)
            expect(actual=redeemed["shell_owner"], expected="host")
            expect(
                actual=client.post(
                    url="/v1/invitations/redeem",
                    headers=Constants.owner,
                    json={"uri": uri},
                ).status_code,
                expected=400,
            )
            expect(
                actual=client.post(
                    url="/v1/invitations/redeem",
                    headers=Constants.owner,
                    json={},
                ).status_code,
                expected=400,
            )
            expect(
                actual=client.post(
                    url=f"/v1/environments/{env_id}/invitation",
                    headers=Constants.stranger,
                ).status_code,
                expected=403,
            )
            direct: JsonObject = client.put(
                url=f"/v1/environments/{env_id}/policy",
                headers=Constants.admin,
                json={"access": "direct"},
            ).json()
            expect(actual=direct["access"], expected="direct")
            check(
                condition="container_endpoint" in direct,
                reason="a direct policy must explain the missing endpoint",
            )
            hidden: JsonObject = client.get(
                url=f"/v1/environments/{env_id}/routes",
                headers=_from(address=Constants.remote, base=Constants.owner),
            ).json()
            expect(actual=hidden["routes"], expected=[])
    finally:
        runtime.stop()


def test_mcp_route_and_invitation_tools(tmp_path: Path) -> None:
    """The same handshake works over MCP.

    Args:
        tmp_path: Per-test data root.

    """
    runtime: Runtime = _runtime(root=tmp_path)
    try:
        with TestClient(app=runtime.app) as client:
            env: JsonObject = cast(
                typ="JsonObject",
                val=_call(
                    client=client,
                    name="environment_ensure",
                    arguments={"agent": "claude", "session": "r2"},
                )["structuredContent"],
            )
            ids: JsonObject = {"env_id": env["id"]}
            routes: JsonObject = cast(
                typ="JsonObject",
                val=_call(
                    client=client,
                    name="environment_routes",
                    arguments=ids,
                )["structuredContent"],
            )
            expect(
                actual=len(cast(typ="list[JsonValue]", val=routes["routes"])),
                expected=2,
            )
            invite: JsonObject = cast(
                typ="JsonObject",
                val=_call(
                    client=client,
                    name="environment_invite",
                    arguments=ids,
                )["structuredContent"],
            )
            redeemed: JsonObject = _call(
                client=client,
                name="invitation_redeem",
                arguments={"uri": invite["uri"]},
            )
            expect(actual=redeemed["isError"], expected=False)
            expect(
                actual=_call(
                    client=client,
                    name="invitation_redeem",
                    arguments={"uri": invite["uri"]},
                )["isError"],
                expected=True,
            )
            expect(
                actual=_call(
                    client=client,
                    name="environment_routes",
                    arguments=ids,
                    headers=Constants.stranger,
                )["isError"],
                expected=True,
            )
    finally:
        runtime.stop()
