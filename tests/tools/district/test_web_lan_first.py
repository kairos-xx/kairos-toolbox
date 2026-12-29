# Copyright (c) 2026 Project contributors.
"""Test that a tunnelled browser on the host's network is moved onto it."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final, final

from district.core import District, SessionRepository
from district.identity import IdentityStore
from district.models import SessionEntry
from district.network_origin import PublicAddresses
from district.pairing import PairingAuth, PairingConstants, PairingKind
from district.web import WebDashboard
from fastapi.testclient import TestClient

from .helpers import Response, check, expect

if TYPE_CHECKING:
    from pathlib import Path


@final
class Constants:
    """Group the addresses used by these tests.

    Attributes:
        lan: The origin a device on the host's network reaches.
        same: Public address shared by the host and the browser.
        other: Public address of an unrelated browser.
        shell: The district session the viewer may watch.

    """

    lan: Final[str] = "http://192.168.1.20:9002/"
    same: Final[str] = "8.8.8.8"
    other: Final[str] = "1.1.1.1"
    shell: Final[str] = "e53cf5"


def _dashboard(*, home: Path, host: str = "192.168.1.20") -> WebDashboard:
    """Create a paired dashboard listening on one host address.

    Args:
        home: Isolated District home.
        host: Address the dashboard reports listening on.

    Returns:
        Dashboard with one live session and a known public address.

    """
    dashboard: WebDashboard = WebDashboard(
        service=District(repository=SessionRepository(home=home)),
        home=home,
    )
    dashboard.auth = PairingAuth.for_home(home=home)
    dashboard.public_addresses = PublicAddresses(
        probe=lambda: frozenset({Constants.same}),
    )
    dashboard.service.repository.add(
        entry=SessionEntry(
            id=Constants.shell,
            command=f"district {Constants.shell}",
            session=f"district-{Constants.shell}",
            backend="hook",
        ),
    )
    started_token: str = str(object=42)
    dashboard.database.set_web_server(
        pid=42,
        started_token=started_token,
        host=host,
        port=9002,
        url="http://127.0.0.1:9002/",
    )
    return dashboard


def _get(
    *,
    dashboard: WebDashboard,
    url: str,
    cookie: str | None,
    address: str = Constants.same,
) -> Response:
    """Fetch one page the way the tunnel delivers it.

    Args:
        dashboard: Dashboard under test.
        url: Request path and query.
        cookie: Credential the browser holds, if any.
        address: Public address the tunnel reports for the browser.

    Returns:
        The unfollowed response.

    """
    with TestClient(
        app=dashboard.application(),
        follow_redirects=False,
    ) as client:
        if cookie is not None:
            client.cookies.set(name=PairingConstants.cookie, value=cookie)
        return client.get(url=url, headers={"x-forwarded-for": address})


def _owner(*, home: Path) -> str:
    """Mint the cookie of a signed-in owner browser.

    The dashboard loads the same persisted key, so the cookie is valid.

    Args:
        home: District home that holds the signing key.

    Returns:
        The owner cookie value.

    """
    return PairingAuth.for_home(home=home).mint(kind=PairingKind.session)


def _viewer(*, home: Path) -> str:
    """Mint the cookie of a read-only browser bound to one session.

    Args:
        home: District home that holds the signing key.

    Returns:
        The viewer cookie value.

    """
    return PairingAuth.for_home(home=home).mint_viewer(
        session_id=Constants.shell,
    )


def test_signed_in_owner_on_the_hosts_network_is_moved_to_the_lan(
    tmp_path: Path,
) -> None:
    """The dashboard opens on the local address, not the tunnel.

    Args:
        tmp_path: Isolated District home.

    """
    dashboard: WebDashboard = _dashboard(home=tmp_path)
    response: Response = _get(
        dashboard=dashboard,
        url="/",
        cookie=_owner(home=tmp_path),
    )
    expect(actual=response.status_code, expected=307)
    check(
        condition=response.headers["location"].startswith(Constants.lan),
        reason="an owner on the host's network must leave the tunnel",
    )
    check(
        condition=response.headers["cache-control"] == "no-store",
        reason="a one-time pairing link must never be cached",
    )


def test_a_visitor_with_no_credential_is_never_given_one(
    tmp_path: Path,
) -> None:
    """Sharing the public address is not a login.

    Args:
        tmp_path: Isolated District home.

    """
    response: Response = _get(
        dashboard=_dashboard(home=tmp_path),
        url="/",
        cookie=None,
    )
    expect(actual=response.status_code, expected=401)
    check(
        condition="location" not in response.headers,
        reason="no LAN pairing link may be minted for an anonymous visitor",
    )


def test_a_browser_on_another_network_stays_on_the_tunnel(
    tmp_path: Path,
) -> None:
    """Only the host's own public address selects the local route.

    Args:
        tmp_path: Isolated District home.

    """
    response: Response = _get(
        dashboard=_dashboard(home=tmp_path),
        url="/",
        cookie=_owner(home=tmp_path),
        address=Constants.other,
    )
    expect(actual=response.status_code, expected=200)


def test_remote_query_keeps_the_browser_on_the_tunnel(tmp_path: Path) -> None:
    """A network that isolates devices can opt out of the local route.

    Args:
        tmp_path: Isolated District home.

    """
    response: Response = _get(
        dashboard=_dashboard(home=tmp_path),
        url="/?remote=1",
        cookie=_owner(home=tmp_path),
    )
    expect(actual=response.status_code, expected=200)


def test_a_loopback_only_dashboard_has_no_local_route(tmp_path: Path) -> None:
    """Without a LAN listener there is nowhere to move the browser.

    Args:
        tmp_path: Isolated District home.

    """
    response: Response = _get(
        dashboard=_dashboard(home=tmp_path, host="127.0.0.1"),
        url="/",
        cookie=_owner(home=tmp_path),
    )
    expect(actual=response.status_code, expected=200)


def test_a_viewer_keeps_only_its_own_session_on_the_lan(
    tmp_path: Path,
) -> None:
    """The local link is scoped to the session the viewer may watch.

    Args:
        tmp_path: Isolated District home.

    """
    response: Response = _get(
        dashboard=_dashboard(home=tmp_path),
        url=f"/console?session={Constants.shell}",
        cookie=_viewer(home=tmp_path),
    )
    expect(actual=response.status_code, expected=307)
    location: str = response.headers["location"]
    check(
        condition=location.startswith(Constants.lan),
        reason="a viewer on the host's network must leave the tunnel",
    )
    check(
        condition=f"session={Constants.shell}" in location,
        reason="the local link must stay bound to the viewer's session",
    )


def test_an_owner_console_deep_link_is_not_rewritten(tmp_path: Path) -> None:
    """A console URL is not collapsed into the dashboard root.

    Args:
        tmp_path: Isolated District home.

    """
    response: Response = _get(
        dashboard=_dashboard(home=tmp_path),
        url=f"/console?session={Constants.shell}",
        cookie=_owner(home=tmp_path),
    )
    expect(actual=response.status_code, expected=200)


def test_health_reports_the_host_identity(tmp_path: Path) -> None:
    """Receivers confirm which host answered before trusting a local address.

    Args:
        tmp_path: Isolated District home.

    """
    with TestClient(app=_dashboard(home=tmp_path).application()) as client:
        reply: Response = client.get(url="/health")
    expect(actual=reply.status_code, expected=200)
    expect(
        actual=reply.json()["hostId"],
        expected=IdentityStore(home=tmp_path).host_id(),
    )
