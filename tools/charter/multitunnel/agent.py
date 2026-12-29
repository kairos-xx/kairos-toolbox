# Copyright (c) 2026 MultiTunnel contributors.
"""Outbound-only enrolled fleet agent with allowlisted remote operations."""

from __future__ import annotations

from asyncio import Event, wait_for
from contextlib import suppress
from dataclasses import dataclass
from json import dumps
from os import O_CREAT, O_EXCL, O_WRONLY, cpu_count, fdopen, getpid
from os import open as os_open
from platform import machine, system
from secrets import token_hex
from time import process_time, time
from typing import TYPE_CHECKING, Final, TypedDict, cast, final

from httpx import AsyncClient, HTTPError, Response, Timeout

from tools.charter.multitunnel.credentials import resolve
from tools.charter.multitunnel.health import Probe, probe_service
from tools.charter.multitunnel.supervisor import status

if TYPE_CHECKING:
    from pathlib import Path

    from tools.charter.multitunnel.config import Config


class RemoteCommand(TypedDict):
    """Typed allowlisted remote operation.

    Attributes:
        id: Durable command identifier.
        action: Allowlisted operation.
        service: Optional local service name.

    """

    id: int
    action: str
    service: str


@final
class Constants:
    """Credential validation limits.

    Attributes:
        min_token_length: Minimum authorized bearer credential size.

    """

    min_token_length: Final[int] = 32


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class AgentSettings:
    """Remote fleet enrollment and independent machine identity.

    Attributes:
        machine_id: Assigned control-plane machine name.
        endpoint: Verified HTTPS control-plane origin.
        token_reference: Environment variable or OS keyring secret identifier.
        poll_seconds: Minimum polling interval.
        client_certificate: Client-auth certificate file.
        client_key: Client-auth private key file.
        ca_certificate: Trusted certificate-authority bundle.

    """

    machine_id: str
    endpoint: str
    token_reference: str
    poll_seconds: float = 5.0
    client_certificate: str = ""
    client_key: str = ""
    ca_certificate: str = ""


def resources() -> dict[str, str | float | int]:
    """Collect local process and host resource measurements without privileges.

    Returns:
        Non-sensitive platform and process statistics.

    """
    return {
        "os": system(),
        "arch": machine(),
        "pid": getpid(),
        "cpu_count": cpu_count() or 0,
        "process_cpu_seconds": round(number=process_time(), ndigits=3),
    }


def inventory(
    *,
    config: Config,
) -> dict[str, str | int | float | bool | list[str]]:
    """Construct a non-sensitive fleet inventory.

    Construct a non-sensitive fleet inventory from trusted local
    configuration.

    Args:
        config: Local machine's validated services.

    Returns:
        Compact status snapshot without credentials.

    """
    current: dict[
        str,
        str | float | dict[str, int] | list[dict[str, str | int]],
    ] = status(state_dir=config.state_dir)
    return {
        "services": [service.name for service in config.services],
        "providers": [service.provider for service in config.services],
        "urls": [service.public_url for service in config.services],
        "worker_count": len(
            cast(typ="dict[str, int]", val=current.get("workers", {})),
        ),
        "cpu_count": cpu_count() or 0,
        "process_cpu_seconds": round(number=process_time(), ndigits=3),
        "timestamp": time(),
        "system": system(),
        "arch": machine(),
    }


def request_local_action(*, config: Config, action: str, service: str) -> bool:
    """Queue only authorized local supervisor control actions.

    Args:
        config: Trusted local service configuration.
        action: Allowlisted reload, restart, or status.
        service: Service name when requesting restart.

    Returns:
        Whether the command was accepted locally.

    """
    if action == "status":
        return True
    if action not in {"reload", "restart"} or (
        action == "restart"
        and service not in {item.name for item in config.services}
    ):
        return False
    directory: Path = config.state_dir / "requests"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory.chmod(mode=0o700)
    path: Path = directory / f"{token_hex(nbytes=12)}.json"
    descriptor: int
    descriptor = os_open(
        path=path,
        flags=O_CREAT | O_EXCL | O_WRONLY,
        mode=0o600,
    )
    with fdopen(fd=descriptor, mode="w", encoding="utf-8") as stream:
        _ = stream.write(dumps(obj={"action": action, "service": service}))
    return True


@final
class FleetAgent:
    """Poll the control plane over HTTPS and report local machine status."""

    def __init__(self, *, config: Config, settings: AgentSettings) -> None:
        """Bind a machine to its immutable validated settings.

        Args:
            config: Trusted machine-local service configuration.
            settings: Remote registration parameters.

        Raises:
            ValueError: Insecure HTTP or unsuitable machine settings.

        """
        if (
            not settings.endpoint.startswith("https://")
            or "/" in settings.endpoint[8:]
            or settings.poll_seconds < 1
        ):
            msg: str = (
                "Fleet server must be an HTTPS origin and polling >= 1 second"
            )
            raise ValueError(msg)
        self.config: Config = config
        self.settings: AgentSettings = settings
        self.stop_event: Event = Event()

    async def once(self, *, client: AsyncClient) -> None:
        """Send one authenticated heartbeat.

        Send one authenticated heartbeat, handle and acknowledge queued
        commands.

        Args:
            client: TLS-verifying HTTP client.

        Raises:
            RuntimeError: Credentials are unavailable or invalid.

        """
        token: str = resolve(reference=self.settings.token_reference)
        if len(token) < Constants.min_token_length:
            msg: str = "Missing machine credential"
            raise RuntimeError(msg)
        headers: dict[str, str] = {
            "Authorization": f"Bearer {token}",
            "X-MultiTunnel-Machine": self.settings.machine_id,
        }
        report: dict[str, str | int | float | bool | list[str]] = inventory(
            config=self.config,
        )
        ready: list[str] = []
        for entry in self.config.services:
            probes: tuple[Probe, ...] = await probe_service(service=entry)
            if all(probe.healthy for probe in probes):
                ready.append(entry.name)
        report["ready"] = ready
        response: Response = await client.post(
            url=f"{self.settings.endpoint}/v1/agent/heartbeat",
            headers=headers,
            json=report,
        )
        _ = response.raise_for_status()
        pending: Response = await client.get(
            url=f"{self.settings.endpoint}/v1/agent/commands",
            headers=headers,
        )
        _ = pending.raise_for_status()
        commands: list[RemoteCommand] = cast(
            typ="dict[str, list[RemoteCommand]]",
            val=pending.json(),
        )["commands"]
        for command in commands:
            command_id: int = command["id"]
            action: str = str(object=command["action"])
            service: str = str(object=command["service"])
            accepted: bool = request_local_action(
                config=self.config,
                action=action,
                service=service,
            )
            result: Response = await client.post(
                url=f"{self.settings.endpoint}/v1/agent/ack",
                headers=headers,
                json={
                    "id": command_id,
                    "outcome": "accepted" if accepted else "rejected",
                },
            )
            _ = result.raise_for_status()

    async def run(self) -> None:
        """Retry transient network failures with a bounded polling interval."""
        backoff: float = self.settings.poll_seconds
        certificate: tuple[str, str] | None = (
            (self.settings.client_certificate, self.settings.client_key)
            if self.settings.client_certificate and self.settings.client_key
            else None
        )
        async with AsyncClient(
            timeout=Timeout(timeout=10.0),
            follow_redirects=False,
            trust_env=False,
            cert=certificate,
            verify=self.settings.ca_certificate or True,
        ) as client:
            while not self.stop_event.is_set():
                try:
                    await self.once(client=client)
                    backoff = self.settings.poll_seconds
                except (HTTPError, OSError):
                    backoff = min(backoff * 2, 60.0)
                with suppress(TimeoutError):
                    _ = await wait_for(
                        fut=self.stop_event.wait(),
                        timeout=backoff,
                    )
