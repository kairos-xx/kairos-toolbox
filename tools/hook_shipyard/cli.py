"""Manage native hooks without running commands or enabling monitoring."""

from argparse import ArgumentParser, Namespace
from json import dumps
from pathlib import Path
from sys import stdout

from . import __version__
from .manager import HookManager
from .models import HookSpec
from .providers import event_name, provider


def main(arguments: list[str] | None = None) -> int:
    """Install, inspect or remove one consumer's native hooks.

    Args:
        arguments: Optional explicit command-line arguments.

    Returns:
        Zero after successful configuration; argparse errors return status 2.

    """
    parser: ArgumentParser = ArgumentParser(
        prog="hook-shipyard",
        description=__doc__,
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("action", choices=("install", "list", "uninstall"))
    parser.add_argument(
        "--provider",
        required=True,
        choices=("claude-code", "codex", "cursor", "devin", "vscode"),
    )
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--owner", required=True)
    parser.add_argument("--project", action="store_true")
    parser.add_argument("--event")
    parser.add_argument("--phase")
    parser.add_argument("--command")
    parser.add_argument("--matcher")
    parser.add_argument("--timeout", type=float)
    parser.add_argument("--fail-closed", action="store_true")
    parsed: Namespace = parser.parse_args(args=arguments)
    if parsed.event and parsed.phase:
        parser.error(message="Choose either --event or --phase")
    try:
        manager: HookManager = HookManager(
            provider=provider(name=parsed.provider, project=parsed.project),
            root=parsed.root,
            owner=parsed.owner,
        )
        if parsed.action == "install":
            if not (parsed.event or parsed.phase) or not parsed.command:
                parser.error(
                    message="install requires --event/--phase and --command",
                )
            _ = manager.install(
                specs=[
                    HookSpec(
                        event=parsed.event
                        or event_name(
                            host=provider(name=parsed.provider),
                            phase=parsed.phase,
                        ),
                        command=parsed.command,
                        matcher=parsed.matcher,
                        timeout=parsed.timeout,
                        fail_closed=parsed.fail_closed,
                    ),
                ],
            )
        elif parsed.action == "uninstall":
            manager.uninstall()
        _ = stdout.write(dumps(obj=manager.inspect(), indent=2) + "\n")
    except (OSError, TypeError, ValueError) as error:
        parser.error(message=str(object=error))
    return 0
