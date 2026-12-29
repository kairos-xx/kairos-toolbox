# Copyright (c) 2026 Project contributors.
"""Test public QR routing between LAN and reverse approval."""

from __future__ import annotations

from re import Match, search
from typing import TYPE_CHECKING

from district.core import District, SessionRepository
from district.models import SessionEntry
from district.network_origin import PublicAddresses
from district.pairing import PairingAuth
from district.remote_pairing import RemotePairing
from district.web import WebDashboard
from fastapi.testclient import TestClient

from .helpers import Response, check, expect, present

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def _dashboard(*, home: Path) -> WebDashboard:
    """Create a paired dashboard with one live session.

    Args:
        home: Isolated District home.

    Returns:
        Dashboard wired to a repository with one session.

    """
    dashboard: WebDashboard = WebDashboard(
        service=District(repository=SessionRepository(home=home)),
        home=home,
    )
    dashboard.auth = PairingAuth.for_home(home=home)
    dashboard.public_addresses = PublicAddresses(
        probe=lambda: frozenset({"8.8.8.8"}),
    )
    dashboard.service.repository.add(
        entry=SessionEntry(
            id="e53cf5",
            command="district e53cf5",
            session="district-e53cf5",
            backend="hook",
        ),
    )
    started_token: str = str(object=42)
    dashboard.database.set_web_server(
        pid=42,
        started_token=started_token,
        host="192.168.1.20",
        port=9002,
        url="http://127.0.0.1:9002/",
    )
    return dashboard


def test_same_gateway_redirects_to_lan_pairing(tmp_path: Path) -> None:
    """A phone behind the host gateway automatically enters LAN pairing.

    Args:
        tmp_path: Isolated District home.

    """
    dashboard: WebDashboard = _dashboard(home=tmp_path)
    with TestClient(
        app=dashboard.application(),
        follow_redirects=False,
    ) as client:
        response: Response = client.get(
            url="/district/session/v1/e53cf5",
            headers={"x-forwarded-for": "8.8.8.8"},
        )
    expect(actual=response.status_code, expected=307)
    check(
        condition=response.headers["location"].startswith(
            "http://192.168.1.20:9002/",
        ),
        reason="same-gateway phone must continue through the LAN listener",
    )


def test_other_gateway_receives_six_digit_approval(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An off-LAN phone sees a code while the host approval window opens.

    Args:
        tmp_path: Isolated District home.
        monkeypatch: Pytest patch helper.

    """

    def skip_window(_pairing: RemotePairing, *, request_id: str) -> None:
        """Avoid opening Qt during the HTTP test.

        Args:
            _pairing: Pairing instance whose window is suppressed.
            request_id: Pending request identity.

        """
        _ = request_id

    monkeypatch.setattr(
        target=RemotePairing,
        name="_open_window",
        value=skip_window,
    )
    dashboard: WebDashboard = _dashboard(home=tmp_path)
    with TestClient(app=dashboard.application()) as client:
        response: Response = client.get(
            url="/district/session/v1/e53cf5",
            headers={"x-forwarded-for": "1.1.1.1"},
        )
    expect(actual=response.status_code, expected=200)
    check(
        condition="Approve this phone" in response.text,
        reason="off-LAN page must explain reverse approval",
    )
    check(
        condition="__PAIR_CODE__" not in response.text,
        reason="the six-digit template value must be rendered",
    )


def test_remote_approval_sets_reusable_session_cookie(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Approval gives that phone a secure read-only cookie for one shell.

    Args:
        tmp_path: Isolated District home.
        monkeypatch: Pytest patch helper.

    """

    def skip_window(_pairing: RemotePairing, *, request_id: str) -> None:
        """Avoid opening Qt while the test enters the code directly.

        Args:
            _pairing: Pairing instance whose window is suppressed.
            request_id: Pending request identity.

        """
        _ = request_id

    monkeypatch.setattr(
        target=RemotePairing,
        name="_open_window",
        value=skip_window,
    )
    dashboard: WebDashboard = _dashboard(home=tmp_path)
    with TestClient(
        app=dashboard.application(),
        base_url="https://district.example",
    ) as client:
        page: Response = client.get(
            url="/district/session/v1/e53cf5",
            headers={"x-forwarded-for": "1.1.1.1"},
        )
        code_match: Match[str] | None = search(
            pattern=r'approval code">\s*(\d{6})\s*</p>',
            string=page.text,
        )
        request_match: Match[str] | None = search(
            pattern=(
                '<template id="pair'
                '-request">(?:"|&quot;)([^<&"]+)(?:"|&quot;)<'
                "/template>"
            ),
            string=page.text,
        )
        code: str = present(value=code_match).group(1)
        request_id: str = present(value=request_match).group(1)
        check(
            condition=RemotePairing(home=tmp_path).approve(
                request_id=request_id,
                code=code,
            ),
            reason="host-entered mobile code must approve the request",
        )
        approval: Response = client.get(
            url=(f"/pair-approval?request_id={request_id}&session=e53cf5"),
            headers={"x-forwarded-proto": "https"},
        )
        expect(actual=approval.status_code, expected=200)
        check(
            condition=approval.json()["approved"] is True,
            reason="the waiting phone must receive approval",
        )
        cookie: str = approval.headers["set-cookie"]
        for attribute in ("HttpOnly", "Secure", "SameSite=lax"):
            check(
                condition=attribute in cookie,
                reason=f"viewer cookie must include {attribute}",
            )
        enrollment: Response = client.get(
            url=str(object=approval.json()["url"]),
        )
        expect(actual=enrollment.status_code, expected=200)
        check(
            condition="Save passkey" in enrollment.text,
            reason="approved phone must be offered persistent device access",
        )
        expect(
            actual=client.get(
                url="/console?session=e53cf5&readonly=1",
            ).status_code,
            expected=200,
        )
        repeated: Response = client.get(
            url="/district/session/v1/e53cf5",
            follow_redirects=False,
        )
        expect(actual=repeated.status_code, expected=307)
        expect(
            actual=repeated.headers["location"],
            expected="/console?session=e53cf5&readonly=1",
        )
