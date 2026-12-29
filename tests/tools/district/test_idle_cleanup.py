# Copyright (c) 2026 Project contributors.
"""Test unattended cleanup, presence leases, and canonical read URLs."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final, cast

from district.core import District, SessionRepository
from district.idle_policy import IdlePolicy
from district.idle_reaper import IdleReaper
from district.models import SessionEntry
from district.monitoring import SessionSnapshot
from district.storage import DistrictDatabase
from district.web import WebDashboard
from fastapi.testclient import TestClient

from .helpers import Response, check, expect, section

if TYPE_CHECKING:
    from pathlib import Path
response_ok: Final[int] = 200
default_hours: Final[float] = 12.0
override_hours: Final[float] = 2.0
sample_interval: Final[int] = 2_000
temporary_redirect: Final[int] = 307
observer_token: Final[str] = "view" + "er"


class KillRecorder:
    """Minimal lifecycle service recording canonical kill requests."""

    def __init__(self) -> None:
        """Initialize empty requests."""
        self.killed: list[str] = []

    def kill(self, *, session_id: str) -> None:
        """Record one public District id.

        Args:
            session_id: Public District session identifier.

        """
        self.killed.append(session_id)


def _entry(*, now: datetime) -> SessionEntry:
    """Return one long-idle process-only session.

    Args:
        now: Reference instant the stale timestamps derive from.

    Returns:
        Session entry idle for thirteen hours.

    """
    old: str = (now - timedelta(hours=13)).isoformat()
    return SessionEntry(
        id="abc123",
        command="district abc123",
        session="district-abc123",
        created_at=old,
        last_activity_at=old,
        uuid="session-uuid",
        backend="hook",
        reconnectable=False,
    )


def _snapshot() -> SessionSnapshot:
    """Return one quiet session observation.

    Returns:
        Snapshot of an idle session with no attached clients.

    """
    return SessionSnapshot(
        id="abc123",
        state="IDLE",
        clients=0,
        current_command="",
        output="",
        age_seconds=46_800,
        reconnectable=False,
    )


def test_idle_reaper_waits_for_observers_then_uses_district_kill(
    tmp_path: Path,
) -> None:
    """A live viewer prevents cleanup; releasing it permits cleanup.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    now: datetime = datetime(year=2026, month=10, day=26, hour=12, tzinfo=UTC)
    database: DistrictDatabase = DistrictDatabase(home=tmp_path)
    database.observer_seen(
        token=observer_token,
        session_id="abc123",
        kind="web",
        seen_at=now,
    )
    recorder: KillRecorder = KillRecorder()
    current: list[datetime] = [now]
    reaper: IdleReaper = IdleReaper(
        service=cast(typ="District", val=recorder),
        database=database,
        policy=IdlePolicy(timeout_hours=12.0),
        clock=lambda: current[0],
    )
    check(
        condition=not reaper.inspect(
            entry=_entry(now=now),
            snapshot=_snapshot(),
        ),
        reason="observer keeps district alive",
    )
    expect(actual=recorder.killed, expected=[])
    database.observer_left(token=observer_token)
    current[0] = now + timedelta(hours=13)
    check(
        condition=reaper.inspect(entry=_entry(now=now), snapshot=_snapshot()),
        reason="unattended idle district is reaped",
    )
    expect(actual=recorder.killed, expected=["abc123"])


def test_idle_policy_defaults_and_project_override(tmp_path: Path) -> None:
    """Cleanup is enabled for twelve hours unless a project overrides it.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    project: Path = tmp_path / "project"
    project.mkdir()
    default: IdlePolicy = IdlePolicy.load(home=tmp_path, cwd=project)
    check(condition=default.enabled, reason="cleanup defaults on")
    expect(actual=default.timeout_hours, expected=default_hours)
    _ = (project / "pyproject.toml").write_text(
        data=(
            "[tool.district.lifecycle]\nenabled = false\ntimeout_hours = 2\n"
        ),
        encoding="utf-8",
    )
    overridden: IdlePolicy = IdlePolicy.load(home=tmp_path, cwd=project)
    check(condition=not overridden.enabled, reason="project can disable")
    expect(actual=overridden.timeout_hours, expected=override_hours)


def test_canonical_get_routes_return_json_without_redirect(
    tmp_path: Path,
) -> None:
    """Canonical GET addresses share JSON representations.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    service: District = District(repository=SessionRepository(home=tmp_path))
    service.repository.replace(
        entries=(
            SessionEntry(
                id="abc123",
                command="district abc123",
                session="district-abc123",
                uuid="session-uuid",
                backend="hook",
                reconnectable=False,
            ),
        ),
    )
    client: TestClient = TestClient(
        app=WebDashboard(service=service, home=tmp_path).application(),
    )
    session: Response = client.get(url="/district/session/v1/abc123?json")
    expect(actual=session.status_code, expected=response_ok)
    session_body: dict[str, object] = session.json()
    session_value: dict[str, object] = section(value=session_body["session"])
    expect(actual=session_value["id"], expected="abc123")
    history: Response = client.get(
        url="/district/session/v1/abc123/history?json",
    )
    expect(actual=history.status_code, expected=response_ok)
    history_body: dict[str, object] = history.json()
    expect(actual=history_body["commands"], expected=[])
    metrics: Response = client.get(
        url="/district/session/v1/abc123/metrics?json&view=capabilities",
    )
    expect(actual=metrics.status_code, expected=response_ok)
    metrics_body: dict[str, object] = metrics.json()
    metrics_data: dict[str, object] = section(value=metrics_body["data"])
    expect(actual=metrics_data["intervalMs"], expected=sample_interval)


def test_canonical_navigation_preserves_time_and_receiver_shell(
    tmp_path: Path,
) -> None:
    """HTML routes preserve spans and hand shell opening to the receiver.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    service: District = District(repository=SessionRepository(home=tmp_path))
    service.repository.replace(entries=(_entry(now=datetime.now(tz=UTC)),))
    client: TestClient = TestClient(
        app=WebDashboard(service=service, home=tmp_path).application(),
    )
    metrics: Response = client.get(
        url="/district/session/v1/abc123/metrics?from=1000&to=5000",
        follow_redirects=False,
    )
    expect(actual=metrics.status_code, expected=temporary_redirect)
    expect(
        actual=metrics.headers["location"],
        expected="/activity?session=abc123&from=1000&to=5000",
    )
    shell: Response = client.get(
        url="/district/session/v1/abc123/history?shell",
        follow_redirects=False,
    )
    expect(actual=shell.status_code, expected=temporary_redirect)
    expect(
        actual=shell.headers["location"],
        expected="district://session/v1/abc123/history?shell=",
    )
    representation: Response = client.get(
        url="/district/session/v1/abc123?shell&json",
    )
    expect(actual=representation.status_code, expected=response_ok)
    body: dict[str, object] = representation.json()
    expect(actual=body["uri"], expected="district://session/v1/abc123?shell=")
    bootstrap: Response = client.get(
        url="/district/session/v1/abc123?shell",
        headers={"User-Agent": "curl/8.7.1"},
    )
    expect(actual=bootstrap.status_code, expected=response_ok)
    expect(
        actual=bootstrap.headers["content-type"],
        expected="application/x-sh",
    )
    check(
        condition="exec district abc123" in bootstrap.text,
        reason="curl receives the receiver-side shell bootstrap",
    )
    check(
        condition="district-lite.pyz" in bootstrap.text,
        reason="bootstrap has a stable dependency-free fallback",
    )
    check(
        condition="SHA256SUMS.txt" in bootstrap.text,
        reason="bootstrap verifies the fallback release",
    )
    hosted: Response = client.get(
        url="/district/session/v1/abc123?shell&host=dlh1.example",
        headers={"User-Agent": "curl/8.7.1"},
    )
    check(
        condition="abc123 --host dlh1.example --connect" in hosted.text,
        reason="curl preserves the future tunnel descriptor",
    )
