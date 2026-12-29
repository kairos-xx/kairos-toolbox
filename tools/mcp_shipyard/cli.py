"""Launch an operator-selected MCP application over the shared stdio host."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from importlib import import_module
from re import fullmatch
from sys import stdin, stdout
from typing import TYPE_CHECKING, Protocol, cast

from .stdio import serve

if TYPE_CHECKING:
    from types import ModuleType

    from .server import McpServer


class ApplicationFactory(Protocol):
    """Construct an application from trusted launcher configuration."""

    def __call__(self) -> McpServer[str]:
        """Create a fully configured MCP application.

        Returns:
            Host, registered tools, authorization, and optional observers.

        """
        ...


def main(arguments: list[str] | None = None) -> int:
    """Launch a configured application without embedding its tool set.

    The module is operator configuration, never an agent payload. Stdio
    authority belongs to the launching parent process; HTTP authentication
    must be supplied by that transport's adapter.

    Args:
        arguments: Optional command-line argument list.

    Returns:
        Zero after clean stdin EOF.

    """
    parser: ArgumentParser = ArgumentParser(description=__doc__)
    launcher: ArgumentParser = parser.add_subparsers(
        dest="command",
        required=True,
    ).add_parser(name="serve")
    launcher.add_argument(
        "--application",
        required=True,
        metavar="MODULE:FACTORY",
        help="Trusted local application factory; never accepted from MCP.",
    )
    launcher.add_argument(
        "--principal",
        required=True,
        help="Parent-established identity interpreted by the application.",
    )
    parsed: Namespace = parser.parse_args(args=arguments)
    target: str = parsed.application
    if (
        fullmatch(
            pattern=r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*:[A-Za-z_]\w*",
            string=target,
        )
        is None
    ):
        parser.error(message="--application must be a local MODULE:FACTORY")
    module_name: str
    factory_name: str
    module_name, _, factory_name = target.partition(":")
    module: ModuleType = import_module(name=module_name)
    factory: ApplicationFactory = cast(
        typ="ApplicationFactory",
        val=getattr(module, factory_name),
    )
    return serve(
        server=factory(),
        principal=parsed.principal,
        reader=stdin.buffer,
        writer=stdout.buffer,
    )
