# Copyright (c) 2026 Project contributors.
"""Command-line interface for maire."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from json import dumps
from os import write
from pathlib import Path
from sys import executable
from typing import TYPE_CHECKING, Final, final

from tools.maire.actions import ActionError
from tools.maire.commands import (
    CommandError,
    Layout,
    install_tool,
    installed_tools,
    uninstall_tool,
)
from tools.maire.model import InstallManifestError
from tools.maire.model.receipt import ReceiptSchemaError

from .product import Product

if TYPE_CHECKING:
    from tools.maire.model import Receipt


@final
class Constants:
    """Fixed values of the command line.

    Attributes:
        failure: Exit status of a command that could not complete.
        stdout: File descriptor of standard output.
        stderr: File descriptor of standard error.

    """

    failure: Final[int] = 1
    stdout: Final[int] = 1
    stderr: Final[int] = 2


def build_parser() -> ArgumentParser:
    """Build the maire argument parser.

    Returns:
        Parser for ``install MANIFEST``, ``uninstall NAME`` and ``list``.

    """
    parser: ArgumentParser = ArgumentParser(
        prog=Product.command,
        description=(
            "Install, configure and uninstall tools and plugins with "
            "reversible steps recorded in a receipt."
        ),
        epilog=(
            "commands: install MANIFEST --payload DIR [--dry-run]; "
            "uninstall NAME; list"
        ),
    )
    _ = parser.add_argument(
        "--version",
        action="version",
        version=f"{Product.name} {Product.version}",
    )
    _ = parser.add_argument(
        "command",
        nargs="?",
        choices=("install", "uninstall", "list"),
        help="what to do; omit to print this help",
    )
    _ = parser.add_argument(
        "target",
        nargs="?",
        help="install.json for install, the tool name for uninstall",
    )
    _ = parser.add_argument(
        "--payload",
        type=Path,
        help="install: directory holding the files to place",
    )
    _ = parser.add_argument(
        "--dry-run",
        action="store_true",
        help="install: plan without changing the machine",
    )
    _ = parser.add_argument(
        "--root",
        type=Path,
        help="where payloads are placed (default ~/.local/share/maire/apps)",
    )
    _ = parser.add_argument(
        "--bin-dir",
        type=Path,
        help="where command launchers go (default ~/.local/bin)",
    )
    _ = parser.add_argument(
        "--receipts",
        type=Path,
        help="where receipts are kept (default ~/.local/share/maire/receipts)",
    )
    _ = parser.add_argument(
        "--python",
        default=executable,
        help="interpreter the launchers run (default: this one)",
    )
    return parser


def main(*, arguments: tuple[str, ...] | None = None) -> int:
    """Run the command-line interface.

    Args:
        arguments: Command-line arguments; ``sys.argv`` when omitted.

    Returns:
        ``0`` on success or when only usage was shown, ``1`` when a
        command could not complete (the reason goes to standard error).

    """
    parser: ArgumentParser = build_parser()
    options: Namespace = parser.parse_args(
        args=None if arguments is None else list(arguments),
    )
    if options.command is None:
        parser.print_help()
        return 0
    default: Layout = Layout.per_user()
    layout: Layout = Layout(
        root=options.root or default.root,
        bin_dir=options.bin_dir or default.bin_dir,
        receipts=options.receipts or default.receipts,
    )
    try:
        return _run(options=options, layout=layout)
    except (
        ActionError,
        CommandError,
        InstallManifestError,
        ReceiptSchemaError,
        OSError,
        ValueError,
    ) as error:
        _emit(
            descriptor=Constants.stderr,
            text=f"{Product.command}: {error}\n",
        )
        return Constants.failure


def _run(*, options: Namespace, layout: Layout) -> int:
    """Execute the chosen command and print its JSON result.

    Args:
        options: Parsed arguments.
        layout: Where installs live.

    Returns:
        The exit status.

    Raises:
        CommandError: When a required argument is missing.

    """
    if options.command == "list":
        _emit(
            descriptor=Constants.stdout,
            text=dumps(
                obj=[
                    {"name": item.name, "version": item.version}
                    for item in installed_tools(layout=layout)
                ],
            )
            + "\n",
        )
        return 0
    if not options.target:
        msg: str = f"{options.command} needs a "
        msg += "manifest path" if options.command == "install" else "tool name"
        raise CommandError(msg)
    if options.command == "install":
        if options.payload is None:
            msg = "install needs --payload"
            raise CommandError(msg)
        done: Receipt = install_tool(
            manifest=Path(options.target),
            payload=options.payload,
            layout=layout,
            interpreter=options.python,
            dry_run=options.dry_run,
        )
    else:
        done = uninstall_tool(
            name=options.target,
            layout=layout,
            interpreter=options.python,
        )
    _emit(
        descriptor=Constants.stdout,
        text=_summary(
            receipt=done,
            dry_run=options.command == "install" and options.dry_run,
        )
        + "\n",
    )
    return 0


def _emit(*, descriptor: int, text: str) -> None:
    """Write text to a file descriptor in full.

    Args:
        descriptor: ``1`` for standard output, ``2`` for standard error.
        text: What to write.

    """
    data: bytes = text.encode(encoding="utf-8")
    while data:
        data = data[write(descriptor, data) :]


def _summary(*, receipt: Receipt, dry_run: bool) -> str:
    """Render a receipt as one JSON line.

    Args:
        receipt: What was done.
        dry_run: Whether nothing was changed.

    Returns:
        The JSON text.

    """
    return dumps(
        obj={
            "name": receipt.name,
            "version": receipt.version,
            "dry_run": dry_run,
            "actions": [effect.action for effect in receipt.effects],
            "pending": list(receipt.pending),
        },
    )
