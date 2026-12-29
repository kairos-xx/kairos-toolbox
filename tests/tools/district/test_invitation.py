# Copyright (c) 2026 Project contributors.
"""Named shell invitations over the existing URI policy implementation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, final, override
from unittest.mock import patch

import pytest
from district.authorization_policy import AuthorizationPolicy
from district.core import District, SessionRepository
from district.district_commands import DistrictCommands
from district.invitation import (
    InvitationIssuer,
    InvitationRequest,
    TunnelPolicy,
    duration_seconds,
)
from district.json_config import JsonConfig
from district.models import SessionEntry
from district.product import state_directory
from district.receiver_audit import ReceiverFingerprint
from district.remote_pairing import RemotePairing
from district.uri_registry import UriRegistry
from district.web import WebDashboard
from fastapi.testclient import TestClient

from .helpers import Response, check, expect, section

if TYPE_CHECKING:
    from pathlib import Path

    from district.invitation import InvitationUse
    from district.json_config import JsonValue
    from district.uri_registry import IssuedUri


@final
class Service(District):
    """List the fixture session without consulting a live backend."""

    @override
    def list_entries(self) -> tuple[SessionEntry, ...]:
        """Return fixture sessions.

        Returns:
            Stored fixture sessions.

        """
        return self.repository.read()


def _issuer(*, home: Path, start: datetime) -> InvitationIssuer:
    """Build an issuer with a live fixture session and fixed clock.

    Args:
        home: Scratch District home.
        start: Fixed issue time.

    Returns:
        Invitation issuer over the canonical URI registry.

    """
    service: Service = Service(repository=SessionRepository(home=home))
    service.repository.add(
        entry=SessionEntry(
            id="45a264",
            command="district 45a264",
            session="district-45a264",
        ),
    )
    return InvitationIssuer(
        registry=UriRegistry(
            commands=DistrictCommands(service=service, home=home),
            home=home,
            clock=lambda: start,
        ),
    )


def test_invitation_uses_expiry_private_properties_and_tunnel_policy(
    tmp_path: Path,
) -> None:
    """Receiver identity stays private while authorization is auditable.

    Args:
        tmp_path: Pytest temporary directory.

    """
    start: datetime = datetime(year=2026, month=10, day=26, tzinfo=UTC)
    ticket: IssuedUri = _issuer(home=tmp_path, start=start).issue(
        request=InvitationRequest(
            session_id="45a264",
            receiver_name="chatgpt_morning",
            receiver_kind="agent",
            ttl_seconds=duration_seconds(value="1h"),
            tunnel=TunnelPolicy(
                access="observe",
                folders=(str(object=tmp_path),),
                write_files=False,
                shell_input=False,
                execute_commands=False,
            ),
        ),
    )
    check(
        condition=len(ticket.id) > len("45a264"),
        reason="id is high entropy",
    )
    check(
        condition="chatgpt_morning" not in ticket.uri,
        reason="receiver name is not codified in the URI",
    )
    expect(actual=ticket.expires_at, expected=start + timedelta(hours=1))
    tunnel: JsonValue = ticket.policies["tunnel"]
    check(condition=isinstance(tunnel, dict), reason="tunnel policy is stored")
    expect(
        actual=ticket.properties["receiverName"],
        expected="chatgpt_morning",
    )
    expect(actual=ticket.properties["receiverKind"], expected="agent")


def test_observe_invitation_rejects_mutating_permissions(
    tmp_path: Path,
) -> None:
    """Observe policy cannot quietly enable filesystem or shell mutation.

    Args:
        tmp_path: Pytest temporary directory.

    """
    with pytest.raises(expected_exception=ValueError, match="cannot mutate"):
        _ = _issuer(
            home=tmp_path,
            start=datetime(year=2026, month=10, day=26, tzinfo=UTC),
        ).issue(
            request=InvitationRequest(
                session_id="45a264",
                receiver_name="chatgpt_morning",
                receiver_kind="agent",
                ttl_seconds=3600,
                tunnel=TunnelPolicy(
                    access="observe",
                    folders=(str(object=tmp_path),),
                    write_files=True,
                    shell_input=False,
                    execute_commands=False,
                ),
            ),
        )


def test_reusable_invitation_numbers_receiver_instances(
    tmp_path: Path,
) -> None:
    """Repeated uses stay active and receive deterministic private suffixes.

    Args:
        tmp_path: Pytest temporary directory.

    """
    issuer: InvitationIssuer = _issuer(
        home=tmp_path,
        start=datetime(year=2026, month=10, day=26, tzinfo=UTC),
    )
    ticket: IssuedUri = issuer.issue(
        request=InvitationRequest(
            session_id="45a264",
            receiver_name="chatgpt_morning",
            receiver_kind="agent",
            ttl_seconds=3600,
            tunnel=TunnelPolicy(
                access="observe",
                folders=(),
                write_files=False,
                shell_input=False,
                execute_commands=False,
            ),
            single_use=False,
        ),
    )
    first: InvitationUse = issuer.redeem(invitation_id=ticket.id)
    second: InvitationUse = issuer.redeem(invitation_id=ticket.id)
    expect(actual=first.receiver, expected="chatgpt_morning_01")
    expect(actual=second.receiver, expected="chatgpt_morning_02")
    expect(actual=second.number, expected=2)


def test_receiver_fingerprint_uses_only_bounded_passive_observations() -> None:
    """Remote audit is deterministic, bounded, and needs no host privilege."""
    first: ReceiverFingerprint = ReceiverFingerprint.from_http(
        peer="198.51.100.7",
        transport="https",
        headers={
            "user-agent": "curl/8.7.1",
            "accept-language": "en-US",
            "authorization": "must-not-be-collected",
        },
    )
    second: ReceiverFingerprint = ReceiverFingerprint.from_http(
        peer="198.51.100.7",
        transport="https",
        headers={"user-agent": "curl/8.7.1", "accept-language": "en-US"},
    )
    expect(actual=first.identifier, expected=second.identifier)
    check(
        condition="authorization" not in first.hints,
        reason="credentials are excluded from the receiver audit",
    )


def test_invitation_redeems_grant_and_enforces_remote_command_policy(
    tmp_path: Path,
) -> None:
    """A bearer grant lists its root but refuses SSH outside the broker.

    Args:
        tmp_path: Pytest temporary directory.

    """
    start: datetime = datetime.now(tz=UTC)
    service: Service = Service(repository=SessionRepository(home=tmp_path))
    service.repository.add(
        entry=SessionEntry(
            id="45a264",
            command="district 45a264",
            session="district-45a264",
        ),
    )
    ticket: IssuedUri = InvitationIssuer(
        registry=UriRegistry(
            commands=DistrictCommands(service=service, home=tmp_path),
            home=tmp_path,
            clock=lambda: start,
        ),
    ).issue(
        request=InvitationRequest(
            session_id="45a264",
            receiver_name="chatgpt_morning",
            receiver_kind="agent",
            ttl_seconds=3600,
            tunnel=TunnelPolicy(
                access="control",
                folders=(str(object=tmp_path),),
                write_files=False,
                shell_input=False,
                execute_commands=True,
            ),
        ),
    )
    marker: Path = tmp_path / "visible.txt"
    marker.write_text(data="visible", encoding="utf-8")
    JsonConfig.save(
        path=state_directory(home=tmp_path) / "authorization.json",
        data={"require_second_factor_for": ["execute_commands"]},
    )
    client: TestClient = TestClient(
        app=WebDashboard(service=service, home=tmp_path).application(),
    )
    with patch(target="district.remote_pairing.RemotePairing._open_window"):
        challenge: Response = client.post(
            url=f"/api/invitations/{ticket.id}/redeem",
            json={},
        )
    expect(actual=challenge.status_code, expected=200)
    pending: dict[str, object] = challenge.json()
    expect(
        actual=section(value=pending["authorization"]).get("secondFactor", ""),
        expected="code",
    )
    check(
        condition=RemotePairing(home=tmp_path).approve(
            request_id=str(object=pending["requestId"]),
            code=str(object=pending["code"]),
        ),
        reason="host approves the observer's six-digit code",
    )
    redeemed: Response = client.post(
        url=f"/api/invitations/{ticket.id}/redeem",
        json={"requestId": pending["requestId"]},
    )
    expect(actual=redeemed.status_code, expected=200)
    grant: dict[str, object] = section(
        value=section(value=redeemed.json()["invitation"])["grant"],
    )
    headers: dict[str, str] = {"Authorization": f"Bearer {grant['token']}"}
    listed: Response = client.post(
        url="/api/tunnel/v1/45a264/command",
        headers=headers,
        json={"arguments": ["ls"], "cwd": str(object=tmp_path)},
    )
    expect(actual=listed.status_code, expected=200)
    check(
        condition="visible.txt" in str(object=listed.json()["stdout"]),
        reason="root listed",
    )
    denied: Response = client.post(
        url="/api/tunnel/v1/45a264/command",
        headers=headers,
        json={
            "arguments": ["ssh", "example.com"],
            "cwd": str(object=tmp_path),
        },
    )
    expect(actual=denied.status_code, expected=403)


def test_invitation_without_second_factor_redeems_directly(
    tmp_path: Path,
) -> None:
    """The bearer invitation is sufficient unless code approval is scoped.

    Args:
        tmp_path: Pytest temporary directory.

    """
    service: Service = Service(repository=SessionRepository(home=tmp_path))
    service.repository.add(
        entry=SessionEntry(
            id="45a264",
            command="district 45a264",
            session="district-45a264",
        ),
    )
    ticket: IssuedUri = InvitationIssuer(
        registry=UriRegistry(
            commands=DistrictCommands(service=service, home=tmp_path),
            home=tmp_path,
            clock=lambda: datetime.now(tz=UTC),
        ),
    ).issue(
        request=InvitationRequest(
            session_id="45a264",
            receiver_name="chatgpt_morning",
            receiver_kind="agent",
            ttl_seconds=3600,
            tunnel=TunnelPolicy(
                access="observe",
                folders=(str(object=tmp_path),),
                write_files=False,
                shell_input=False,
                execute_commands=False,
            ),
        ),
    )
    redeemed: Response = TestClient(
        app=WebDashboard(service=service, home=tmp_path).application(),
    ).post(url=f"/api/invitations/{ticket.id}/redeem", json={})
    expect(actual=redeemed.status_code, expected=200)
    check(
        condition="invitation" in redeemed.json(),
        reason="default invitation redeems without a code challenge",
    )
    expect(
        actual=section(
            value=section(value=redeemed.json()["invitation"])[
                "authorization"
            ],
        )["secondFactor"],
        expected="none",
    )


def test_global_policy_requires_code_for_full_disk() -> None:
    """Host minimums elevate sensitive scopes without weakening requests."""
    policy: AuthorizationPolicy = AuthorizationPolicy(
        require_second_factor_for=("full_disk",),
    )
    expect(
        actual=policy.second_factor(
            tunnel={"folders": ["/"], "writeFiles": False},
        ),
        expected="code",
    )
    expect(
        actual=policy.second_factor(
            tunnel={"folders": ["/safe/project"], "writeFiles": False},
        ),
        expected="none",
    )
