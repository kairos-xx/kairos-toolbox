# Copyright (c) 2026 MultiTunnel contributors.
"""Security counters, fleet enrollment, agent dispatch.

Security counters, fleet enrollment, agent dispatch and startup
regression checks.
"""

from __future__ import annotations

from http import HTTPStatus
from json import dumps
from typing import TYPE_CHECKING, Final, cast

import pytest
from httpx import ASGITransport, AsyncClient, Response
from starlette.testclient import TestClient

from tools.charter.multitunnel.agent import (
    AgentSettings,
    FleetAgent,
    inventory,
    request_local_action,
    resources,
)
from tools.charter.multitunnel.config import Config, read_config
from tools.charter.multitunnel.control import (
    FleetStore,
    create_control,
    digest,
)
from tools.charter.multitunnel.credentials import resolve
from tools.charter.multitunnel.discovery import discover_docker
from tools.charter.multitunnel.health import Probe, probe, probe_service
from tools.charter.multitunnel.operations import OperationsStore, redact
from tools.charter.multitunnel.startup import startup_config, startup_target
from tools.charter.multitunnel.supervisor import RuntimeProcess, process_plan

from .support import config, expect, fake_docker
from .test_supervisor_cli import write_config

if TYPE_CHECKING:
    from pathlib import Path

    from starlette.applications import Starlette

    from .test_gateway import ResponseLike
pytestmark: pytest.MarkDecorator = pytest.mark.anyio


class Constants:
    """Expected observable system quantities.

    Attributes:
        four_requests: Total counted request operations.
        two_probes: Upstream and gateway probe count.
        minimum_definition_bytes: Nonempty native startup definition threshold.
        two_fleet_routes: Number of candidate endpoints.
        invalid_machine_value: Deliberately invalid credential.
        invalid_operator_value: Deliberately short operator credential.
        machine_environment_name: Environment-only credential reference.

    """

    four_requests: Final[int] = 4
    two_probes: Final[int] = 2
    minimum_definition_bytes: Final[int] = 15
    two_fleet_routes: Final[int] = 2
    invalid_machine_value: Final[str] = "x"
    invalid_operator_value: Final[str] = "short"
    machine_environment_name: Final[str] = "MT_MACHINE_TOKEN"


@pytest.fixture
def operations(*, tmp_path: Path) -> OperationsStore:
    """Create a fresh durable records database.

    Args:
        tmp_path: Pytest temporary directory.

    Returns:
        Isolated metrics, audit, and rate-limit store.

    """
    return OperationsStore(path=tmp_path / "store" / "operations.sqlite")


def test_redaction_and_audit(*, operations: OperationsStore) -> None:
    """Hide secrets while keeping structured incidents and counters readable.

    Args:
        operations: Isolated SQLite store fixture.

    """
    sanitized: str = redact(
        value="token=secret1234 password:abc key=value",
        secrets=("value",),
    )
    expect(
        condition="secret1234" not in sanitized
        and "abc" not in sanitized
        and "value" not in sanitized,
        expression="secret values redacted",
    )
    operations.audit(
        action="login",
        service="api",
        actor="user@example.com",
        outcome="ok",
    )
    expect(
        condition=len(operations.recent()) == 1,
        expression="one persisted audit event",
    )
    operations.increment(name="requests")
    operations.increment(name="requests", count=3)
    expect(
        condition=operations.metrics()["requests"] == Constants.four_requests,
        expression="cumulative request counter",
    )
    with pytest.raises(
        expected_exception=ValueError,
        match="increment must be nonnegative",
    ):
        operations.increment(name="requests", count=-1)


def test_rate_limiting(*, operations: OperationsStore) -> None:
    """Isolate rate-limit buckets by client identity and operation.

    Args:
        operations: Isolated SQLite store fixture.

    """
    expect(
        condition=operations.allow(category="login", identity="a", limit=2),
        expression="first attempt",
    )
    expect(
        condition=operations.allow(category="login", identity="a", limit=2),
        expression="second attempt",
    )
    expect(
        condition=not operations.allow(
            category="login",
            identity="a",
            limit=2,
        ),
        expression="third attempt blocked",
    )
    expect(
        condition=operations.allow(category="login", identity="b", limit=2),
        expression="different client",
    )
    expect(
        condition=operations.allow(category="api", identity="a", limit=2),
        expression="different bucket",
    )
    expect(
        condition=operations.allow(
            category="login",
            identity="a",
            limit=2,
            window=0.000001,
        ),
        expression="expired fixed window",
    )


def test_fleet_enrollment_and_queue(*, tmp_path: Path) -> None:
    """Validate bearer storage, rotation, queue delivery and ack ownership.

    Args:
        tmp_path: Pytest temporary directory.

    """
    store: FleetStore = FleetStore(path=tmp_path / "fleet.sqlite")
    with pytest.raises(
        expected_exception=ValueError,
        match="Invalid machine ID",
    ):
        _ = store.enroll(machine="../../invalid")
    token: str = store.enroll(machine="macbook")
    expect(
        condition=store.authenticate(machine="macbook", token=token),
        expression="enrolled credential",
    )
    expect(
        condition=not store.authenticate(
            machine="macbook",
            token=Constants.invalid_machine_value,
        ),
        expression="wrong credential",
    )
    expect(
        condition=token
        not in (tmp_path / "fleet.sqlite")
        .read_bytes()
        .decode(encoding="latin1"),
        expression="no bearer plaintext in SQLite",
    )
    number: int = store.enqueue(
        machine="macbook",
        action="restart",
        service="api",
    )
    expect(
        condition=store.pending(machine="macbook")
        == [{"id": number, "action": "restart", "service": "api"}],
        expression="pending machine command",
    )
    expect(
        condition=not store.acknowledge(
            machine="windows",
            command_id=number,
            outcome="ok",
        ),
        expression="wrong machine cannot ack",
    )
    expect(
        condition=store.acknowledge(
            machine="macbook",
            command_id=number,
            outcome="ok",
        ),
        expression="own command acknowledged",
    )
    expect(
        condition=not store.acknowledge(
            machine="macbook",
            command_id=number,
            outcome="duplicate",
        ),
        expression="ack is single use",
    )
    with pytest.raises(
        expected_exception=ValueError,
        match="Invalid control action",
    ):
        _ = store.enqueue(machine="macbook", action="shell", service="pwd")
    with pytest.raises(expected_exception=ValueError, match="Unknown machine"):
        _ = store.enqueue(machine="absent", action="status")
    store.heartbeat(machine="macbook", inventory='{"services":["api"]}')
    expect(
        condition=store.machines()[0]["name"] == "macbook",
        expression="machine listing",
    )
    rotated: str = store.enroll(machine="macbook")
    expect(
        condition=not store.authenticate(machine="macbook", token=token),
        expression="credential rotation revoked old token",
    )
    expect(
        condition=store.authenticate(machine="macbook", token=rotated),
        expression="new credential works",
    )
    expect(
        condition=digest(token=token) != token,
        expression="stored credential digest",
    )


def test_control_api(*, tmp_path: Path) -> None:
    """Require operator authorization and machine-specific API tokens.

    Args:
        tmp_path: Pytest temporary directory.

    """
    operator: str = "z" * 48
    with pytest.raises(
        expected_exception=ValueError,
        match="Operator token requires",
    ):
        _ = create_control(
            state_dir=tmp_path,
            operator_token=Constants.invalid_operator_value,
        )
    with TestClient(
        app=create_control(state_dir=tmp_path, operator_token=operator),
    ) as client:
        expect(
            condition=client.get(url="/v1/machines").status_code
            == HTTPStatus.UNAUTHORIZED,
            expression="operator required",
        )
        headers: dict[str, str] = {"Authorization": f"Bearer {operator}"}
        enrolled: ResponseLike = client.post(
            url="/v1/enroll",
            headers=headers,
            json={"machine": "macbook"},
        )
        expect(
            condition=enrolled.status_code == HTTPStatus.CREATED,
            expression="machine enrollment",
        )
        token: str = str(
            object=cast(typ="dict[str, str]", val=enrolled.json())["token"],
        )
        expect(
            condition=client.get(
                url="/v1/machines",
                headers=headers,
            ).status_code
            == HTTPStatus.OK,
            expression="machine visibility",
        )
        denied: dict[str, str] = {
            "Authorization": "Bearer wrong",
            "X-MultiTunnel-Machine": "macbook",
        }
        expect(
            condition=client.get(
                url="/v1/agent/commands",
                headers=denied,
            ).status_code
            == HTTPStatus.UNAUTHORIZED,
            expression="machine token enforcement",
        )
        assigned: dict[str, str] = {
            "Authorization": f"Bearer {token}",
            "X-MultiTunnel-Machine": "macbook",
        }
        expect(
            condition=client.post(
                url="/v1/agent/heartbeat",
                headers=assigned,
                json={"services": ["api"]},
            ).status_code
            == HTTPStatus.OK,
            expression="machine heartbeat",
        )
        created: ResponseLike = client.post(
            url="/v1/commands",
            headers=headers,
            json={"machine": "macbook", "action": "reload"},
        )
        expect(
            condition=created.status_code == HTTPStatus.ACCEPTED,
            expression="queued reload",
        )
        command_id: int = cast(typ="dict[str, int]", val=created.json())["id"]
        received: ResponseLike = client.get(
            url="/v1/agent/commands",
            headers=assigned,
        )
        expect(
            condition=command_id
            == int(
                cast(
                    typ="dict[str, list[dict[str, int | str]]]",
                    val=received.json(),
                )["commands"][0]["id"],
            ),
            expression="machine receives its command",
        )
        expect(
            condition=client.post(
                url="/v1/agent/ack",
                headers=assigned,
                json={"id": command_id, "outcome": "accepted"},
            ).status_code
            == HTTPStatus.OK,
            expression="acknowledgement",
        )
        expect(
            condition=cast(
                typ="dict[str, list[str]]",
                val=client.get(
                    url="/v1/agent/commands",
                    headers=assigned,
                ).json(),
            )["commands"]
            == [],
            expression="queue drained",
        )
        expect(
            condition=client.get(url="/v1/events", headers=headers).status_code
            == HTTPStatus.OK,
            expression="audit endpoint",
        )
        expect(
            condition=client.get(
                url="/v1/metrics",
                headers=headers,
            ).status_code
            == HTTPStatus.OK,
            expression="metrics endpoint",
        )
        expect(
            condition=client.get(
                url="/v1/services",
                headers=headers,
            ).status_code
            == HTTPStatus.OK,
            expression="service inventory",
        )
        expect(
            condition=client.post(
                url="/v1/commands",
                headers=headers,
                json={"machine": "macbook", "action": "arbitrary"},
            ).status_code
            == HTTPStatus.BAD_REQUEST,
            expression="reject arbitrary operations",
        )
        expect(
            condition=client.post(
                url="/v1/enroll",
                headers=headers,
                content=b"[1]",
            ).status_code
            == HTTPStatus.BAD_REQUEST,
            expression="reject nonobject JSON",
        )
        expect(
            condition=client.post(
                url="/v1/enroll",
                headers=headers,
                content=b"{" + b"a" * 40000 + b"}",
            ).status_code
            == HTTPStatus.BAD_REQUEST,
            expression="reject oversized control payload",
        )


async def test_agent_one_roundtrip(
    *,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Deliver an authenticated service-restart request.

    Deliver an authenticated restart request to the private supervisor
    inbox.

    Args:
        tmp_path: Temporary configuration root.
        monkeypatch: Pytest environment substitution helper.

    """
    settings: Config = config(tmp_path=tmp_path)
    app: Starlette = create_control(
        state_dir=tmp_path / "control",
        operator_token="a" * 40,
    )
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://fleet.example",
    ) as client:
        response: Response = await client.post(
            url="/v1/enroll",
            headers={"Authorization": f"Bearer {'a' * 40}"},
            json={"machine": "macbook"},
        )
        token: str = str(
            object=cast(typ="dict[str, str]", val=response.json())["token"],
        )
        monkeypatch.setenv(name="MT_MACHINE_TOKEN", value=token)
        agent: FleetAgent = FleetAgent(
            config=settings,
            settings=AgentSettings(
                machine_id="macbook",
                endpoint="https://fleet.example",
                token_reference=Constants.machine_environment_name,
            ),
        )
        expect(
            condition=resources()["os"] != "",
            expression="cross platform host metrics",
        )
        expect(
            condition=bool(inventory(config=settings)["services"]),
            expression="local inventory",
        )
        _ = await client.post(
            url="/v1/commands",
            headers={"Authorization": f"Bearer {'a' * 40}"},
            json={
                "machine": "macbook",
                "action": "restart",
                "service": "dashboard",
            },
        )
        await agent.once(client=client)
        expect(
            condition=len(
                tuple(
                    (settings.state_dir / "requests").glob(pattern="*.json"),
                ),
            )
            == 1,
            expression="supervisor request queued",
        )
        expect(
            condition=not request_local_action(
                config=settings,
                action="shell",
                service="dashboard",
            ),
            expression="remote shell denied",
        )
        expect(
            condition=not request_local_action(
                config=settings,
                action="restart",
                service="unknown",
            ),
            expression="unknown service denied",
        )
        expect(
            condition=request_local_action(
                config=settings,
                action="reload",
                service="",
            ),
            expression="reload allowed",
        )
        expect(
            condition=request_local_action(
                config=settings,
                action="status",
                service="",
            ),
            expression="status allowed",
        )
    with pytest.raises(expected_exception=ValueError, match="HTTPS origin"):
        _ = FleetAgent(
            config=settings,
            settings=AgentSettings(
                machine_id="macbook",
                endpoint="http://insecure",
                token_reference=Constants.machine_environment_name,
            ),
        )


async def test_unreachable_probe(*, tmp_path: Path) -> None:
    """Fail closed when local and public service endpoints are inaccessible.

    Args:
        tmp_path: Temporary configuration root.

    """
    sample: Probe = await probe(
        name="missing",
        url="http://127.0.0.1:1",
        deadline_seconds=0.1,
    )
    expect(
        condition=not sample.healthy and sample.status == 0,
        expression="failure probe",
    )
    result: tuple[Probe, ...] = await probe_service(
        service=config(tmp_path=tmp_path).services[0],
    )
    expect(
        condition=len(result) == Constants.two_probes,
        expression="upstream and gateway probes",
    )


def test_startup_definitions_and_native_discovery(
    *,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Render user startup units and safely read optional Docker discovery.

    Args:
        tmp_path: Temporary configuration root.
        monkeypatch: Pytest patching helper.

    """
    fake_docker(monkeypatch=monkeypatch)
    source: Path = tmp_path / "tunnels.toml"
    for platform in ("Darwin", "Linux", "Windows"):
        generated: bytes = startup_config(
            config_file=source,
            platform=platform,
        )
        expect(
            condition=len(generated) > Constants.minimum_definition_bytes,
            expression="native startup configuration",
        )
        expect(
            condition=bool(
                startup_target(state_dir=tmp_path, platform=platform),
            ),
            expression="native startup target",
        )
    with pytest.raises(
        expected_exception=ValueError,
        match="Unsupported startup platform",
    ):
        _ = startup_config(config_file=source, platform="unknown")
    expect(
        condition=discover_docker(timeout=0.2) == (),
        expression="unavailable Docker yields an empty inventory",
    )
    expect(
        condition=resolve(reference="MISSING_MULTITUNNEL_SECRET_987654") == "",
        expression="absent secret",
    )


def test_fleet_route_selection(*, tmp_path: Path) -> None:
    """Prefer healthy machine endpoints without changing provider-owned DNS.

    Args:
        tmp_path: Isolated fleet database root.

    """
    store: FleetStore = FleetStore(path=tmp_path / "fleet.sqlite")
    _ = store.enroll(machine="backup")
    _ = store.enroll(machine="primary")
    store.heartbeat(
        machine="backup",
        inventory=dumps(
            obj={
                "services": ["api"],
                "urls": ["https://backup.example.com"],
                "ready": [],
            },
        ),
    )
    store.heartbeat(
        machine="primary",
        inventory=dumps(
            obj={
                "services": ["api"],
                "urls": ["https://primary.example.com"],
                "ready": ["api"],
            },
        ),
    )
    candidates: list[dict[str, str | bool]] = store.routes()
    expect(
        condition=len(candidates) == Constants.two_fleet_routes
        and candidates[0]["url"] == "https://primary.example.com",
        expression="healthy primary selected",
    )
    expect(
        condition=candidates[0]["ready"] is True
        and candidates[1]["ready"] is False,
        expression="route health distinctions",
    )


def test_gateway_port_and_fleet_configuration(*, tmp_path: Path) -> None:
    """Ensure a configured agent becomes a managed restartable worker.

    Args:
        tmp_path: Temporary TOML project root.

    """
    path: Path = tmp_path / "tunnels.toml"
    write_config(path=path, state=tmp_path / "private")
    original: str = path.read_text(encoding="utf-8")
    fleet: str = """[fleet]
machine = "macbook"
endpoint = "https://control.example.com"
token_env = "MT_MACHINE_TOKEN"
"""
    _ = path.write_text(data=original + "\n" + fleet, encoding="utf-8")
    settings: Config = read_config(path=path)
    workers: tuple[RuntimeProcess, ...] = process_plan(
        config=settings,
        config_path=path,
    )
    expect(
        condition=any(item.name == "fleet:agent" for item in workers),
        expression="fleet agent supervised",
    )
    _ = path.write_text(
        data=original + '\n[fleet]\nendpoint = "http://insecure.local"\n',
        encoding="utf-8",
    )
    with pytest.raises(expected_exception=ValueError, match=r"\[fleet\]"):
        _ = read_config(path=path)
