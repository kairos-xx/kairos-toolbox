# Copyright (c) 2026 MultiTunnel contributors.
"""Command-line entrypoint for provider login.

Command-line entrypoint for provider login, URL registration, and
supervision.
"""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from asyncio import run as asyncio_run
from dataclasses import asdict, dataclass
from json import dumps as json_dumps
from os import write as os_write
from pathlib import Path
from ssl import CERT_REQUIRED
from typing import TYPE_CHECKING, cast, final
from webbrowser import open as webbrowser_open

from anyio import run as async_run
from anyio import run_process
from uvicorn import run as uvicorn_run

from tools.charter.multitunnel.agent import (
    AgentSettings,
    FleetAgent,
    request_local_action,
)
from tools.charter.multitunnel.auth import SessionStore
from tools.charter.multitunnel.config import Config, Service, read_config
from tools.charter.multitunnel.control import create_control
from tools.charter.multitunnel.credentials import (
    delete_secret,
    resolve,
    set_secret,
)
from tools.charter.multitunnel.discovery import discover_docker
from tools.charter.multitunnel.health import probe_service
from tools.charter.multitunnel.operations import AuditEvent, OperationsStore
from tools.charter.multitunnel.providers import (
    configure_tailscale,
    login_command,
    prepare,
    register_commands,
)
from tools.charter.multitunnel.startup import manage_startup
from tools.charter.multitunnel.supervisor import (
    Supervisor,
    process_plan,
    status,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from subprocess import CompletedProcess


def _write_stdout(value: str) -> int:
    """Write a CLI message to the current standard-output file descriptor.

    Args:
        value: Text to transmit.

    Returns:
        Number of bytes written.

    """
    return os_write(1, value.encode(encoding="utf-8"))


def _write_stderr(value: str) -> int:
    """Write a CLI error to the current standard-error file descriptor.

    Args:
        value: Text to transmit.

    Returns:
        Number of bytes written.

    """
    return os_write(2, value.encode(encoding="utf-8"))


def _error(*, message: str) -> int:
    """Report an invalid CLI request without exposing credentials.

    Args:
        message: Safe diagnostic text.

    Returns:
        Failed CLI exit code.

    """
    _ = _write_stderr(value=f"Error: {message}\n")
    return 1


async def _execute_process(command: tuple[str, ...]) -> int:
    """Execute a strictly argv-based provider process without invoking a shell.

    Args:
        command: Validated executable argument vector.

    Returns:
        External process exit code.

    """
    result: CompletedProcess[bytes]
    result = await run_process(command=command, check=False)
    return result.returncode


def _external_command(*, command: tuple[str, ...]) -> int:
    """Run a provider CLI command synchronously in an isolated event loop.

    Args:
        command: Validated provider executable and arguments.

    Returns:
        Provider exit status.

    """
    return async_run(_execute_process, command)


def _provider_login(*, provider: str | None) -> int:
    """Start the native tunnel provider's authentication command.

    Args:
        provider: Requested tunnel provider name.

    Returns:
        Native CLI exit status.

    """
    if provider is None:
        return _error(message="login requires --provider")
    return _external_command(command=login_command(provider=provider))


def _register(*, config: Config, apply: bool) -> int:
    """Plan or register provider-owned DNS names.

    Args:
        config: Validated service registry.
        apply: Whether external provider commands may run.

    Returns:
        Registration status.

    """
    if apply:
        prepare(config=config)
    for command in register_commands(config=config):
        _ = _write_stdout(value=f"{' '.join(command)}\n")
        if apply and _external_command(command=command):
            return 1
    return 0


def _auth_login(
    *,
    config: Config,
    selected: str | None,
    provider: str | None,
) -> int:
    """Open the configured public OAuth browser login endpoint.

    Args:
        config: Validated service registry.
        selected: Service identifier.
        provider: OAuth identity provider.

    Returns:
        Browser-launch status.

    """
    if (
        not selected
        or not provider
        or provider not in {"google", "microsoft", "github", "apple"}
    ):
        return _error(
            message="auth-login requires --service NAME --provider IDENTITY",
        )
    service: Service = next(
        item for item in config.services if item.name == selected
    )
    if provider not in service.identities:
        return _error(message="Identity provider disabled for this service")
    url: str = f"{service.public_url}/_auth/login/{provider}"
    _ = _write_stdout(value=f"Opening {url}\n")
    return (
        0
        if webbrowser_open(url=url, new=2)
        else _error(message="Unable to open system browser")
    )


def _disable(*, config: Config, selected: str | None, apply: bool) -> int:
    """Disable a persistent native Tailscale Funnel mapping.

    Args:
        config: Validated service registry.
        selected: Service identifier.
        apply: Explicit permission to change provider state.

    Returns:
        Disable status.

    """
    result: CompletedProcess[str]
    if not selected or not apply:
        return _error(message="disable requires --service NAME --apply")
    service: Service = next(
        item for item in config.services if item.name == selected
    )
    if service.provider != "tailscale":
        return _error(
            message="Disable currently applies to persistent Tailscale Funnel",
        )
    result = configure_tailscale(service=service, off=True)
    return (
        _error(message=f"Tailscale disable failed: {result.stderr[:300]}")
        if result.returncode
        else 0
    )


def _revoke(*, config: Config, selected: str | None, apply: bool) -> int:
    """Revoke persistent sessions for one service.

    Args:
        config: Validated service registry.
        selected: Service identifier.
        apply: Explicit permission to revoke authentication.

    Returns:
        Revocation status.

    """
    if not selected or not apply:
        return _error(message="revoke-all requires --service NAME --apply")
    service: Service = next(
        item for item in config.services if item.name == selected
    )
    count: int = SessionStore(
        path=config.state_dir / f"{service.name}.sessions.sqlite",
    ).revoke_all()
    _ = _write_stdout(value=f"Revoked {count} sessions for {service.name}\n")
    return 0


def _plan(*, config: Config, config_path: Path) -> None:
    """Print provider commands and service visibility policies.

    Args:
        config: Validated service registry.
        config_path: Configuration source passed to gateway workers.

    """
    for worker in process_plan(config=config, config_path=config_path):
        _ = _write_stdout(value=f"{worker.name}: {' '.join(worker.command)}\n")
    for service in config.services:
        _ = _write_stdout(
            value=(
                f"{service.name}: {service.public_url}, policy={
                    service.policy
                }\n"
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Invocation:
    """Validated CLI invocation parameters.

    Attributes:
        action: Requested action.
        config: Parsed service configuration.
        config_path: Source configuration location.
        apply: Explicit mutation authorization.
        selected: Selected service identifier.
        provider: Selected tunnel or identity provider.
        machine: Fleet agent identifier.
        endpoint: Authenticated fleet HTTPS origin.
        token_env: Environment or keyring credential reference.
        host: Private loopback bind address.
        port: Private fleet control listener port.
        public: Whether public endpoint health should be probed.
        tls_cert: TLS server certificate path.
        tls_key: TLS private key path.
        tls_ca: Trusted certificate authority path.

    """

    action: str
    config: Config
    config_path: Path
    apply: bool
    selected: str | None
    provider: str | None
    machine: str = ""
    endpoint: str = ""
    token_env: str = ""
    host: str = "127.0.0.1"
    port: int = 8765
    public: bool = False
    tls_cert: str = ""
    tls_key: str = ""
    tls_ca: str = ""


def _native_startup(*, call: Invocation) -> int:
    """Perform an explicitly authorized native user-service operation.

    Args:
        call: Validated installation or removal request.

    Returns:
        Native service installation status.

    """
    if not call.apply:
        return _error(message="Startup modification requires --apply")
    path: Path = manage_startup(
        state_dir=call.config.state_dir,
        config_file=call.config_path,
        install=call.action == "startup-install",
    )
    _ = _write_stdout(value=f"Startup definition: {path}\n")
    return 0


def _dispatch_operations(*, call: Invocation) -> int:
    """Handle local observations and explicit lifecycle modifications.

    Args:
        call: Validated command context.

    Returns:
        Command execution status.

    """
    match call.action:
        case "health":

            async def health_check() -> list[
                dict[str, str | float | int | bool]
            ]:
                """Collect all configured service endpoint probes.

                Returns:
                    Uniform probe result dictionaries.

                """
                return [
                    asdict(obj=probe)
                    for service in call.config.services
                    for probe in await probe_service(
                        service=service,
                        public=call.public,
                    )
                ]

            _ = _write_stdout(
                value=json_dumps(
                    obj=asyncio_run(main=health_check()),
                    indent=2,
                )
                + "\n",
            )
        case "metrics":
            _ = _write_stdout(
                value=json_dumps(
                    obj=OperationsStore(
                        path=call.config.state_dir / "operations.sqlite",
                    ).metrics(),
                    indent=2,
                )
                + "\n",
            )
        case "audit":
            events: list[AuditEvent] = OperationsStore(
                path=call.config.state_dir / "operations.sqlite",
            ).recent()
            _ = _write_stdout(
                value=json_dumps(
                    obj=[asdict(obj=item) for item in events],
                    indent=2,
                )
                + "\n",
            )
        case "discover":
            _ = _write_stdout(
                value=json_dumps(obj=discover_docker(), indent=2) + "\n",
            )
        case "startup-install" | "startup-remove":
            return _native_startup(call=call)
        case "reload":
            _ = request_local_action(
                config=call.config,
                action="reload",
                service="",
            )
        case "restart":
            if not call.selected or not request_local_action(
                config=call.config,
                action="restart",
                service=call.selected,
            ):
                return _error(
                    message="restart requires a valid --service NAME",
                )
        case _:
            return _error(message="Unsupported local operation")
    return 0


def _dispatch_fleet(*, call: Invocation) -> int:
    """Handle enrolled fleet agents and native secret storage.

    Args:
        call: Validated command context.

    Returns:
        Command execution status.

    """
    match call.action:
        case "fleet-serve":
            secured: bool = bool(
                call.tls_cert and call.tls_key and call.tls_ca,
            )
            if not secured and (
                call.host not in {"127.0.0.1", "::1", "localhost"}
                or any((call.tls_cert, call.tls_key, call.tls_ca))
            ):
                return _error(
                    message=(
                        "Non-loopback controllers require TLS and client CA"
                    ),
                )
            credential: str = resolve(
                reference=call.token_env or "MULTITUNNEL_OPERATOR_TOKEN",
            )
            uvicorn_run(
                app=create_control(
                    state_dir=call.config.state_dir,
                    operator_token=credential,
                ),
                host=call.host,
                port=call.port,
                proxy_headers=False,
                forwarded_allow_ips="",
                log_level="warning",
                ssl_certfile=call.tls_cert or None,
                ssl_keyfile=call.tls_key or None,
                ssl_ca_certs=call.tls_ca or None,
                ssl_cert_reqs=CERT_REQUIRED if secured else 0,
            )
        case "fleet-agent":
            if not call.machine or not call.endpoint or not call.token_env:
                return _error(
                    message=(
                        "fleet-agent requires --machine, --endpoint, "
                        "and --token-env"
                    ),
                )
            settings: AgentSettings = AgentSettings(
                machine_id=call.machine,
                endpoint=call.endpoint,
                token_reference=call.token_env,
                client_certificate=call.tls_cert,
                client_key=call.tls_key,
                ca_certificate=call.tls_ca,
            )
            asyncio_run(
                main=FleetAgent(config=call.config, settings=settings).run(),
            )
        case "secret-set":
            if not call.selected:
                return _error(
                    message=(
                        "secret-set requires --service NAME as secret "
                        "identifier"
                    ),
                )
            set_secret(name=call.selected)
        case "secret-delete":
            if not call.selected:
                return _error(
                    message=(
                        "secret-delete requires --service NAME as "
                        "secret identifier"
                    ),
                )
            delete_secret(name=call.selected)
        case _:
            return _error(message="Unsupported fleet operation")
    return 0


def dispatch(*, call: Invocation) -> int:
    """Dispatch a validated operation to its independent handler.

    Args:
        call: Validated service operation context.

    Returns:
        Operation-specific exit status.

    """
    result: int = 0
    match call.action:
        case "validate":
            _ = _write_stdout(
                value=f"Validated {len(call.config.services)} services\n",
            )
        case "plan":
            _plan(config=call.config, config_path=call.config_path)
        case "register":
            result = _register(config=call.config, apply=call.apply)
        case "status":
            _ = _write_stdout(
                value=json_dumps(
                    obj=status(state_dir=call.config.state_dir),
                    indent=2,
                ),
            )
            _ = _write_stdout(value="\n")
        case "auth-login":
            return _auth_login(
                config=call.config,
                selected=call.selected,
                provider=call.provider,
            )
        case "disable":
            result = _disable(
                config=call.config,
                selected=call.selected,
                apply=call.apply,
            )
        case "revoke-all":
            result = _revoke(
                config=call.config,
                selected=call.selected,
                apply=call.apply,
            )
        case "run":
            asyncio_run(
                main=Supervisor(
                    config=call.config,
                    path=call.config_path,
                ).run(),
            )
        case _:
            if call.action in {
                "health",
                "metrics",
                "audit",
                "discover",
                "startup-install",
                "startup-remove",
                "reload",
                "restart",
            }:
                return _dispatch_operations(call=call)
            return (
                _dispatch_fleet(call=call)
                if call.action
                in {
                    "fleet-serve",
                    "fleet-agent",
                    "secret-set",
                    "secret-delete",
                }
                else _error(message="Unknown command")
            )
    return result


def main(*, arguments: Sequence[str] | None = None) -> int:
    """Parse a validated subcommand and return a portable exit status.

    Args:
        arguments: Argument vector without the program name; ``sys.argv``
            is used when omitted.

    Returns:
        Zero for success; nonzero on invalid settings or provider failures.

    """
    parser: ArgumentParser = ArgumentParser(description=__doc__)
    _ = parser.add_argument(
        "command",
        choices=(
            "validate",
            "plan",
            "run",
            "register",
            "login",
            "status",
            "revoke-all",
            "auth-login",
            "disable",
            "health",
            "metrics",
            "audit",
            "discover",
            "startup-install",
            "startup-remove",
            "fleet-serve",
            "fleet-agent",
            "secret-set",
            "secret-delete",
            "reload",
            "restart",
        ),
    )
    _ = parser.add_argument(
        "--config",
        type=Path,
        default=Path("tunnels.toml"),
    )
    _ = parser.add_argument("--provider")
    _ = parser.add_argument("--service")
    _ = parser.add_argument("--apply", action="store_true")
    _ = parser.add_argument("--machine", default="")
    _ = parser.add_argument("--endpoint", default="")
    _ = parser.add_argument("--token-env", default="")
    _ = parser.add_argument("--host", default="127.0.0.1")
    _ = parser.add_argument("--port", type=int, default=8765)
    _ = parser.add_argument("--public", action="store_true")
    _ = parser.add_argument("--tls-cert", default="")
    _ = parser.add_argument("--tls-key", default="")
    _ = parser.add_argument("--tls-ca", default="")
    parsed: Namespace = parser.parse_args(
        args=None if arguments is None else list(arguments),
    )
    action: str = cast(typ="str", val=parsed.command)
    provider: str | None = cast(typ="str | None", val=parsed.provider)
    try:
        if action == "login":
            return _provider_login(provider=provider)
        return dispatch(
            call=Invocation(
                action=action,
                config=read_config(path=cast(typ="Path", val=parsed.config)),
                config_path=cast(typ="Path", val=parsed.config),
                apply=cast(typ="bool", val=parsed.apply),
                selected=cast(typ="str | None", val=parsed.service),
                provider=provider,
                machine=cast(typ="str", val=parsed.machine),
                endpoint=cast(typ="str", val=parsed.endpoint),
                token_env=cast(typ="str", val=parsed.token_env),
                host=cast(typ="str", val=parsed.host),
                port=cast(typ="int", val=parsed.port),
                public=cast(typ="bool", val=parsed.public),
                tls_cert=cast(typ="str", val=parsed.tls_cert),
                tls_key=cast(typ="str", val=parsed.tls_key),
                tls_ca=cast(typ="str", val=parsed.tls_ca),
            ),
        )
    except (
        ValueError,
        RuntimeError,
        OSError,
        StopIteration,
        KeyboardInterrupt,
    ) as exc:
        _ = _write_stderr(value=f"Error: {exc}\n")
        return 1
