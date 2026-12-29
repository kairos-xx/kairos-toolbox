# Copyright (c) 2026 MultiTunnel contributors.
"""Provider-specific registration.

Provider-specific registration, authentication, and persistent tunnel
commands.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from subprocess import CompletedProcess
from typing import TYPE_CHECKING, final
from uuid import UUID

from anyio import fail_after, run_process
from anyio import run as async_run

if TYPE_CHECKING:
    from tools.charter.multitunnel.config import Config, Service


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class ProcessSpec:
    """Describe one managed external tunnel process.

    Attributes:
        name: Stable process identifier.
        command: Executable argument vector without credentials.

    """

    name: str
    command: tuple[str, ...]


def _yaml_quote(*, value: str) -> str:
    """Quote validated plain strings as YAML scalars.

    Args:
        value: Input value to validate or convert.

    Returns:
        The resulting validated value.

    """
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def cloudflare_config(*, config: Config, tunnel: str) -> str:
    """Render a single fail-closed Cloudflare ingress file for a named tunnel.

    Args:
        config: Global configuration.
        tunnel: Explicit named tunnel UUID.

    Returns:
        Ingress YAML content.

    Raises:
        ValueError: Tunnel is absent or has invalid credentials.

    """
    msg: str
    routes: tuple[Service, ...] = tuple(
        route
        for route in config.services
        if route.provider == "cloudflare" and route.tunnel == tunnel
    )
    if not routes:
        msg = f"Unknown Cloudflare tunnel: {tunnel}"
        raise ValueError(msg)
    lines: list[str] = [
        f"tunnel: {_yaml_quote(value=tunnel)}",
        f"credentials-file: {_yaml_quote(value=routes[0].credentials_file)}",
        "ingress:",
    ]
    for route in routes:
        lines.extend(
            (
                f"  - hostname: {_yaml_quote(value=route.hostname)}",
                (
                    f"    service: "
                    f"{
                        _yaml_quote(
                            value=f'http://127.0.0.1:{route.gateway_port}'
                        )
                    }"
                ),
                "    originRequest:",
                "      connectTimeout: 10s",
            ),
        )
    lines.append("  - service: http_status:404")
    return "\n".join(lines) + "\n"


def specs(*, config: Config) -> tuple[ProcessSpec, ...]:
    """Build a deduplicated, provider-specific process plan.

    Args:
        config: Validated configuration.

    Returns:
        Commands to supervise; Tailscale is configured via a separate
        one-shot CLI.

    """
    processes: list[ProcessSpec] = []
    cloudflare_tunnels: set[str] = set()
    for service in config.services:
        match service.provider:
            case "cloudflare":
                if service.tunnel not in cloudflare_tunnels:
                    cloudflare_tunnels.add(service.tunnel)
                    processes.append(
                        ProcessSpec(
                            name=f"cloudflare:{service.tunnel}",
                            command=(
                                "cloudflared",
                                "tunnel",
                                "--config",
                                str(
                                    object=config.state_dir
                                    / f"cloudflare-{service.tunnel}.yml",
                                ),
                                "run",
                                service.tunnel,
                            ),
                        ),
                    )
            case "ngrok":
                processes.append(
                    ProcessSpec(
                        name=f"ngrok:{service.name}",
                        command=(
                            "ngrok",
                            "http",
                            str(object=service.gateway_port),
                            "--url",
                            service.public_url,
                            "--log",
                            "stdout",
                            "--log-format",
                            "json",
                        ),
                    ),
                )
            case "zrok":
                processes.append(
                    ProcessSpec(
                        name=f"zrok:{service.name}",
                        command=(
                            "zrok2",
                            "share",
                            "public",
                            f"http://127.0.0.1:{service.gateway_port}",
                            "-n",
                            "{}:{}".format(
                                service.namespace,
                                service.reserved_name
                                or service.hostname.split(sep=".")[0],
                            ),
                        ),
                    ),
                )
            case _:
                continue
    return tuple(processes)


def prepare(*, config: Config) -> None:
    """Write managed Cloudflare ingress files in a private state directory.

    Args:
        config: Validated configuration.

    Raises:
        OSError: Runtime configuration cannot be created.
        ValueError: The supplied value violates validation requirements.

    """
    msg: str
    config.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    config.state_dir.chmod(mode=0o700)
    for tunnel in {
        route.tunnel
        for route in config.services
        if route.provider == "cloudflare"
    }:
        try:
            _ = UUID(hex=tunnel)
        except ValueError as exc:
            msg = "Cloudflare tunnel must be its UUID, not an ambiguous name"
            raise ValueError(msg) from exc
        credentials: str = next(
            route.credentials_file
            for route in config.services
            if route.provider == "cloudflare" and route.tunnel == tunnel
        )
        if not Path(credentials).is_file():
            msg = f"Missing Cloudflare credentials file for {tunnel}"
            raise ValueError(msg)
        path: Path = config.state_dir / f"cloudflare-{tunnel}.yml"
        _ = path.write_text(
            data=cloudflare_config(config=config, tunnel=tunnel),
            encoding="utf-8",
        )
        path.chmod(mode=0o600)


def register_commands(*, config: Config) -> tuple[tuple[str, ...], ...]:
    """Construct explicit DNS/name reservation commands without making changes.

    Args:
        config: Validated configuration.

    Returns:
        Commands to register Cloudflare hostnames and zrok v2 reserved names.

    """
    commands: list[tuple[str, ...]] = []
    for service in config.services:
        match service.provider:
            case "cloudflare":
                commands.append(
                    (
                        "cloudflared",
                        "tunnel",
                        "route",
                        "dns",
                        service.tunnel,
                        service.hostname,
                    ),
                )
            case "zrok":
                commands.append(
                    (
                        "zrok2",
                        "create",
                        "name",
                        "-n",
                        service.namespace,
                        service.reserved_name
                        or service.hostname.split(sep=".")[0],
                    ),
                )
            case "ngrok" if service.reserve_ngrok:
                commands.append(
                    (
                        "ngrok",
                        "api",
                        "reserved-domains",
                        "create",
                        "--domain",
                        service.hostname,
                    ),
                )
            case _:
                continue
    return tuple(commands)


def login_command(*, provider: str) -> tuple[str, ...]:
    """Return safe native interactive login commands for supported providers.

    Args:
        provider: Tunnel provider.

    Returns:
        Native CLI login command.

    Raises:
        ValueError: Authentication needs a separate provider-specific token.

    """
    msg: str
    match provider:
        case "cloudflare":
            return ("cloudflared", "tunnel", "login")
        case "tailscale":
            return ("tailscale", "login")
        case "ngrok":
            msg = (
                "Configure ngrok with `ngrok config add-authtoken`. "
                "Never pass credentials to this manager."
            )
        case "zrok":
            msg = (
                "Configure zrok with `zrok2 enable`. Never pass "
                "credentials to this manager."
            )
        case _:
            msg = f"Unknown provider: {provider}"
    raise ValueError(msg)


async def _execute_tailscale(command: list[str]) -> CompletedProcess[str]:
    """Execute the Tailscale CLI without a shell, enforcing a strict timeout.

    Args:
        command: Validated Tailscale Funnel arguments.

    Returns:
        Captured provider output and exit status.

    """
    result: CompletedProcess[bytes]
    with fail_after(delay=45):
        result = await run_process(command=command, check=False)
    return CompletedProcess(
        args=command,
        returncode=result.returncode,
        stdout=(result.stdout or b"").decode(
            encoding="utf-8",
            errors="replace",
        ),
        stderr=(result.stderr or b"").decode(
            encoding="utf-8",
            errors="replace",
        ),
    )


def configure_tailscale(
    *,
    service: Service,
    off: bool = False,
) -> CompletedProcess[str]:
    """Enable or disable one persistent Tailscale Funnel mapping.

    Args:
        service: Tailscale service mapping.
        off: Disable the configured mapping instead of enabling it.

    Returns:
        Native CLI execution result.

    """
    command: list[str] = [
        "tailscale",
        "funnel",
        f"--https={service.public_port}",
    ]
    command.extend(
        ["off"]
        if off
        else ["--bg", "--yes", f"http://127.0.0.1:{service.gateway_port}"],
    )
    return async_run(_execute_tailscale, command)
