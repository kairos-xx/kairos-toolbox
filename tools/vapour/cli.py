"""Thin command-line adapter over the Vapour provider layer."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace, RawDescriptionHelpFormatter
from dataclasses import asdict
from json import dumps
from pathlib import Path
from sys import modules
from textwrap import dedent
from typing import TYPE_CHECKING, Final, final

from tools.arach.upload import Upload, UploadManager

from .progress import (
    AnsiProgressRenderer,
    LineProgressRenderer,
    ProgressRenderer,
    ProgressTrack,
    RenderBoard,
)
from .provider import (
    ProviderConfig,
    ProviderOptions,
    StorageError,
    create_provider,
    provider_names,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import ModuleType
    from typing import TextIO

    from .provider import RemoteEntry, StorageProvider, TransferProgress


@final
class Constants:
    """Group module-level constants.

    Attributes:
        sys: Grouped module constant.

    """

    sys: Final[ModuleType] = modules["sys"]


def _out(*, text: str) -> None:
    """Write one message to standard output and flush it.

    Args:
        text: Text to write.

    """
    _ = Constants.sys.stdout.write(text)
    Constants.sys.stdout.flush()


def _err(*, text: str) -> None:
    """Write one message to standard error and flush it.

    Args:
        text: Text to write.

    """
    _ = Constants.sys.stderr.write(text)
    Constants.sys.stderr.flush()


def build_parser() -> ArgumentParser:
    """Build the vapour argument parser.

    Returns:
        Configured argument parser covering every command.

    """
    parser: ArgumentParser = ArgumentParser(
        prog="vapour",
        description=(
            "Manage remote storage through pluggable providers. "
            "The bundled backend is 'terabox' (rclone-extra)."
        ),
        formatter_class=RawDescriptionHelpFormatter,
        epilog=(
            dedent(
                text="""\
    examples:
      vapour providers
      vapour --root backups quota
      vapour ls images/ --recursive
      vapour upload archive.tar backups/archive.tar --progress
      vapour download backups/archive.tar restore/ --overwrite
    """,
            )
        ),
    )
    parser.add_argument(
        "--provider",
        default="",
        help="registered backend (default: terabox)",
    )
    parser.add_argument(
        "--credential",
        default="",
        help="session credential; defaults to provider environment lookup",
    )
    parser.add_argument(
        "--root",
        default="",
        help="remote directory prefix applied to every path",
    )
    parser.add_argument(
        "--executable",
        default="",
        help="backend helper executable (default: provider default)",
    )
    parser.add_argument(
        "--param",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="provider-specific setting; repeat for several",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=None,
        help="seconds allowed per operation (default: unlimited)",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=3,
        help="transfer retries (default: 3)",
    )
    parser.add_argument(
        "--transfers",
        type=int,
        default=2,
        help="concurrent file transfers (default: 2)",
    )
    parser.add_argument(
        "--checkers",
        type=int,
        default=4,
        help="concurrent remote metadata checks (default: 4)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit JSON output where a command prints structured data",
    )
    parser.add_argument(
        "--progress",
        action="store_true",
        help="render a transfer progress dashboard on stderr",
    )
    add_command: Callable[..., ArgumentParser] = parser.add_subparsers(
        dest="command",
    ).add_parser
    add_command(name="providers", help="list registered backends")
    add_command(name="check", help="verify account access")
    add_command(name="quota", help="show remote storage quota")
    listing: ArgumentParser = add_command(
        name="ls",
        help="list a remote directory",
    )
    listing.add_argument("path", nargs="?", default="")
    listing.add_argument("--recursive", action="store_true")
    stat: ArgumentParser = add_command(
        name="stat",
        help="describe one remote entry",
    )
    stat.add_argument("path")
    make: ArgumentParser = add_command(
        name="mkdir",
        help="create a remote directory",
    )
    make.add_argument("path")
    for name, help_text in (
        ("upload", "upload one local file"),
        ("download", "download one remote file"),
    ):
        transfer: ArgumentParser = add_command(name=name, help=help_text)
        transfer.add_argument("source")
        transfer.add_argument("destination")
        transfer.add_argument("--overwrite", action="store_true")
    for name, help_text in (
        ("upload-dir", "upload a local directory recursively"),
        ("download-dir", "download a remote directory recursively"),
    ):
        directory: ArgumentParser = add_command(name=name, help=help_text)
        directory.add_argument("source")
        directory.add_argument("destination")
    for name, help_text in (
        ("move", "move or rename a remote file"),
        ("copy", "copy a remote file"),
    ):
        relocate: ArgumentParser = add_command(name=name, help=help_text)
        relocate.add_argument("source")
        relocate.add_argument("destination")
    remove: ArgumentParser = add_command(
        name="delete",
        help="delete a remote file or directory",
    )
    remove.add_argument("path")
    remove.add_argument("--recursive", action="store_true")
    add_command(name="version", help="show the backend version")
    return parser


def _config(*, arguments: Namespace) -> ProviderConfig:
    """Translate parsed arguments into provider construction settings.

    Args:
        arguments: Parsed command-line namespace.

    Returns:
        Provider-neutral construction settings.

    Raises:
        ValueError: If a ``--param`` value is not ``KEY=VALUE``.

    """
    parameters: dict[str, str] = {}
    items: list[str] = arguments.param
    for item in items:
        key, separator, value = item.partition("=")
        if not key or not separator:
            msg: str = f"Expected KEY=VALUE for --param, got: {item}"
            raise ValueError(msg)
        parameters[key] = value
    return ProviderConfig(
        credential=arguments.credential,
        root=arguments.root,
        executable=arguments.executable,
        options=ProviderOptions(
            timeout=arguments.timeout,
            retries=arguments.retries,
            transfers=arguments.transfers,
            checkers=arguments.checkers,
        ),
        parameters=parameters,
    )


class _ProgressSession:
    """Drive a shared progress renderer from provider snapshots.

    Attributes:
        renderer: Terminal or line renderer receiving boards.
        direction: ``up`` or ``down`` for per-file row markers.
        capacity: Worker slots reserved for per-file rows.

    """

    def __init__(
        self,
        *,
        renderer: ProgressRenderer,
        direction: str,
        capacity: int,
    ) -> None:
        """Initialize the session.

        Args:
            renderer: Shared renderer consuming transfer boards.
            direction: ``up`` for uploads, ``down`` for downloads.
            capacity: Worker slots reserved for per-file rows.

        """
        self.renderer: ProgressRenderer = renderer
        self.direction: str = direction
        self.capacity: int = capacity
        self._first: bool = True

    def callback(self, update: TransferProgress) -> None:
        """Render one provider snapshot through the shared dashboard.

        Args:
            update: Latest transfer statistics snapshot.

        """
        tracks: tuple[ProgressTrack, ...] = tuple(
            (
                ProgressTrack(
                    index=index,
                    name=entry.name,
                    size=entry.size or None,
                    done=entry.done,
                    speed=entry.speed,
                    active=True,
                    direction=self.direction,
                )
                for index, entry in enumerate(iterable=update.files)
            ),
        )
        self.renderer.render(
            board=RenderBoard(
                aggregate_done=update.transferred,
                aggregate_total=update.total or None,
                instantaneous=update.speed,
                average=update.transferred / update.elapsed
                if update.elapsed > 0
                else 0.0,
                tracks=tracks,
                capacity=self.capacity,
                initial=self._first,
            ),
        )
        self._first = False

    def close(self) -> None:
        """Release the renderer and the terminal region."""
        self.renderer.close()


def _progress(
    *,
    arguments: Namespace,
    direction: str,
) -> _ProgressSession | None:
    """Build an optional stderr progress session.

    Args:
        arguments: Parsed command-line namespace.
        direction: ``up`` for uploads, ``down`` for downloads.

    Returns:
        Progress session, or None when reporting is disabled.

    """
    if not arguments.progress:
        return None
    stream: TextIO = Constants.sys.stderr
    renderer: ProgressRenderer = (
        AnsiProgressRenderer(stream=stream)
        if stream.isatty()
        else LineProgressRenderer(stream=stream)
    )
    return _ProgressSession(
        renderer=renderer,
        direction=direction,
        capacity=max(1, arguments.transfers),
    )


def _show_entry(*, arguments: Namespace, entry: RemoteEntry) -> None:
    """Write one remote entry in the selected format.

    Args:
        arguments: Parsed command-line namespace.
        entry: Remote entry to display.

    """
    if arguments.json:
        _out(text=f"{dumps(obj=asdict(obj=entry))}\n")
        return
    marker: str = "/" if entry.is_dir else ""
    _out(text=f"{entry.name}{marker}\t{entry.size}\n")


def _check(*, arguments: Namespace, provider: StorageProvider) -> int:
    """Verify that the account is reachable.

    Args:
        arguments: Parsed command-line namespace.
        provider: Resolved storage provider.

    Returns:
        Exit status zero.

    """
    del arguments
    provider.check_connection()
    _out(text="ok\n")
    return 0


def _quota(*, arguments: Namespace, provider: StorageProvider) -> int:
    """Write remote storage quota values.

    Args:
        arguments: Parsed command-line namespace.
        provider: Resolved storage provider.

    Returns:
        Exit status zero.

    """
    values: dict[str, int] = provider.quota()
    if arguments.json:
        _out(text=f"{dumps(obj=values)}\n")
    else:
        for key, value in values.items():
            _out(text=f"{key}: {value}\n")
    return 0


def _ls(*, arguments: Namespace, provider: StorageProvider) -> int:
    """List a remote directory.

    Args:
        arguments: Parsed command-line namespace.
        provider: Resolved storage provider.

    Returns:
        Exit status zero.

    """
    entries: list[RemoteEntry] = provider.ls(
        path=arguments.path,
        recursive=arguments.recursive,
    )
    if arguments.json:
        listing: str = dumps(obj=[asdict(obj=entry) for entry in entries])
        _out(text=f"{listing}\n")
    else:
        for entry in entries:
            _show_entry(arguments=arguments, entry=entry)
    return 0


def _stat(*, arguments: Namespace, provider: StorageProvider) -> int:
    """Describe one remote entry.

    Args:
        arguments: Parsed command-line namespace.
        provider: Resolved storage provider.

    Returns:
        Exit status zero.

    """
    _show_entry(arguments=arguments, entry=provider.stat(path=arguments.path))
    return 0


def _mkdir(*, arguments: Namespace, provider: StorageProvider) -> int:
    """Create a remote directory.

    Args:
        arguments: Parsed command-line namespace.
        provider: Resolved storage provider.

    Returns:
        Exit status zero.

    """
    provider.mkdir(path=arguments.path)
    return 0


def _transfer(*, arguments: Namespace, provider: StorageProvider) -> int:
    """Upload or download one file.

    Args:
        arguments: Parsed command-line namespace.
        provider: Resolved storage provider.

    Returns:
        Exit status zero.

    """
    session: _ProgressSession | None = _progress(
        arguments=arguments,
        direction="up" if arguments.command == "upload" else "down",
    )
    callback: Callable[[TransferProgress], None] | None = (
        session.callback if session is not None else None
    )
    entry: RemoteEntry | None = None
    saved: str | None = None
    try:
        if arguments.command == "upload":
            entries: tuple[RemoteEntry, ...] = UploadManager(
                provider=provider,
                parallel=provider.config.options.transfers,
            ).upload(
                uploads=(
                    Upload(
                        source=Path(arguments.source),
                        destination=arguments.destination,
                        overwrite=arguments.overwrite,
                    ),
                ),
                progress=callback,
            )
            entry = entries[0]
        else:
            saved = str(
                object=provider.download(
                    source=arguments.source,
                    destination=arguments.destination,
                    overwrite=arguments.overwrite,
                    progress=callback,
                ),
            )
    finally:
        if session is not None:
            session.close()
    if entry is not None:
        _show_entry(arguments=arguments, entry=entry)
    else:
        _out(text=f"{saved}\n")
    return 0


def _transfer_directory(
    *,
    arguments: Namespace,
    provider: StorageProvider,
) -> int:
    """Upload or download a directory recursively.

    Args:
        arguments: Parsed command-line namespace.
        provider: Resolved storage provider.

    Returns:
        Exit status zero.

    """
    session: _ProgressSession | None = _progress(
        arguments=arguments,
        direction="up" if arguments.command == "upload-dir" else "down",
    )
    callback: Callable[[TransferProgress], None] | None = (
        session.callback if session is not None else None
    )
    saved: str | None = None
    try:
        if arguments.command == "upload-dir":
            provider.upload_directory(
                source=arguments.source,
                destination=arguments.destination,
                progress=callback,
            )
        else:
            saved = str(
                object=provider.download_directory(
                    source=arguments.source,
                    destination=arguments.destination,
                    progress=callback,
                ),
            )
    finally:
        if session is not None:
            session.close()
    if saved is not None:
        _out(text=f"{saved}\n")
    return 0


def _relocate(*, arguments: Namespace, provider: StorageProvider) -> int:
    """Move or copy a remote file.

    Args:
        arguments: Parsed command-line namespace.
        provider: Resolved storage provider.

    Returns:
        Exit status zero.

    """
    if arguments.command == "move":
        provider.move(
            source=arguments.source,
            destination=arguments.destination,
        )
    else:
        provider.copy(
            source=arguments.source,
            destination=arguments.destination,
        )
    return 0


def _delete(*, arguments: Namespace, provider: StorageProvider) -> int:
    """Delete a remote file or directory.

    Args:
        arguments: Parsed command-line namespace.
        provider: Resolved storage provider.

    Returns:
        Exit status zero.

    """
    provider.delete(path=arguments.path, recursive=arguments.recursive)
    return 0


def _version(*, arguments: Namespace, provider: StorageProvider) -> int:
    """Show the backend version.

    Args:
        arguments: Parsed command-line namespace.
        provider: Resolved storage provider.

    Returns:
        Exit status zero.

    """
    del arguments
    _out(text=f"{provider.version()}\n")
    return 0


def _handlers() -> dict[str, Callable[..., int]]:
    """Map each command name to the function that runs it.

    The table is built on call, so the handlers it names may be defined
    anywhere in the module.

    Returns:
        Handler for every command that needs a provider.

    """
    return {
        "check": _check,
        "quota": _quota,
        "ls": _ls,
        "stat": _stat,
        "mkdir": _mkdir,
        "upload": _transfer,
        "download": _transfer,
        "upload-dir": _transfer_directory,
        "download-dir": _transfer_directory,
        "move": _relocate,
        "copy": _relocate,
        "delete": _delete,
        "version": _version,
    }


def main(*, arguments: tuple[str, ...] | None = None) -> int:
    """Dispatch a vapour command.

    Args:
        arguments: Command-line arguments, or None for ``sys.argv``.

    Returns:
        Exit status: zero on success, one on failure.

    """
    parser: ArgumentParser = build_parser()
    namespace: Namespace = parser.parse_args(
        args=list(arguments) if arguments is not None else None,
    )
    if namespace.command == "providers":
        for name in provider_names():
            _out(text=f"{name}\n")
        return 0
    if namespace.command is None:
        parser.print_help()
        return 0
    handler: Callable[..., int] | None = _handlers().get(namespace.command)
    if handler is None:
        _err(text=f"vapour: unknown command: {namespace.command}\n")
        return 1
    try:
        provider: StorageProvider = create_provider(
            name=namespace.provider or "terabox",
            config=_config(arguments=namespace),
        )
        return handler(arguments=namespace, provider=provider)
    except (StorageError, ValueError, OSError) as exc:
        _err(text=f"vapour: {exc}\n")
        return 1
