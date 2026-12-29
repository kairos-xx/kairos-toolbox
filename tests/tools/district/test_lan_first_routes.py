# Copyright (c) 2026 Project contributors.
"""Test that invitations prefer the host's local address when it is nearby."""

from __future__ import annotations

from base64 import urlsafe_b64encode
from json import dumps
from typing import TYPE_CHECKING, Final, final
from zlib import compress

from district import remote_client
from district.identity import IdentityStore
from district.invitation import LanHint, host_descriptor, invitation_descriptor
from district.public_link import publish_base
from district.remote_client import HostRoute, RemoteReceiver

from .helpers import check, expect
from .test_remote_client import Responder

if TYPE_CHECKING:
    from pathlib import Path

    import pytest
    from district.json_config import JsonValue


@final
class Constants:
    """Group the addresses and identities used by these tests.

    Attributes:
        public: The host's permanent public origin.
        lan: The host's local-network origin.
        host: Identity the genuine host reports.

    """

    public: Final[str] = "https://studio.tail1234.ts.net"
    lan: Final[str] = "http://192.168.1.20:9002"
    host: Final[str] = "host-1"


@final
class Network:
    """A scripted network around one local address.

    Attributes:
        opened: Addresses that were dialled.
        reachable: Whether the local address accepts connections.
        health: Body the local address answers ``/health`` with.

    """

    def __init__(self, *, reachable: bool, health: bytes) -> None:
        """Script the local address.

        Args:
            reachable: Whether connections succeed.
            health: Body returned for ``/health``.

        """
        self.reachable: bool = reachable
        self.health: bytes = health
        self.opened: list[tuple[str, int]] = []

    @staticmethod
    def request(*, method: str, url: str) -> None:
        """Accept the health request.

        Args:
            method: Ignored HTTP method.
            url: Ignored request path.

        """
        _ = (method, url)

    def create_connection(
        self,
        *,
        address: tuple[str, int],
        timeout: float,
    ) -> Network:
        """Accept or refuse a connection.

        Args:
            address: Host and port dialled.
            timeout: Ignored connect timeout.

        Returns:
            This object, usable as a context manager.

        Raises:
            OSError: When the address is scripted as unreachable.

        """
        _ = timeout
        self.opened.append(address)
        if not self.reachable:
            msg: str = "unreachable"
            raise OSError(msg)
        return self

    def http(self, *, host: str, port: int | None, timeout: float) -> Network:
        """Build the health connection.

        Args:
            host: Ignored host.
            port: Ignored port.
            timeout: Ignored timeout.

        Returns:
            This object, acting as the HTTP connection.

        """
        _ = (host, port, timeout)
        return self

    def getresponse(self) -> Network:
        """Return the scripted reply.

        Returns:
            This object, acting as the response.

        """
        return self

    def read(self) -> bytes:
        """Return the health body.

        Returns:
            The scripted bytes.

        """
        return self.health

    def close(self) -> None:
        """Release nothing."""

    def __enter__(self) -> Network:
        """Enter the connection context.

        Returns:
            This object.

        """
        return self

    def __exit__(self, *_exc: object) -> None:
        """Leave the connection context.

        Args:
            *_exc: Ignored exception details.

        """


def _on(*, monkeypatch: pytest.MonkeyPatch, network: Network) -> None:
    """Route the receiver's sockets through a scripted network.

    Args:
        monkeypatch: Pytest patch helper.
        network: The scripted network.

    """
    monkeypatch.setattr(
        target=remote_client,
        name="create_connection",
        value=network.create_connection,
    )
    monkeypatch.setattr(
        target=remote_client,
        name="HTTPConnection",
        value=network.http,
    )


def _genuine() -> bytes:
    """Build the health body the real host answers with.

    Returns:
        The JSON body.

    """
    return dumps(obj={"status": "ok", "hostId": Constants.host}).encode()


def _nearby(
    *,
    monkeypatch: pytest.MonkeyPatch,
    reachable: bool = True,
    health: bytes | None = None,
) -> Network:
    """Place the receiver near, or away from, the host.

    Args:
        monkeypatch: Pytest patch helper.
        reachable: Whether the local address accepts connections.
        health: Body the local address answers with; the host's by default.

    Returns:
        The scripted network.

    """
    network: Network = Network(
        reachable=reachable,
        health=_genuine() if health is None else health,
    )
    _on(monkeypatch=monkeypatch, network=network)
    return network


def _descriptor() -> str:
    """Build a descriptor with a public route and a local hint.

    Returns:
        The encoded descriptor.

    """
    return host_descriptor(
        address="studio.tail1234.ts.net",
        port=443,
        invitation="inv-1",
        scheme="https",
        lan=LanHint(origin=Constants.lan, host_id=Constants.host),
    )


def _redeem() -> dict[str, JsonValue]:
    """Build the host's answer to a redeemed invitation.

    Returns:
        A response carrying a grant for session ``s1``.

    """
    return {
        "invitation": {
            "grant": {
                "session": "s1",
                "token": "tok",
                "expiresAt": "2999-01-01T00:00:00+00:00",
            },
        },
    }


def test_descriptor_carries_the_local_hint_and_identity() -> None:
    """A receiver learns where the host is on its own network."""
    route: HostRoute = HostRoute.decode(token=_descriptor())
    expect(actual=route.base_url, expected=f"{Constants.public}:443")
    expect(actual=route.lan_url, expected=Constants.lan)
    expect(actual=route.host_id, expected=Constants.host)


def test_a_hint_without_an_identity_is_not_used() -> None:
    """An unverifiable local address is dropped rather than trusted."""
    document: bytes = dumps(
        obj={
            "address": "studio.tail1234.ts.net",
            "port": 443,
            "metadata": {
                "scheme": "https",
                "invitation": "inv-1",
                "lan": Constants.lan,
            },
        },
    ).encode()
    route: HostRoute = HostRoute.decode(
        token="dlh1."
        + urlsafe_b64encode(s=compress(document)).decode().rstrip("="),
    )
    expect(actual=route.lan_url, expected=None)
    expect(actual=route.host_id, expected=None)


def test_receiver_connects_through_the_local_address_when_nearby(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Redeeming never leaves the local network when the host is on it.

    Args:
        monkeypatch: Pytest patch helper.
        tmp_path: Scratch home directory.

    """
    _ = _nearby(monkeypatch=monkeypatch)
    answer: Responder = Responder(answers=[_redeem()])
    monkeypatch.setattr(
        target=RemoteReceiver,
        name="_request",
        value=staticmethod(answer),
    )
    document: dict[str, JsonValue] = RemoteReceiver(home=tmp_path).connect(
        session_id="s1",
        host=_descriptor(),
    )
    expect(
        actual=answer.calls[0]["url"],
        expected=f"{Constants.lan}/api/invitations/inv-1/redeem",
    )
    expect(actual=document["baseUrl"], expected=f"{Constants.public}:443")
    expect(actual=document["lanUrl"], expected=Constants.lan)
    expect(actual=document["hostId"], expected=Constants.host)


def test_receiver_uses_the_public_route_when_the_host_is_away(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """An unreachable local address changes nothing about the public route.

    Args:
        monkeypatch: Pytest patch helper.
        tmp_path: Scratch home directory.

    """
    _ = _nearby(monkeypatch=monkeypatch, reachable=False)
    answer: Responder = Responder(answers=[_redeem()])
    monkeypatch.setattr(
        target=RemoteReceiver,
        name="_request",
        value=staticmethod(answer),
    )
    _ = RemoteReceiver(home=tmp_path).connect(
        session_id="s1",
        host=_descriptor(),
    )
    expect(
        actual=answer.calls[0]["url"],
        expected=f"{Constants.public}:443/api/invitations/inv-1/redeem",
    )


def test_a_different_host_on_the_same_address_is_not_trusted(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Private addresses repeat across networks, so identity decides.

    Args:
        monkeypatch: Pytest patch helper.
        tmp_path: Scratch home directory.

    """
    for health in (
        dumps(obj={"status": "ok", "hostId": "someone-else"}).encode(),
        b"<html>router login</html>",
        b"[]",
    ):
        _ = _nearby(monkeypatch=monkeypatch, health=health)
        answer: Responder = Responder(answers=[_redeem()])
        monkeypatch.setattr(
            target=RemoteReceiver,
            name="_request",
            value=staticmethod(answer),
        )
        _ = RemoteReceiver(home=tmp_path).connect(
            session_id="s1",
            host=_descriptor(),
        )
        check(
            condition=str(object=answer.calls[0]["url"]).startswith(
                Constants.public,
            ),
            reason="an unverified local address must never get the invitation",
        )


def test_saved_grants_follow_the_receiver_between_networks(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Commands go local at home and over the public route elsewhere.

    Args:
        monkeypatch: Pytest patch helper.
        tmp_path: Scratch home directory.

    """
    receiver: RemoteReceiver = RemoteReceiver(home=tmp_path)
    reply: dict[str, JsonValue] = {"stdout": "", "stderr": "", "exitCode": 0}
    answer: Responder = Responder(answers=[_redeem(), reply, reply])
    monkeypatch.setattr(
        target=RemoteReceiver,
        name="_request",
        value=staticmethod(answer),
    )
    _ = _nearby(monkeypatch=monkeypatch)
    _ = receiver.connect(session_id="s1", host=_descriptor())
    _ = receiver.execute(session_id="s1", arguments=("ls",))
    _ = _nearby(monkeypatch=monkeypatch, reachable=False)
    _ = receiver.execute(session_id="s1", arguments=("ls",))
    expect(
        actual=answer.calls[1]["url"],
        expected=f"{Constants.lan}/api/tunnel/v1/s1/command",
    )
    expect(
        actual=answer.calls[2]["url"],
        expected=f"{Constants.public}:443/api/tunnel/v1/s1/command",
    )


def test_a_descriptor_without_a_hint_never_touches_the_network(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Hosts that advertise no local address are reached directly.

    Args:
        monkeypatch: Pytest patch helper.
        tmp_path: Scratch home directory.

    """
    network: Network = _nearby(monkeypatch=monkeypatch)
    answer: Responder = Responder(answers=[_redeem()])
    monkeypatch.setattr(
        target=RemoteReceiver,
        name="_request",
        value=staticmethod(answer),
    )
    _ = RemoteReceiver(home=tmp_path).connect(
        session_id="s1",
        host=host_descriptor(
            address="203.0.113.10",
            port=8443,
            invitation="inv-1",
            scheme="https",
        ),
    )
    expect(actual=network.opened, expected=[])


def test_invitations_use_the_permanent_url_with_a_local_hint(
    tmp_path: Path,
) -> None:
    """The public origin is primary and the LAN listener rides along.

    Args:
        tmp_path: Isolated District home.

    """
    publish_base(home=tmp_path, url=Constants.public, lan_url=Constants.lan)
    route: HostRoute = HostRoute.decode(
        token=invitation_descriptor(
            home=tmp_path,
            server=(1, "token", "192.168.1.20", 9002, "http://x/"),
            invitation="inv-1",
        ),
    )
    expect(actual=route.base_url, expected=f"{Constants.public}:443")
    expect(actual=route.lan_url, expected=Constants.lan)
    expect(
        actual=route.host_id,
        expected=IdentityStore(home=tmp_path).host_id(),
    )


def test_a_loopback_dashboard_advertises_no_local_hint(tmp_path: Path) -> None:
    """Another machine cannot reach the host's loopback address.

    Args:
        tmp_path: Isolated District home.

    """
    publish_base(home=tmp_path, url=Constants.public, lan_url=Constants.lan)
    route: HostRoute = HostRoute.decode(
        token=invitation_descriptor(
            home=tmp_path,
            server=(1, "token", "127.0.0.1", 9002, "http://x/"),
            invitation="inv-1",
        ),
    )
    expect(actual=route.lan_url, expected=None)


def test_without_a_public_route_the_local_address_is_the_route(
    tmp_path: Path,
) -> None:
    """A host that is not published keeps its existing behaviour.

    Args:
        tmp_path: Isolated District home.

    """
    route: HostRoute = HostRoute.decode(
        token=invitation_descriptor(
            home=tmp_path,
            server=(1, "token", "192.168.1.20", 9002, "http://x/"),
            invitation="inv-1",
        ),
    )
    expect(actual=route.base_url, expected=Constants.lan)
    expect(actual=route.lan_url, expected=None)
