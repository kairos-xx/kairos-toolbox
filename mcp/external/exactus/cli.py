# Copyright (c) 2026 Project contributors.
"""Command line: ``serve`` the Exactus MCP service or ``stage`` its payload.

Settings come from the layered configuration (see
:mod:`mcp.external.exactus.settings`); the flags here are the highest-
precedence layer.
"""

from __future__ import annotations

from argparse import ArgumentParser
from dataclasses import dataclass
from json import dumps
from os import write
from pathlib import Path
from typing import TYPE_CHECKING, Final, final

from mcp_shipyard.hosting.payload import StagedPayload, stage_payload
from uvicorn import run as run_server

from mcp.external.exactus.runtime import Runtime
from mcp.external.exactus.settings import SettingValue, load_settings
from tools.conjure.job_security import PolicyError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from mcp.external.exactus.settings import ServiceSettings


@final
class Constants:
    """Fixed values of the command line.

    Attributes:
        program: Program name shown in help.
        usage_error: Exit status of an invalid configuration.

    """

    program: Final[str] = "exactus-mcp"
    usage_error: Final[int] = 2


@dataclass(kw_only=True)
class Arguments:
    """Parsed command line.

    Attributes:
        command: ``serve`` or ``stage``.
        config: Project settings file overriding the repository's.
        host: Interface to bind.
        port: TCP port to bind.
        data_root: Directory holding uploads and databases.
        dest: Directory ``stage`` writes the installable payload to.

    """

    command: str = "serve"
    config: str | None = None
    host: str | None = None
    port: int | None = None
    data_root: str | None = None
    dest: str | None = None


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line.

    Args:
        argv: Arguments after the program name; ``sys.argv`` when
            omitted.

    Returns:
        The process exit status.

    """
    arguments: Arguments = _parser().parse_args(
        args=argv,
        namespace=Arguments(),
    )
    if arguments.command == "stage":
        return _stage(destination=arguments.dest)
    overrides: dict[str, SettingValue | None] = {
        "host": arguments.host,
        "port": arguments.port,
        "data_root": arguments.data_root,
    }
    try:
        settings: ServiceSettings = load_settings(
            project_file=Path(arguments.config) if arguments.config else None,
            overrides=overrides,
        )
        return serve(settings=settings)
    except (ValueError, PolicyError) as error:
        _ = Path("/dev/stderr").write_text(
            data=f"{Constants.program}: {error}\n",
            encoding="utf-8",
        )
        return Constants.usage_error


def _stage(*, destination: str | None) -> int:
    """Stage the installable payload and report what it holds.

    Args:
        destination: Directory to stage into.

    Returns:
        ``0`` on success, the usage-error status without a destination.

    """
    if not destination:
        _ = Path("/dev/stderr").write_text(
            data=f"{Constants.program}: stage needs --dest\n",
            encoding="utf-8",
        )
        return Constants.usage_error
    staged: StagedPayload = stage_payload(
        entry="mcp.external.exactus.__main__",
        repo=Path(__file__).resolve().parents[3],
        destination=Path(destination),
    )
    _ = write(
        1,
        (
            dumps(
                obj={
                    "destination": destination,
                    "files": len(staged.files),
                    "requirements": list(staged.requirements),
                },
            )
            + "\n"
        ).encode(encoding="utf-8"),
    )
    return 0


def serve(*, settings: ServiceSettings) -> int:
    """Run the service until interrupted.

    Args:
        settings: Resolved configuration.

    Returns:
        ``0`` after a clean shutdown.

    """
    runtime: Runtime = Runtime(settings=settings)
    runtime.start()
    try:
        run_server(
            app=runtime.app,
            host=settings.host,
            port=settings.port,
            log_level="info",
        )
    finally:
        runtime.stop()
    return 0


def _parser() -> ArgumentParser:
    """Declare the command line.

    Returns:
        The argument parser.

    """
    parser: ArgumentParser = ArgumentParser(
        prog=Constants.program,
        description="Public MCP and REST service running exactus.",
    )
    parser.add_argument(
        "command",
        nargs="?",
        choices=("serve", "stage"),
        default="serve",
        help="serve the API (default), or stage the installable payload",
    )
    parser.add_argument("--dest", help="directory the payload is staged in")
    parser.add_argument("--config", help="settings file to read")
    parser.add_argument("--host", help="interface to bind")
    parser.add_argument("--port", type=int, help="TCP port to bind")
    parser.add_argument("--data-root", help="uploads and databases root")
    return parser
