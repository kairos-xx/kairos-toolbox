# Copyright (c) 2026 MultiTunnel contributors.
"""Supervise gateways and tunnel client processes.

Supervise gateways and tunnel client processes with bounded restart
backoff.
"""

from __future__ import annotations

from asyncio import AbstractEventLoop as asyncio_AbstractEventLoop
from asyncio import Event as asyncio_Event
from asyncio import Task as asyncio_Task
from asyncio import create_subprocess_exec as asyncio_create_subprocess_exec
from asyncio import create_task as asyncio_create_task
from asyncio import gather as asyncio_gather
from asyncio import get_running_loop as asyncio_get_running_loop
from asyncio import sleep as asyncio_sleep
from asyncio import subprocess as asyncio_subprocess
from asyncio import to_thread as asyncio_to_thread
from asyncio import wait_for as asyncio_wait_for
from contextlib import suppress
from dataclasses import dataclass
from json import dump as json_dump
from json import load as json_load
from json import loads as json_loads
from os import O_CREAT as OS_O_CREAT
from os import O_TRUNC as OS_O_TRUNC
from os import O_WRONLY as OS_O_WRONLY
from os import environ
from os import fdopen as os_fdopen
from os import open as os_open
from pathlib import Path
from signal import SIGINT as SIGNAL_SIGINT
from signal import SIGTERM as SIGNAL_SIGTERM
from sys import executable as sys_executable
from sys import stderr as sys_stderr
from time import monotonic, time
from typing import TYPE_CHECKING, Final, cast, final

from tools.charter.multitunnel.config import read_config
from tools.charter.multitunnel.operations import OperationsStore, redact
from tools.charter.multitunnel.providers import (
    configure_tailscale,
    prepare,
    specs,
)

if TYPE_CHECKING:
    from pathlib import Path
    from subprocess import CompletedProcess

    from tools.charter.multitunnel.config import Config


@final
class Constants:
    """Worker supervision timing limits.

    Attributes:
        restart_reset_seconds: Run duration before backoff resets.
        restart_backoff_attempts: Maximum exponent for exponential backoff.
        min_secret_length: Minimum value length for log token redaction.

    """

    restart_reset_seconds: Final[int] = 60
    restart_backoff_attempts: Final[int] = 5
    min_secret_length: Final[int] = 8


def _pending_requests(*, directory: Path) -> tuple[Path, ...]:
    """Scan bounded private command requests in a blocking worker thread.

    Args:
        directory: Supervisor's private inbox.

    Returns:
        Ordered bounded request paths.

    """
    return (
        tuple(sorted(directory.glob(pattern="*.json"))[:50])
        if directory.is_dir()
        else ()
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class RuntimeProcess:
    """One restartable child process specification.

    Attributes:
        name: Human-readable component name.
        command: Child command without credentials.

    """

    name: str
    command: tuple[str, ...]


def process_plan(
    *,
    config: Config,
    config_path: Path,
) -> tuple[RuntimeProcess, ...]:
    """Expand a validated config into gateway and deduplicated tunnel workers.

    Args:
        config: Validated config.
        config_path: Path forwarded to gateway children.

    Returns:
        Independently restartable subprocess commands.

    """
    gateway_specs: tuple[RuntimeProcess, ...] = tuple(
        RuntimeProcess(
            name=f"gateway:{service.name}",
            command=(
                sys_executable,
                "-m",
                "tools.charter.multitunnel.gateway_runner",
                "--config",
                str(object=config_path.resolve()),
                "--service",
                service.name,
            ),
        )
        for service in config.services
    )
    tunnel_specs: tuple[RuntimeProcess, ...] = tuple(
        RuntimeProcess(name=spec.name, command=spec.command)
        for spec in specs(config=config)
    )
    fleet_specs: tuple[RuntimeProcess, ...] = (
        (
            RuntimeProcess(
                name="fleet:agent",
                command=(
                    sys_executable,
                    "-m",
                    "tools.charter.multitunnel",
                    "fleet-agent",
                    "--config",
                    str(object=config_path.resolve()),
                    "--machine",
                    config.fleet_machine,
                    "--endpoint",
                    config.fleet_endpoint,
                    "--token-env",
                    config.fleet_token_env,
                ),
            ),
        )
        if config.fleet_machine
        else ()
    )
    return gateway_specs + tunnel_specs + fleet_specs


@final
class Supervisor:
    """Structured async worker supervision with graceful child shutdown."""

    def __init__(self, *, config: Config, path: Path) -> None:
        """Initialize worker status and process state.

        Args:
            config: Global validated configuration.
            path: Absolute TOML configuration path.

        """
        self.config: Config = config
        self.path: Path = path
        self.workers: tuple[RuntimeProcess, ...] = process_plan(
            config=config,
            config_path=path,
        )
        self.running: dict[str, int] = {}
        self.restarts: dict[str, int] = {}
        self.stop_event: asyncio_Event = asyncio_Event()
        self.started: float = time()
        self.operations: OperationsStore | None = None
        self.log_secrets: tuple[str, ...] = tuple(
            value
            for key, value in environ.items()
            if any(
                part in key.upper()
                for part in ("TOKEN", "SECRET", "PASSWORD", "API_KEY")
            )
            and len(value) >= Constants.min_secret_length
        )

    def write_status(self) -> None:
        """Atomically publish a private, read-only runtime status snapshot."""
        snapshot: dict[
            str,
            str | float | dict[str, int] | list[dict[str, str | int]],
        ] = {
            "started_epoch": self.started,
            "workers": self.running.copy(),
            "restarts": self.restarts.copy(),
            "services": [
                {
                    "name": item.name,
                    "provider": item.provider,
                    "url": item.public_url,
                    "gateway_port": item.gateway_port,
                }
                for item in self.config.services
            ],
        }
        destination: Path = self.config.state_dir / "status.json"
        temporary: Path = destination.with_suffix(suffix=".json.tmp")
        descriptor: int = os_open(
            path=temporary,
            flags=OS_O_CREAT | OS_O_WRONLY | OS_O_TRUNC,
            mode=0o600,
        )
        with os_fdopen(fd=descriptor, mode="w", encoding="utf-8") as stream:
            json_dump(obj=snapshot, fp=stream, indent=2)
        _ = temporary.replace(target=destination)

    async def worker(self, *, worker: RuntimeProcess) -> None:
        """Restart a failed worker until shutdown.

        Restart a failed worker until shutdown, with capped exponential
        backoff.

        Args:
            worker: Command specification.

        """
        failures: int = 0
        while not self.stop_event.is_set():
            started: float = monotonic()
            try:
                process: asyncio_subprocess.Process = (
                    await asyncio_create_subprocess_exec(
                        *worker.command,
                        stdout=asyncio_subprocess.PIPE,
                        stderr=asyncio_subprocess.STDOUT,
                        stdin=asyncio_subprocess.DEVNULL,
                    )
                )
            except OSError as exc:
                _ = sys_stderr.write(f"[{worker.name}] start failed: {exc}\n")
                failures += 1
            else:
                self.running[worker.name] = process.pid
                self.write_status()
                logs: asyncio_Task[None] = asyncio_create_task(
                    coro=self._pipe(name=worker.name, process=process),
                )
                try:
                    while (
                        not self.stop_event.is_set()
                        and process.returncode is None
                    ):
                        with suppress(TimeoutError):
                            _ = await asyncio_wait_for(
                                fut=process.wait(),
                                timeout=0.5,
                            )
                    if self.stop_event.is_set() and process.returncode is None:
                        _ = process.terminate()
                        try:
                            _ = await asyncio_wait_for(
                                fut=process.wait(),
                                timeout=5.0,
                            )
                        except TimeoutError:
                            _ = process.kill()
                            _ = await process.wait()
                finally:
                    if process.returncode is None:
                        _ = process.kill()
                        _ = await process.wait()
                    _ = logs.cancel()
                    _ = await asyncio_gather(logs, return_exceptions=True)
                    _ = self.running.pop(worker.name, None)
                    self.write_status()
                if self.stop_event.is_set():
                    return
                failures = (
                    0
                    if monotonic() - started >= Constants.restart_reset_seconds
                    else failures + 1
                )
                _ = sys_stderr.write(
                    f"[{worker.name}] exited {process.returncode}; "
                    f"restarting\n",
                )
            self.restarts[worker.name] = self.restarts.get(worker.name, 0) + 1
            self.write_status()
            with suppress(TimeoutError):
                _ = await asyncio_wait_for(
                    fut=self.stop_event.wait(),
                    timeout=float(
                        2**failures
                        if failures < Constants.restart_backoff_attempts
                        else 30,
                    ),
                )

    async def run(self) -> None:
        """Run all child processes until an OS signal requests shutdown.

        Raises:
            RuntimeError: Tailscale could not be configured.

        """
        msg: str
        result: CompletedProcess[str]
        self.operations = OperationsStore(
            path=self.config.state_dir / "operations.sqlite",
        )
        prepare(config=self.config)
        for service in self.config.services:
            if service.provider == "tailscale":
                result = await asyncio_to_thread(
                    configure_tailscale,
                    service=service,
                )
                if result.returncode:
                    msg = (
                        f"Tailscale Funnel setup failed for {service.name}: "
                        f"{result.stderr.strip()[:512]}"
                    )
                    raise RuntimeError(msg)
        self.write_status()
        loop: asyncio_AbstractEventLoop = asyncio_get_running_loop()
        for signum in (SIGNAL_SIGINT, SIGNAL_SIGTERM):
            with suppress(NotImplementedError, RuntimeError):
                _ = loop.add_signal_handler(
                    sig=signum,
                    callback=self.stop_event.set,
                )
        active: dict[str, asyncio_Task[None]] = {
            worker.name: asyncio_create_task(coro=self.worker(worker=worker))
            for worker in self.workers
        }
        monitor: asyncio_Task[None] = asyncio_create_task(
            coro=self._monitor(active=active),
        )
        try:
            _ = await self.stop_event.wait()
        finally:
            _ = monitor.cancel()
            _ = await asyncio_gather(monitor, return_exceptions=True)
            _ = await asyncio_gather(*active.values(), return_exceptions=True)
            self.running.clear()
            self.write_status()

    async def reconcile(
        self,
        *,
        config: Config,
        active: dict[str, asyncio_Task[None]],
    ) -> None:
        """Reconcile modified workers while keeping unchanged processes alive.

        Args:
            config: Newly validated runtime configuration.
            active: Mutable supervisor task registry.

        """
        prepare(config=config)
        old: dict[str, RuntimeProcess] = {
            item.name: item for item in self.workers
        }
        new_plan: tuple[RuntimeProcess, ...] = process_plan(
            config=config,
            config_path=self.path,
        )
        new: dict[str, RuntimeProcess] = {item.name: item for item in new_plan}
        changed: set[str] = {
            name
            for name in old.keys() | new.keys()
            if old.get(name) != new.get(name)
        }
        changed.update(
            f"gateway:{item.name}"
            for item in config.services
            if item not in self.config.services
        )
        changed.update(
            f"cloudflare:{item.tunnel}"
            for item in config.services
            if item.provider == "cloudflare"
            and item not in self.config.services
        )
        self.config = config
        self.workers = new_plan
        for name in changed:
            await self._restart_worker(name=name, active=active)
        if self.operations is not None:
            self.operations.audit(
                action="config_reload",
                service="manager",
                actor="supervisor",
                outcome="success",
            )
        self.write_status()

    async def _monitor(self, *, active: dict[str, asyncio_Task[None]]) -> None:
        """Hot-reload validated service configurations.

        Hot-reload validated service configurations and apply agent
        control requests.

        Args:
            active: Active named child-process tasks.

        """
        while not self.stop_event.is_set():
            with suppress(OSError, ValueError, RuntimeError):
                incoming: Config = read_config(path=self.path)
                if incoming != self.config:
                    await self.reconcile(config=incoming, active=active)
                requests: Path = self.config.state_dir / "requests"
                for target in await asyncio_to_thread(
                    _pending_requests,
                    directory=requests,
                ):
                    try:
                        value: dict[str, str] = cast(
                            typ="dict[str, str]",
                            val=json_loads(
                                s=target.read_text(encoding="utf-8"),
                            ),
                        )
                        if value.get("action") == "reload":
                            await self.reconcile(
                                config=read_config(path=self.path),
                                active=active,
                            )
                        elif value.get("action") == "restart":
                            service: str = str(object=value.get("service", ""))
                            if service in {
                                item.name for item in self.config.services
                            }:
                                await self._restart_worker(
                                    name=f"gateway:{service}",
                                    active=active,
                                )
                    finally:
                        target.unlink(missing_ok=True)
            await asyncio_sleep(delay=2.0)

    async def _restart_worker(
        self,
        *,
        name: str,
        active: dict[str, asyncio_Task[None]],
    ) -> None:
        """Replace one worker task, terminating its original child.

        Args:
            name: Identifying worker name.
            active: Current task registry.

        """
        existing: asyncio_Task[None] | None = active.pop(name, None)
        if existing is not None:
            _ = existing.cancel()
            _ = await asyncio_gather(existing, return_exceptions=True)
        for worker in self.workers:
            if worker.name == name:
                active[name] = asyncio_create_task(
                    coro=self.worker(worker=worker),
                )
                if self.operations is not None:
                    self.operations.audit(
                        action="restart",
                        service=name,
                        actor="supervisor",
                        outcome="started",
                    )
                return

    async def _pipe(
        self,
        *,
        name: str,
        process: asyncio_subprocess.Process,
    ) -> None:
        """Read bounded child output lines.

        Read bounded child output lines without printing credentials or
        secrets.

        Args:
            name: Worker label.
            process: Running child.

        """
        if process.stdout is None:
            return
        while chunk := await process.stdout.readline():
            line: str = chunk.decode(
                encoding="utf-8",
                errors="replace",
            ).rstrip()
            if line:
                _ = sys_stderr.write(
                    f"[{name}] {
                        redact(value=line, secrets=self.log_secrets)
                    }\n",
                )


def status(
    *,
    state_dir: Path,
) -> dict[str, str | float | dict[str, int] | list[dict[str, str | int]]]:
    """Read a manager status snapshot, if available.

    Args:
        state_dir: Private manager state directory.

    Returns:
        Last published process snapshot.

    Raises:
        OSError: Status file could not be read.

    """
    path: Path = state_dir / "status.json"
    if not path.exists():
        return {"status": "not_started"}
    with path.open(mode="r", encoding="utf-8") as stream:
        return cast(
            typ=(
                "dict[str, str | float | dict[str, int] | \
                    list[dict[str,str | int]]]"
            ),
            val=json_load(fp=stream),
        )
