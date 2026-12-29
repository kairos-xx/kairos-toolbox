# Copyright (c) 2026 MultiTunnel contributors.
"""Extended CLI, native startup, discovery, credentials.

Extended CLI, native startup, discovery, credentials and
live-reload tests.
"""

from __future__ import annotations

from asyncio import Task, gather
from dataclasses import replace
from ipaddress import IPv4Address
from subprocess import CompletedProcess
from textwrap import dedent
from types import ModuleType
from typing import TYPE_CHECKING, Final, TypedDict, Unpack

import pytest
from httpx import ASGITransport, AsyncClient

from tools.charter.multitunnel import cli as cli_module
from tools.charter.multitunnel import credentials as cred_module
from tools.charter.multitunnel import discovery as discovery_module
from tools.charter.multitunnel import startup as startup_module
from tools.charter.multitunnel.agent import AgentSettings, FleetAgent
from tools.charter.multitunnel.cli import Invocation
from tools.charter.multitunnel.config import Config, read_config
from tools.charter.multitunnel.control import create_control
from tools.charter.multitunnel.supervisor import RuntimeProcess, Supervisor

from .support import config, expect, fake_docker
from .support import service as factory
from .test_supervisor_cli import write_config

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from tools.charter.multitunnel.credentials import CredentialBackend
pytestmark: pytest.MarkDecorator = pytest.mark.anyio


class Constants:
    """Observed integration boundaries and expected inventory counts.

    Attributes:
        discovered: Number of fake Docker containers.
        minimum_gateway_port: Lowest generated port.
        maximum_gateway_port: Highest generated port.
        missing_environment_name: Unset machine credential reference.

    """

    discovered: Final[int] = 2
    minimum_gateway_port: Final[int] = 24000
    maximum_gateway_port: Final[int] = 43999
    missing_environment_name: Final[str] = "MT_MISSING_CREDENTIAL"


class RunOptions(TypedDict):
    """Typed invocation for a validated native executable.

    Attributes:
        args: Native process argv.
        timeout: Maximum native process runtime.

    """

    args: Sequence[str]
    timeout: float


class FakeKeyring:
    """Minimal in-memory OS keyring for credential integration tests."""

    def __init__(self) -> None:
        """Start with no credentials."""
        self.data: dict[str, str] = {}

    def get_password(self, service_name: str, username: str) -> str | None:
        """Fetch an isolated fake keyring credential.

        Args:
            service_name: Keyring service identifier.
            username: Secret name.

        Returns:
            Stored credential when present.

        """
        return self.data.get(f"{service_name}:{username}")

    def set_password(
        self,
        service_name: str,
        username: str,
        password: str,
    ) -> None:
        """Persist a fake secret.

        Args:
            service_name: Credential service identifier.
            username: Secret name.
            password: Opaque stored value.

        """
        self.data[f"{service_name}:{username}"] = password

    def delete_password(self, service_name: str, username: str) -> None:
        """Remove a fake secret.

        Args:
            service_name: Credential service identifier.
            username: Secret name.

        """
        _ = self.data.pop(f"{service_name}:{username}", None)


def test_os_keyring_workflow(*, monkeypatch: pytest.MonkeyPatch) -> None:
    """Never reveal keyring secrets while supporting create, read and delete.

    Args:
        monkeypatch: Pytest dependency substitution helper.

    """
    fake: FakeKeyring = FakeKeyring()
    original_backend: Callable[[], CredentialBackend] = cred_module.backend
    monkeypatch.setattr(target=cred_module, name="backend", value=lambda: fake)

    def fake_password(*, prompt: str) -> str:
        """Return a constant un-echoed test secret.

        Args:
            prompt: Prompt that must be supplied by the caller.

        Returns:
            Fake secret for keyring testing.

        """
        expect(
            condition="api" in prompt,
            expression="secret prompt mentions credential",
        )
        return "top-secret-value"

    monkeypatch.setattr(
        target=cred_module,
        name="getpass",
        value=fake_password,
    )
    cred_module.set_secret(name="api")
    expect(
        condition=cred_module.resolve(reference="keyring:api")
        == "top-secret-value",
        expression="OS keyring retrieved",
    )
    cred_module.delete_secret(name="api")
    expect(
        condition=cred_module.resolve(reference="keyring:api") == "",
        expression="OS keyring deleted",
    )
    module: ModuleType = ModuleType(name="fake_keyring")
    module.__dict__["get_keyring"] = lambda: fake
    module.__dict__["get_password"] = fake.get_password
    module.__dict__["set_password"] = fake.set_password
    module.__dict__["delete_password"] = fake.delete_password

    def fake_import(name: str) -> ModuleType:
        """Return a fake importable native credential provider.

        Args:
            name: Module import name.

        Returns:
            Fake keyring API module.

        """
        expect(condition=name == "keyring", expression="native keyring import")
        return module

    monkeypatch.setattr(
        target=cred_module,
        name="backend",
        value=original_backend,
    )
    monkeypatch.setattr(
        target=cred_module,
        name="import_module",
        value=fake_import,
    )
    expect(
        condition=cred_module.backend().get_password("multitunnel", "api")
        is None,
        expression="loaded keyring backend",
    )


def test_discovery_variants(*, monkeypatch: pytest.MonkeyPatch) -> None:
    """Safely parse Docker JSON records.

    Safely parse Docker JSON records and reject malformed or failed
    commands.

    Args:
        monkeypatch: Pytest dependency substitution helper.

    """
    output: str = dedent(
        text="""\
    not-json
    {"Names":"api","Image":"python:3.13","Ports":"80/tcp","State":"running"}
    {"Names":"db"}""",
    )

    def fake_run(**kwargs: Unpack[RunOptions]) -> CompletedProcess[str]:
        """Return a deterministic Docker CLI result.

        Args:
            **kwargs: Strict options and Docker argv.

        Returns:
            Simulated running containers.

        """
        expect(
            condition=kwargs["timeout"] > 0 and bool(kwargs["args"]),
            expression="safe Docker argv options",
        )
        return CompletedProcess(
            args=kwargs["args"],
            returncode=0,
            stdout=output,
            stderr="",
        )

    monkeypatch.setattr(
        target=discovery_module,
        name="run_native",
        value=fake_run,
    )
    expect(
        condition=len(discovery_module.discover_docker())
        == Constants.discovered,
        expression="two valid container snapshots",
    )

    def failed_run(**kwargs: Unpack[RunOptions]) -> CompletedProcess[str]:
        """Simulate Docker not running.

        Args:
            **kwargs: Strict options and Docker argv.

        Returns:
            Nonzero Docker command result.

        """
        expect(
            condition=kwargs["timeout"] > 0 and bool(kwargs["args"]),
            expression="bounded Docker failure",
        )
        return CompletedProcess(
            args=kwargs["args"],
            returncode=1,
            stdout="",
            stderr="not running",
        )

    monkeypatch.setattr(
        target=discovery_module,
        name="run_native",
        value=failed_run,
    )
    expect(
        condition=discovery_module.discover_docker() == (),
        expression="failed Docker safely ignored",
    )


def test_native_startup_management(
    *,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Execute user-scoped startup installers.

    Execute user-scoped startup installers without touching real OS
    services.

    Args:
        tmp_path: Isolated configuration path.
        monkeypatch: Test substitution helper.

    """
    invocation: list[tuple[str, ...]] = []

    def fake_run(**kwargs: Unpack[RunOptions]) -> CompletedProcess[str]:
        """Record native service operations without invoking the host.

        Args:
            **kwargs: Strict native service-manager invocation.

        Returns:
            Successful native operation.

        """
        expect(
            condition=kwargs["timeout"] > 0 and bool(kwargs["args"]),
            expression="safe native startup command",
        )
        invocation.append(tuple(kwargs["args"]))
        return CompletedProcess(
            args=kwargs["args"],
            returncode=0,
            stdout="",
            stderr="",
        )

    monkeypatch.setattr(
        target=startup_module,
        name="run_native",
        value=fake_run,
    )

    def stub_target(*, state_dir: Path, platform: str | None = None) -> Path:
        """Return an isolated startup target path.

        Args:
            state_dir: Supplied state directory.
            platform: Requested operating system.

        Returns:
            Temporary native unit path.

        """
        expect(
            condition=state_dir == tmp_path and platform is not None,
            expression="native startup target",
        )
        return tmp_path / "startup.unit"

    monkeypatch.setattr(
        target=startup_module,
        name="startup_target",
        value=stub_target,
    )
    monkeypatch.setattr(
        target=startup_module,
        name="_user_id",
        value=lambda: 1000,
    )
    for operating_system in ("Linux", "Darwin", "Windows"):
        monkeypatch.setattr(
            target=startup_module,
            name="system",
            value=lambda operating_system=operating_system: operating_system,
        )
        _ = startup_module.manage_startup(
            state_dir=tmp_path,
            config_file=tmp_path / "config.toml",
            install=True,
        )
        expect(
            condition=len(invocation) >= 1,
            expression="install invoked host manager",
        )
        _ = startup_module.manage_startup(
            state_dir=tmp_path,
            config_file=tmp_path / "config.toml",
            install=False,
        )
    expect(
        condition=any(item[0] == "systemctl" for item in invocation),
        expression="systemd",
    )
    expect(
        condition=any(item[0] == "launchctl" for item in invocation),
        expression="launchd",
    )
    expect(
        condition=any(item[0] == "schtasks" for item in invocation),
        expression="Windows scheduler supported",
    )


def test_cli_new_commands(
    *,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Check new CLI dispatches, safe fleet binding and local control requests.

    Args:
        tmp_path: Isolated runtime state.
        monkeypatch: Provider/credential substitution helper.

    """
    fake_docker(monkeypatch=monkeypatch)
    settings: Config = config(tmp_path=tmp_path)
    call: Invocation = Invocation(
        action="metrics",
        config=settings,
        config_path=tmp_path / "tunnels.toml",
        apply=False,
        selected=None,
        provider=None,
    )
    for action in (
        "validate",
        "plan",
        "status",
        "metrics",
        "audit",
        "discover",
        "health",
        "reload",
    ):
        expect(
            condition=cli_module.dispatch(call=replace(call, action=action))
            == 0,
            expression=f"CLI {action} command",
        )
    expect(
        condition=cli_module.dispatch(
            call=replace(call, action="startup-install"),
        )
        == 1,
        expression="startup requires --apply",
    )
    expect(
        condition=cli_module.dispatch(
            call=replace(
                call,
                action="fleet-serve",
                host=str(object=IPv4Address(address=0)),
            ),
        )
        == 1,
        expression="cleartext fleet binding denied",
    )
    expect(
        condition=cli_module.dispatch(call=replace(call, action="fleet-agent"))
        == 1,
        expression="agent requires enrollment",
    )
    expect(
        condition=cli_module.dispatch(call=replace(call, action="restart"))
        == 1,
        expression="restart requires a service",
    )
    expect(
        condition=cli_module.dispatch(call=replace(call, action="secret-set"))
        == 1,
        expression="secret-set requires name",
    )
    expect(
        condition=cli_module.dispatch(
            call=replace(call, action="secret-delete"),
        )
        == 1,
        expression="secret-delete requires name",
    )
    expect(
        condition=cli_module.dispatch(call=replace(call, action="unknown"))
        == 1,
        expression="invalid action denied",
    )

    def fake_startup(
        *,
        state_dir: Path,
        config_file: Path,
        install: bool,
    ) -> Path:
        """Return a private service-manager target.

        Args:
            state_dir: Local state location.
            config_file: TOML settings.
            install: Requested mutation.

        Returns:
            Stub installed unit.

        """
        expect(
            condition=config_file.name == "tunnels.toml"
            and ("install" if install else "remove") in {"install", "remove"},
            expression="CLI startup arguments",
        )
        return state_dir / "startup.unit"

    monkeypatch.setattr(
        target=cli_module,
        name="manage_startup",
        value=fake_startup,
    )
    expect(
        condition=cli_module.dispatch(
            call=replace(call, action="startup-install", apply=True),
        )
        == 0,
        expression="startup installed",
    )
    expect(
        condition=cli_module.dispatch(
            call=replace(call, action="startup-remove", apply=True),
        )
        == 0,
        expression="startup removed",
    )
    expect(
        condition=cli_module.dispatch(
            call=replace(call, action="restart", selected="dashboard"),
        )
        == 0,
        expression="service restart queued",
    )


def test_dynamic_port_allocation(*, tmp_path: Path) -> None:
    """Auto-select a deterministic loopback gateway port when omitted.

    Args:
        tmp_path: Disposable project root.

    """
    document: Path = tmp_path / "tunnels.toml"
    write_config(path=document, state=tmp_path / "private")
    data: str = document.read_text(encoding="utf-8")
    _ = document.write_text(
        data=data.replace("gateway_port = 8100\n", ""),
        encoding="utf-8",
    )
    first: Config = read_config(path=document)
    second: Config = read_config(path=document)
    expect(
        condition=Constants.minimum_gateway_port
        <= first.services[0].gateway_port
        <= Constants.maximum_gateway_port,
        expression="dynamic port in private range",
    )
    expect(
        condition=first.services[0].gateway_port
        == second.services[0].gateway_port,
        expression="dynamic allocation stable",
    )


async def test_agent_missing_token_and_supervisor_reconcile(
    *,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject missing credentials and exercise supervisor hot reload.

    Reject missing credentials and exercise supervisor hot reload
    without native tunnels.

    Args:
        tmp_path: Disposable service state root.
        monkeypatch: Stub external worker processes.

    """
    settings: Config = config(tmp_path=tmp_path)
    monkeypatch.delenv(name="MT_MISSING_CREDENTIAL", raising=False)
    agent: FleetAgent = FleetAgent(
        config=settings,
        settings=AgentSettings(
            machine_id="macbook",
            endpoint="https://fleet.example",
            token_reference=Constants.missing_environment_name,
        ),
    )
    async with AsyncClient(
        transport=ASGITransport(
            app=create_control(
                state_dir=tmp_path / "fleet",
                operator_token="b" * 40,
            ),
        ),
        base_url="https://fleet.example",
    ) as client:
        with pytest.raises(expected_exception=RuntimeError):
            await agent.once(client=client)
    supervisor: Supervisor = Supervisor(
        config=settings,
        path=tmp_path / "config.toml",
    )

    async def stub_worker(self: Supervisor, *, worker: RuntimeProcess) -> None:
        """Wait for shutdown instead of launching ngrok.

        Args:
            self: Supervisor instance.
            worker: Worker identification, unused in isolated test.

        """
        expect(condition=bool(worker.name), expression="named worker")
        _ = await self.stop_event.wait()

    monkeypatch.setattr(target=Supervisor, name="worker", value=stub_worker)
    tasks: dict[str, Task[None]] = {}
    await supervisor.reconcile(config=settings, active=tasks)
    expect(condition=not tasks, expression="unchanged workers preserved")
    modified: Config = replace(
        settings,
        services=(factory(name="new", policy="public"),),
    )
    await supervisor.reconcile(config=modified, active=tasks)
    expect(condition=bool(tasks), expression="changed workers scheduled")
    supervisor.stop_event.set()
    _ = await gather(*tasks.values(), return_exceptions=True)
