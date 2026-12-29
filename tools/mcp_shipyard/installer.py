"""Install or remove MCP integrations in selected native clients."""

from __future__ import annotations

from argparse import REMAINDER, ArgumentParser, Namespace
from dataclasses import dataclass
from pathlib import Path
from re import fullmatch
from shutil import which
from sys import executable, stdin, stdout
from typing import TYPE_CHECKING
from urllib.parse import SplitResult, urlsplit

from .client_targets import Constants, target
from .registration import ClientRegistration
from .templates import render_template

if TYPE_CHECKING:
    from collections.abc import Sequence

    from .models import JsonObject, JsonValue


@dataclass(frozen=True, slots=True, kw_only=True)
class Integration:
    """Supply only the consuming server's identity and launcher.

    Attributes:
        name: Native MCP server identifier and registration owner.
        command: Default stdio command, or empty for an explicit HTTP endpoint.

    """

    name: str
    command: tuple[str, ...] = ()


def main(
    *,
    integration: Integration,
    arguments: Sequence[str] | None = None,
) -> int:
    """Select native targets without embedding application-specific installers.

    Args:
        integration: Consumer's declarative server identity.
        arguments: Explicit CLI arguments, or process arguments by default.

    Returns:
        Zero after success; invalid requests use argparse exit status two.

    """
    parser: ArgumentParser = ArgumentParser(
        prog=f"{integration.name}-mcp-install",
        description=__doc__,
    )
    _ = parser.add_argument(
        "--target",
        "--targets",
        dest="target",
        nargs="+",
        action="extend",
        help="Client targets; accepts multiple names and repeated options.",
        default=[],
        choices=Constants.names,
    )
    _ = parser.add_argument("--all", action="store_true")
    _ = parser.add_argument("--list-targets", action="store_true")
    _ = parser.add_argument("--uninstall", action="store_true")
    _ = parser.add_argument("--root", type=Path, default=Path.home())
    _ = parser.add_argument("--project", action="store_true")
    _ = parser.add_argument("--launcher")
    _ = parser.add_argument("--url")
    _ = parser.add_argument("--token-env")
    _ = parser.add_argument("server_args", nargs=REMAINDER)
    parsed: Namespace = parser.parse_args(args=arguments)
    if parsed.list_targets:
        _ = stdout.write("\n".join(Constants.names) + "\n")
        return 0
    try:
        selected: tuple[str, ...] = _selected(parsed=parsed, parser=parser)
        registrations: tuple[ClientRegistration, ...] = tuple(
            ClientRegistration(
                target=target(
                    name=name,
                    root=parsed.root,
                    project=parsed.project,
                ),
                name=integration.name,
                owner=integration.name,
            )
            for name in selected
        )
        entry: JsonObject = (
            {}
            if parsed.uninstall
            else _entry(integration=integration, parsed=parsed)
        )
        for name, registration in zip(selected, registrations, strict=True):
            if parsed.uninstall:
                removed: bool = registration.uninstall()
                status: str = "removed" if removed else "not owned; unchanged"
            else:
                _ = registration.install(entry=entry)
                status = "installed"
            _ = stdout.write(f"{name}: {status}\n")
    except (OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(message=str(object=error))
    return 0


def _selected(*, parsed: Namespace, parser: ArgumentParser) -> tuple[str, ...]:
    """Resolve explicit or interactive target choices before any file changes.

    Args:
        parsed: Parsed target and scope options.
        parser: CLI error reporter.

    Returns:
        Deduplicated native target identifiers.

    """
    names: tuple[str, ...] = tuple(
        name
        for name in Constants.names
        if not (parsed.project and name == "claude-desktop")
    )
    selected: tuple[str, ...] = tuple(
        dict.fromkeys(
            names if parsed.all else parsed.target,
        ),
    )
    if not selected:
        if not stdin.isatty():
            parser.error(
                message="Select --target/--targets, --all or --list-targets",
            )
        _ = stdout.write(
            render_template(
                package="mcp_shipyard",
                name="installer-targets.tmd",
                values={"targets": ", ".join(names)},
            )
            + "\n",
        )
        selected = tuple(value.strip() for value in input().split(sep=","))
    if not selected or any(name not in names for name in selected):
        parser.error(message="Unknown target or unsupported project scope")
    return selected


def _entry(*, integration: Integration, parsed: Namespace) -> JsonObject:
    """Build data-only native stdio configuration, including an HTTP bridge.

    Args:
        integration: Consumer's default command.
        parsed: Explicit launcher, HTTP endpoint and forwarded arguments.

    Returns:
        Portable native MCP stdio registration.

    Raises:
        ValueError: When launcher or endpoint configuration is invalid.

    """
    if parsed.token_env and not parsed.url:
        msg: str = "--token-env requires --url"
        raise ValueError(msg)
    if parsed.url and (parsed.launcher or parsed.server_args):
        msg = "--url cannot combine with --launcher or server arguments"
        raise ValueError(msg)
    command: tuple[str, ...] = integration.command
    if parsed.url:
        from_url: str = parsed.url
        validate_endpoint(url=from_url)
        command = (
            executable,
            "-m",
            "mcp_shipyard.bridge",
            "--url",
            from_url,
        )
        if parsed.token_env:
            validate_environment(name=parsed.token_env)
            command += ("--token-env", parsed.token_env)
    elif parsed.launcher:
        command = (parsed.launcher, *command[1:])
    if not command:
        msg = "This HTTP integration requires --url"
        raise ValueError(msg)
    launcher: str | None = which(cmd=command[0])
    if launcher is None and not Path(command[0]).is_file():
        msg = "Install the server launcher or provide --launcher"
        raise ValueError(msg)
    forwarded: list[str] = list(parsed.server_args)
    if forwarded[:1] == ["--"]:
        forwarded = forwarded[1:]
    values: list[JsonValue] = [*command[1:], *forwarded]
    return {"command": launcher or command[0], "args": values}


def validate_endpoint(*, url: str) -> None:
    """Require credential-free HTTPS or an explicit loopback HTTP endpoint.

    Args:
        url: Operator-selected remote MCP endpoint.

    Raises:
        ValueError: When a URL is unsafe or carries inline credentials.

    """
    parsed: SplitResult = urlsplit(url=url)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
        or parsed.query
        or any(ord(character) <= ord(" ") for character in url)
        or (
            parsed.scheme == "http"
            and parsed.hostname
            not in {
                "localhost",
                "127.0.0.1",
                "::1",
            }
        )
    ):
        msg: str = (
            "MCP endpoint requires credential-free HTTPS or loopback HTTP"
        )
        raise ValueError(msg)


def validate_environment(*, name: str) -> None:
    """Validate an environment variable reference without reading its secret.

    Args:
        name: Variable containing a bearer token at client runtime.

    Raises:
        ValueError: When the environment variable name is malformed.

    """
    if fullmatch(pattern=r"[A-Za-z_][A-Za-z0-9_]*", string=name) is None:
        msg: str = "Invalid bearer-token environment variable name"
        raise ValueError(msg)
