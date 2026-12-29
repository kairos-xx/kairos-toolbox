# Copyright (c) 2026 Project contributors.
"""Invitation policy validation and ``--invite`` CLI tests."""

from __future__ import annotations

from datetime import UTC, datetime
from io import StringIO
from json import loads
from typing import TYPE_CHECKING, cast, final, override
from unittest.mock import patch

from district.core import District, SessionRepository
from district.district_commands import DistrictCommands
from district.invitation import (
    InvitationIssuer,
    InvitationRequest,
    TunnelPolicy,
    WebAccessPolicy,
    duration_seconds,
    host_descriptor,
    parser,
    run_cli,
)
from district.models import SessionEntry
from district.remote_client import HostRoute
from district.storage import DistrictDatabase
from district.uri_registry import UriRegistry

from .helpers import check, expect

if TYPE_CHECKING:
    from argparse import Namespace
    from collections.abc import Callable
    from pathlib import Path

    from district.json_config import JsonValue


def _raised(*, action: Callable[[], object]) -> bool:
    """Return whether calling ``action`` raises a validation error.

    Args:
        action: Zero-argument callable under test.

    Returns:
        Whether a ``ValueError`` was raised.

    """
    try:
        _ = action()
    except ValueError:
        return True
    return False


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


def _service(*, home: Path) -> Service:
    """Build a service carrying one fixture session.

    Args:
        home: Scratch District home.

    Returns:
        Service with session ``45a264``.

    """
    service: Service = Service(repository=SessionRepository(home=home))
    service.repository.add(
        entry=SessionEntry(
            id="45a264",
            command="district 45a264",
            session="district-45a264",
        ),
    )
    return service


def _tunnel(**kwargs: object) -> TunnelPolicy:
    """Build a baseline tunnel policy with overrides.

    Args:
        kwargs: Field overrides.

    Returns:
        The tunnel policy.

    """
    base: dict[str, object] = {
        "access": "observe",
        "folders": (),
        "write_files": False,
        "shell_input": False,
        "execute_commands": False,
    }
    base.update(kwargs)
    return TunnelPolicy(
        access=str(object=base["access"]),
        folders=cast_folders(value=base["folders"]),
        write_files=bool(base["write_files"]),
        shell_input=bool(base["shell_input"]),
        execute_commands=bool(base["execute_commands"]),
        network_access=bool(base.get("network_access", False)),
        elevation=bool(base.get("elevation", False)),
        device_access=bool(base.get("device_access", False)),
    )


def cast_folders(value: object) -> tuple[str, ...]:
    """Narrow a folders value to a string tuple.

    Args:
        value: Raw folders value.

    Returns:
        The folders as a tuple of paths.

    """
    return (
        tuple(
            item
            for item in cast(typ="tuple[object, ...]", val=value)
            if isinstance(item, str)
        )
        if isinstance(value, tuple)
        else ()
    )


def test_tunnel_policy_rejects_bad_access_and_unsafe_folders(
    tmp_path: Path,
) -> None:
    """Access, relative roots and device folders fail closed.

    Args:
        tmp_path: Scratch directory.

    """
    check(
        condition=_raised(action=lambda: _tunnel(access="read").as_policy()),
        reason="unknown access classes are rejected",
    )
    check(
        condition=_raised(
            action=lambda: _tunnel(
                access="observe",
                write_files=True,
            ).as_policy(),
        ),
        reason="observe cannot mutate",
    )
    check(
        condition=_raised(
            action=lambda: _tunnel(folders=("relative/dir",)).as_policy(),
        ),
        reason="relative folders are rejected",
    )
    check(
        condition=_raised(
            action=lambda: _tunnel(folders=("/dev/null",)).as_policy(),
        ),
        reason="device folders need explicit access",
    )
    policy: dict[str, JsonValue] = _tunnel(
        access="control",
        folders=(str(object=tmp_path), "/dev/null"),
        execute_commands=True,
        device_access=True,
        network_access=True,
        elevation=True,
    ).as_policy()
    expect(actual=policy["access"], expected="control")
    check(
        condition=policy["deviceAccess"] is True,
        reason="device access is recorded",
    )


def test_web_policy_validates_modes_and_shared_ids() -> None:
    """Bad modes and malformed shared ids are rejected."""
    check(
        condition=_raised(
            action=lambda: WebAccessPolicy(mode="everything").as_policy(
                primary_session="45a264",
            ),
        ),
        reason="unknown modes are rejected",
    )
    check(
        condition=_raised(
            action=lambda: WebAccessPolicy(
                additional_sessions=("bad id!",),
            ).as_policy(primary_session="45a264"),
        ),
        reason="malformed shared ids are rejected",
    )
    full: dict[str, JsonValue] = WebAccessPolicy(
        mode="full",
        additional_sessions=("other", "45a264"),
    ).as_policy(primary_session="45a264")
    sessions: object = full["sessions"]
    expect(actual=sessions, expected=["45a264", "other"])
    surfaces: object = full["surfaces"]
    check(
        condition="activity" in cast_surfaces(value=surfaces),
        reason="full mode adds dashboard and activity",
    )


def cast_surfaces(value: object) -> tuple[str, ...]:
    """Narrow a surfaces value to a tuple for membership checks.

    Args:
        value: Raw surfaces value.

    Returns:
        The surfaces as a tuple.

    """
    return (
        tuple(
            item
            for item in cast(typ="list[object]", val=value)
            if isinstance(item, str)
        )
        if isinstance(value, list)
        else ()
    )


def test_duration_and_descriptor_and_parser_contracts() -> None:
    """Durations parse, descriptors round-trip, the parser defaults."""
    check(
        condition=_raised(action=lambda: duration_seconds(value="1w")),
        reason="unknown units are rejected",
    )
    check(
        condition=_raised(action=lambda: duration_seconds(value="0h")),
        reason="durations must be positive",
    )
    expect(actual=duration_seconds(value="2d"), expected=172800)
    token: str = host_descriptor(
        address="127.0.0.1",
        port=8080,
        invitation="inv-1",
        scheme="http",
    )
    route: HostRoute = HostRoute.decode(token=token)
    expect(actual=route.base_url, expected="http://127.0.0.1:8080")
    expect(actual=route.invitation, expected="inv-1")
    options: Namespace = parser().parse_args(args=("s1", "--name", "receiver"))
    expect(actual=options.kind, expected="agent")
    expect(actual=options.duration, expected="1h")
    expect(actual=options.access, expected="observe")
    expect(actual=options.web_mode, expected="lite")


def test_invitation_rejects_bad_receiver_labels(tmp_path: Path) -> None:
    """Receiver names and kinds must be bounded portable labels.

    Args:
        tmp_path: Scratch District home.

    """
    service: Service = _service(home=tmp_path)
    issuer: InvitationIssuer = InvitationIssuer(
        registry=UriRegistry(
            commands=DistrictCommands(service=service, home=tmp_path),
            home=tmp_path,
            clock=lambda: datetime.now(tz=UTC),
        ),
    )
    check(
        condition=_raised(
            action=lambda: issuer.issue(
                request=InvitationRequest(
                    session_id="45a264",
                    receiver_name="bad name!",
                    receiver_kind="agent",
                    ttl_seconds=60,
                    tunnel=_tunnel(),
                ),
            ),
        ),
        reason="unsafe receiver names are rejected",
    )


def test_run_cli_prints_invitations_and_reports_errors(tmp_path: Path) -> None:
    """Text and JSON output carry links; failures return status 2.

    Args:
        tmp_path: Scratch District home.

    """
    service: Service = _service(home=tmp_path)
    stamp: str = "tok"
    DistrictDatabase(home=tmp_path).set_web_server(
        pid=123,
        started_token=stamp,
        host="192.0.2.9",
        port=8080,
        url="http://192.0.2.9:8080/",
    )
    stream: StringIO = StringIO()
    with patch(target="district.invitation.stdout", new=stream):
        status: int = run_cli(
            arguments=("45a264", "--name", "receiver", "--json"),
            home=tmp_path,
            service=service,
            clock=lambda: datetime(year=2026, month=10, day=26, tzinfo=UTC),
        )
    expect(actual=status, expected=0)
    document: dict[str, object] = loads(s=stream.getvalue())
    check(
        condition=str(object=document.get("shellUri", "")).startswith(
            "district://session/v1/45a264",
        ),
        reason="the JSON names a shell URI",
    )
    check(
        condition="host=dlh1." in str(object=document.get("shellUri")),
        reason="the shell URI carries the host descriptor",
    )
    stream = StringIO()
    with patch(target="district.invitation.stdout", new=stream):
        second: int = run_cli(
            arguments=("45a264", "--name", "receiver"),
            home=tmp_path,
            service=service,
        )
    expect(actual=second, expected=0)
    output: str = stream.getvalue()
    check(
        condition="Invitation " in output and "Shell URI:" in output,
        reason="the text output includes shell links",
    )
    err_stream: StringIO = StringIO()
    with patch(target="district.invitation.stderr", new=err_stream):
        failed: int = run_cli(
            arguments=("45a264", "--name", "receiver", "--for", "1w"),
            home=tmp_path,
            service=service,
        )
    expect(actual=failed, expected=2)
    check(
        condition="district --invite:" in err_stream.getvalue(),
        reason="errors are reported on stderr",
    )
