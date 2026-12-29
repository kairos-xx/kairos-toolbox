# Copyright (c) 2026 MultiTunnel contributors.
"""Async process supervisor.

Async process supervisor, lifecycle status, and complete CLI command
tests.
"""

from __future__ import annotations

from asyncio import Event as asyncio_Event
from asyncio import Task as asyncio_Task
from asyncio import create_task as asyncio_create_task
from asyncio import sleep as asyncio_sleep
from asyncio import wait_for as asyncio_wait_for
from json import dumps as json_dumps
from runpy import run_module as runpy_run_module
from subprocess import CompletedProcess
from sys import executable as sys_executable
from typing import TYPE_CHECKING, TypedDict, Unpack

import pytest

from tools.charter.multitunnel import cli as cli_module
from tools.charter.multitunnel import gateway_runner as runner_module
from tools.charter.multitunnel import supervisor as module
from tools.charter.multitunnel.auth import Principal, SessionStore
from tools.charter.multitunnel.supervisor import (
    RuntimeProcess,
    Supervisor,
    process_plan,
    status,
)

from .support import Constants, config, expect, service

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from starlette.applications import Starlette

    from tools.charter.multitunnel.config import Config, Service
pytestmark: pytest.MarkDecorator = pytest.mark.anyio


class ConfigWriteOptions(TypedDict, total=False):
    """Typed extra TOML fields for test setup.

    Attributes:
        provider: Tunnel provider.
        hostname: Public DNS name.
        policy: Access mode.
        extra: Additional validated service fields.

    """

    provider: str
    hostname: str
    policy: str
    extra: str


def write_config(
    *,
    path: Path,
    state: Path,
    **options: Unpack[ConfigWriteOptions],
) -> None:
    """Write an isolated TOML file used by CLI tests.

    Args:
        path: Destination TOML file.
        state: Session-state directory.
        **options: Optional provider, domain, policy and TOML fields.

    """
    _ = path.write_text(
        data="\n".join(
            (
                "[manager]",
                f'state_dir = "{state}"',
                "[identity.github]",
                "[services.api]",
                f'provider = "{options.get("provider", "ngrok")}"',
                f'hostname = "{options.get("hostname", "api.example.com")}"',
                "port = 8000",
                "gateway_port = 8100",
                f'policy = "{options.get("policy", "public")}"',
                options.get("extra", ""),
                "",
            ),
        ),
        encoding="utf-8",
    )


def test_process_plan_and_snapshot(*, tmp_path: Path) -> None:
    """A service creates its own gateway plus one managed tunnel process.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    current: dict[
        str,
        str | float | dict[str, int] | list[dict[str, str | int]],
    ]
    settings: Config = config(tmp_path=tmp_path)
    workers: tuple[RuntimeProcess, ...] = process_plan(
        config=settings,
        config_path=tmp_path / "config.toml",
    )
    expect(
        condition=(len(workers) == Constants.expected_two),
        expression="len(workers) == 2",
    )
    expect(
        condition=(workers[0].name == "gateway:dashboard"),
        expression='workers[0].name == "gateway:dashboard"',
    )
    expect(
        condition=(
            workers[0].command[1:3]
            == ("-m", "tools.charter.multitunnel.gateway_runner")
        ),
        expression=(
            'workers[0].command[1:3] == ("-m", '
            '"tools.charter.multitunnel.gateway_ru...'
        ),
    )
    expect(
        condition=(
            status(state_dir=settings.state_dir) == {"status": "not_started"}
        ),
        expression=(
            'status(state_dir=settings.state_dir) == {"status": "not_s...'
        ),
    )
    supervisor: Supervisor = Supervisor(
        config=settings,
        path=tmp_path / "config.toml",
    )
    settings.state_dir.mkdir(mode=0o700, parents=True)
    supervisor.running["gateway:dashboard"] = 1234
    supervisor.restarts["gateway:dashboard"] = 3
    supervisor.write_status()
    current = status(state_dir=settings.state_dir)
    expect(
        condition=('"gateway:dashboard": 1234' in json_dumps(obj=current)),
        expression="'\"gateway:dashboard\": 1234' in json_dumps(current)",
    )
    expect(
        condition=(
            "https://example.ngrok-free.dev" in json_dumps(obj=current)
        ),
        expression='"https://example.ngrok-free.dev" in json_dumps(current)',
    )
    expect(
        condition=(
            (settings.state_dir / "status.json").stat().st_mode & 0o777
            == Constants.private_permissions
        ),
        expression=(
            '(settings.state_dir / "status.json").stat().st_mode & 0o7...'
        ),
    )


async def test_supervisor_runs_and_shuts_down(*, tmp_path: Path) -> None:
    """Start a real child, publish its PID, then terminate it on shutdown.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    s: Service = service(policy="public", identities=())
    settings: Config = config(tmp_path=tmp_path, services=(s,))
    supervisor: Supervisor = Supervisor(
        config=settings,
        path=tmp_path / "config.toml",
    )
    supervisor.workers = (
        RuntimeProcess(
            name="sleep",
            command=(sys_executable, "-c", "import time; time.sleep(10)"),
        ),
    )

    async def stop_soon() -> None:
        """Request a controlled shutdown after the child starts."""
        await asyncio_sleep(delay=0.8)
        supervisor.stop_event.set()

    stopper: asyncio_Task[None] = asyncio_create_task(coro=stop_soon())
    await asyncio_wait_for(fut=supervisor.run(), timeout=5)
    await stopper
    expect(
        condition=(not supervisor.running),
        expression="not supervisor.running",
    )
    expect(
        condition=(status(state_dir=settings.state_dir)["workers"] == {}),
        expression='status(state_dir=settings.state_dir)["workers"] == {}',
    )


async def test_supervisor_restarts_and_missing_binary(
    *,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Recover failed workers and stop retrying cleanly on shutdown.

    Args:
        monkeypatch: Pytest fixture used to isolate dependency changes.
        tmp_path: Temporary directory supplied by pytest.

    """
    settings: Config = config(tmp_path=tmp_path)
    supervisor: Supervisor = Supervisor(
        config=settings,
        path=tmp_path / "none.toml",
    )
    settings.state_dir.mkdir(mode=0o700, parents=True)
    worker: RuntimeProcess = RuntimeProcess(
        name="missing",
        command=("multitunnel-binary-never-installed",),
    )
    task: asyncio_Task[None] = asyncio_create_task(
        coro=supervisor.worker(worker=worker),
    )
    await asyncio_sleep(delay=0.1)
    expect(
        condition=(supervisor.restarts["missing"] > 0),
        expression='supervisor.restarts["missing"] > 0',
    )
    supervisor.stop_event.set()
    await asyncio_wait_for(fut=task, timeout=5)
    expect(
        condition=(not supervisor.running),
        expression="not supervisor.running",
    )
    running: RuntimeProcess = RuntimeProcess(
        name="fast-exit",
        command=(sys_executable, "-c", "print('hello')"),
    )
    supervisor.stop_event.clear()
    restarted: asyncio_Event = asyncio_Event()
    original_write_status: Callable[[], None] = supervisor.write_status

    def notify_restarts() -> None:
        """Publish worker state and notify the test of an observed restart."""
        original_write_status()
        if supervisor.restarts.get("fast-exit", 0) > 0:
            _ = restarted.set()

    monkeypatch.setattr(
        target=supervisor,
        name="write_status",
        value=notify_restarts,
    )
    task = asyncio_create_task(coro=supervisor.worker(worker=running))
    _ = await asyncio_wait_for(fut=restarted.wait(), timeout=8)
    expect(
        condition=(supervisor.restarts.get("fast-exit", 0) > 0),
        expression='supervisor.restarts.get("fast-exit", 0) > 0',
    )
    supervisor.stop_event.set()
    await asyncio_wait_for(fut=task, timeout=5)


async def test_supervisor_tailscale_failure(
    *,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject unsuccessful provider configuration.

    Reject unsuccessful provider setup rather than exposing an incorrect
    URL.

    Args:
        monkeypatch: Pytest fixture used to isolate dependency changes.
        tmp_path: Temporary directory supplied by pytest.

    """
    s: Service = service(provider="tailscale", hostname="node.tailnet.ts.net")
    settings: Config = config(tmp_path=tmp_path, services=(s,))

    def failed(
        *,
        service: Service,
        off: bool = False,
    ) -> CompletedProcess[str]:
        """Simulate native Tailscale CLI refusal.

        Args:
            off: Whether to disable the tunnel configuration.
            service: Validated service configuration.

        Returns:
            The resulting validated value.

        """
        expect(
            condition=(service.provider == "tailscale" and not off),
            expression='service.provider == "tailscale" and not off',
        )
        return CompletedProcess(
            args=["tailscale"],
            returncode=1,
            stdout="",
            stderr="denied",
        )

    monkeypatch.setattr(
        target=module,
        name="configure_tailscale",
        value=failed,
    )
    supervisor: Supervisor = Supervisor(
        config=settings,
        path=tmp_path / "config.toml",
    )
    with pytest.raises(expected_exception=RuntimeError, match="denied"):
        await supervisor.run()


def test_cli_read_only_and_errors(
    *,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Cover validation, dry-run planning, error reporting and status.

    Args:
        capfd: Pytest fixture capturing stdout and stderr.
        monkeypatch: Pytest fixture used to isolate dependency changes.
        tmp_path: Temporary directory supplied by pytest.

    """
    path: Path = tmp_path / "tunnels.toml"
    write_config(path=path, state=tmp_path / "state")
    for command in ("validate", "plan", "status", "register"):
        monkeypatch.setattr(
            target="sys.argv",
            name=["multitunnel", command, "--config", str(object=path)],
        )
        expect(
            condition=(cli_module.main() == 0),
            expression="cli_module.main() == 0",
        )
    expect(
        condition=("Validated 1 services" in capfd.readouterr().out),
        expression='"Validated 1 services" in capfd.readouterr().out',
    )
    monkeypatch.setattr(
        target="sys.argv",
        name=[
            "multitunnel",
            "validate",
            "--config",
            str(object=tmp_path / "missing.toml"),
        ],
    )
    expect(
        condition=(cli_module.main() == 1),
        expression="cli_module.main() == 1",
    )
    expect(
        condition=("Error:" in capfd.readouterr().err),
        expression='"Error:" in capfd.readouterr().err',
    )
    monkeypatch.setattr(target="sys.argv", name=["multitunnel", "login"])
    expect(
        condition=(cli_module.main() == 1),
        expression="cli_module.main() == 1",
    )
    monkeypatch.setattr(
        target="sys.argv",
        name=["multitunnel", "revoke-all", "--config", str(object=path)],
    )
    expect(
        condition=(cli_module.main() == 1),
        expression="cli_module.main() == 1",
    )
    monkeypatch.setattr(
        target="sys.argv",
        name=["multitunnel", "disable", "--config", str(object=path)],
    )
    expect(
        condition=(cli_module.main() == 1),
        expression="cli_module.main() == 1",
    )
    monkeypatch.setattr(
        target="sys.argv",
        name=["multitunnel", "auth-login", "--config", str(object=path)],
    )
    expect(
        condition=(cli_module.main() == 1),
        expression="cli_module.main() == 1",
    )


def test_cli_provider_login_registration(
    *,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Run provider-native login and explicit domain registration commands.

    Args:
        monkeypatch: Pytest fixture used to isolate dependency changes.
        tmp_path: Temporary directory supplied by pytest.

    """
    path: Path = tmp_path / "tunnels.toml"
    write_config(
        path=path,
        state=tmp_path / "state",
        extra="reserve_ngrok = true",
    )
    commands: list[tuple[str, ...]] = []

    def fake_run(*, command: tuple[str, ...]) -> int:
        """Capture provider commands without external authentication.

        Args:
            command: Provider process argument vector.

        Returns:
            The resulting validated value.

        """
        commands.append(command)
        return 0

    monkeypatch.setattr(
        target=cli_module,
        name="_external_command",
        value=fake_run,
    )
    monkeypatch.setattr(
        target="sys.argv",
        name=["multitunnel", "login", "--provider", "cloudflare"],
    )
    expect(
        condition=(cli_module.main() == 0),
        expression="cli_module.main() == 0",
    )
    monkeypatch.setattr(
        target="sys.argv",
        name=["multitunnel", "register", "--config", f"{path}", "--apply"],
    )
    expect(
        condition=(cli_module.main() == 0),
        expression="cli_module.main() == 0",
    )
    expect(
        condition=(
            commands
            == [
                ("cloudflared", "tunnel", "login"),
                (
                    "ngrok",
                    "api",
                    "reserved-domains",
                    "create",
                    "--domain",
                    "api.example.com",
                ),
            ]
        ),
        expression=(
            'commands == [\n        ("cloudflared", "tunnel", "login"),...'
        ),
    )


def test_cli_oauth_login_and_revoke(
    *,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Open the system browser and revoke all sessions for a service.

    Args:
        monkeypatch: Pytest fixture used to isolate dependency changes.
        tmp_path: Temporary directory supplied by pytest.

    """
    path: Path = tmp_path / "tunnels.toml"
    state: Path = tmp_path / "state"
    write_config(
        path=path,
        state=state,
        policy="restricted",
        extra='identities = ["github"]\nallow_emails = ["me@example.com"]',
    )
    opened: list[str] = []

    def open_url(*, url: str, new: int) -> bool:
        """Record the requested browser authentication URL.

        Args:
            new: Browser-opening mode.
            url: Absolute target URL.

        Returns:
            Whether the operation succeeded.

        """
        expect(
            condition=(new == Constants.expected_two),
            expression="new == 2",
        )
        opened.append(url)
        return True

    monkeypatch.setattr(
        target=cli_module,
        name="webbrowser_open",
        value=open_url,
    )
    monkeypatch.setattr(
        target="sys.argv",
        name=[
            "multitunnel",
            "auth-login",
            "--provider",
            "github",
            "--service",
            "api",
            "--config",
            str(object=path),
        ],
    )
    expect(
        condition=(cli_module.main() == 0),
        expression="cli_module.main() == 0",
    )
    expect(
        condition=(opened == ["https://api.example.com/_auth/login/github"]),
        expression='opened == ["https://api.example.com/_auth/login/github"]',
    )
    store: SessionStore = SessionStore(path=state / "api.sessions.sqlite")
    token: str = store.create(
        principal=Principal(subject="github:123", email="me@example.com"),
    )
    monkeypatch.setattr(
        target="sys.argv",
        name=[
            "multitunnel",
            "revoke-all",
            "--service",
            "api",
            "--config",
            str(object=path),
            "--apply",
        ],
    )
    expect(
        condition=(cli_module.main() == 0),
        expression="cli_module.main() == 0",
    )
    expect(
        condition=(store.get(secret=token) is None),
        expression="store.get(secret=token) is None",
    )

    def open_failure(*, url: str, new: int) -> bool:
        """Simulate a browser unable to open its requested login URL.

        Args:
            new: Browser-opening mode.
            url: Absolute target URL.

        Returns:
            Whether the operation succeeded.

        """
        expect(
            condition=(
                url.startswith("https://") and new == Constants.expected_two
            ),
            expression='url.startswith("https://") and new == 2',
        )
        return False

    monkeypatch.setattr(
        target=cli_module,
        name="webbrowser_open",
        value=open_failure,
    )
    monkeypatch.setattr(
        target="sys.argv",
        name=[
            "multitunnel",
            "auth-login",
            "--provider",
            "github",
            "--service",
            "api",
            "--config",
            str(object=path),
        ],
    )
    expect(
        condition=(cli_module.main() == 1),
        expression="cli_module.main() == 1",
    )
    monkeypatch.setattr(
        target="sys.argv",
        name=[
            "multitunnel",
            "auth-login",
            "--provider",
            "apple",
            "--service",
            "api",
            "--config",
            str(object=path),
        ],
    )
    expect(
        condition=(cli_module.main() == 1),
        expression="cli_module.main() == 1",
    )


def test_cli_tailscale_disable_and_run(
    *,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Disable Tailscale native config and enter the async supervisor.

    Args:
        monkeypatch: Pytest fixture used to isolate dependency changes.
        tmp_path: Temporary directory supplied by pytest.

    """
    path: Path = tmp_path / "tunnels.toml"
    write_config(
        path=path,
        state=tmp_path / "state",
        provider="tailscale",
        hostname="node.tailnet.ts.net",
    )
    calls: list[str] = []

    def fake_funnel(
        *,
        service: Service,
        off: bool = False,
    ) -> CompletedProcess[str]:
        """Record configuration changes instead of affecting a real tailnet.

        Args:
            off: Whether to disable the tunnel configuration.
            service: Validated service configuration.

        Returns:
            The resulting validated value.

        """
        expect(
            condition=(service.provider == "tailscale"),
            expression='service.provider == "tailscale"',
        )
        calls.append("off" if off else "on")
        return CompletedProcess(
            args=["tailscale"],
            returncode=0,
            stdout="",
            stderr="",
        )

    monkeypatch.setattr(
        target=cli_module,
        name="configure_tailscale",
        value=fake_funnel,
    )
    monkeypatch.setattr(
        target="sys.argv",
        name=[
            "multitunnel",
            "disable",
            "--service",
            "api",
            "--config",
            str(object=path),
            "--apply",
        ],
    )
    expect(
        condition=(cli_module.main() == 0),
        expression="cli_module.main() == 0",
    )
    expect(condition=(calls == ["off"]), expression='calls == ["off"]')

    async def fake_supervisor(self: Supervisor) -> None:
        """Record service start without opening actual tunnels.

        Args:
            self: Receiver of the invoked method.

        """
        expect(condition=(self.path == path), expression="self.path == path")
        calls.append("run")

    monkeypatch.setattr(target=Supervisor, name="run", value=fake_supervisor)
    monkeypatch.setattr(
        target="sys.argv",
        name=["multitunnel", "run", "--config", str(object=path)],
    )
    expect(
        condition=(cli_module.main() == 0),
        expression="cli_module.main() == 0",
    )
    expect(
        condition=(calls == ["off", "run"]),
        expression='calls == ["off", "run"]',
    )


class RunnerOptions(TypedDict):
    """Typed Uvicorn options used in the gateway startup test.

    Attributes:
        proxy_headers: Whether Uvicorn trusts forwarded proxy fields.
        forwarded_allow_ips: Allowed proxy IP list.
        log_level: Uvicorn logging threshold.
        ws_max_size: Maximum WebSocket message payload.

    """

    proxy_headers: bool
    forwarded_allow_ips: str
    log_level: str
    ws_max_size: int


def test_gateway_entrypoint(
    *,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Validate the gateway runner's loopback-only ASGI process options.

    Args:
        monkeypatch: Pytest fixture used to isolate dependency changes.
        tmp_path: Temporary directory supplied by pytest.

    """
    path: Path = tmp_path / "tunnels.toml"
    write_config(path=path, state=tmp_path / "state")
    called: list[tuple[str, int, bool]] = []

    def fake_run(
        *,
        app: Starlette,
        host: str,
        port: int,
        **options: Unpack[RunnerOptions],
    ) -> None:
        """Capture Uvicorn security-related options.

        Args:
            app: ASGI application under test.
            host: Server host interface.
            options: Additional server options.
            port: Bound TCP listening port.

        """
        expect(
            condition=(
                bool(
                    bool(app.routes)
                    and options["forwarded_allow_ips"] == ""
                    and options["log_level"]
                    and options["ws_max_size"] > 0,
                )
            ),
            expression=(
                'app is not None and forwarded_allow_ips == "" and log_lev...'
            ),
        )
        called.append((host, port, options["proxy_headers"]))

    monkeypatch.setattr(target=runner_module, name="run", value=fake_run)
    monkeypatch.setattr(
        target="sys.argv",
        name=["gateway_runner", "--config", f"{path}", "--service", "api"],
    )
    runner_module.main()
    expect(
        condition=(called == [("127.0.0.1", 8100, False)]),
        expression='called == [("127.0.0.1", 8100, False)]',
    )


def test_module_entrypoint(*, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify Python -m entrypoint delegates to console CLI.

    Args:
        monkeypatch: Pytest fixture used to isolate dependency changes.

    """
    monkeypatch.setattr(target=cli_module, name="main", value=lambda: 0)
    with pytest.raises(expected_exception=SystemExit) as exception:
        _ = runpy_run_module(
            mod_name="tools.charter.multitunnel.__main__",
            run_name="__main__",
        )
    expect(
        condition=(exception.value.code == 0),
        expression="exception.value.code == 0",
    )
