"""Batch CLI for standalone-QEMU images and container-like workers."""

from __future__ import annotations

from argparse import (
    REMAINDER,
    ArgumentDefaultsHelpFormatter,
    ArgumentParser,
    Namespace,
    RawDescriptionHelpFormatter,
)
from json import dumps
from lzma import PRESET_EXTREME, LZMAFile
from pathlib import Path
from plistlib import InvalidFileException
from secrets import token_hex
from shutil import which
from sys import argv, stdout
from tarfile import PAX_FORMAT, TarFile
from tempfile import TemporaryDirectory
from textwrap import dedent
from typing import TYPE_CHECKING, Final, final

from tools.conjure.macos_recovery import Constants as RecoveryConstants
from tools.conjure.macos_recovery import (
    RecoveryImage,
    RecoveryRequest,
    fetch_recovery,
    require_licence,
)
from tools.conjure.qemu_images import (
    BatchArchiveOptions,
    DockerJob,
    DownloadSpec,
    ExportError,
    ExportJob,
    Json,
    RegistrySpec,
    batch,
    build_all,
    docker_bundle,
    export,
    refresh,
    registry_batch,
)
from tools.conjure.qemu_workers import (
    WorkerRunOptions,
    media_root,
    worker_base,
    worker_command,
    worker_download,
    worker_exec,
    worker_images,
    worker_inspect,
    worker_logs,
    worker_ps,
    worker_rekey,
    worker_restore,
    worker_run,
    worker_seal,
    worker_snapshot,
    worker_start,
    worker_stop,
    worker_upload,
    worker_use,
)
from tools.conjure.settings import Settings, SettingsLoader

if TYPE_CHECKING:
    from collections.abc import Callable

    from tools.conjure.models import CommandResult


def export_main(_argv: list[str] | None = None) -> None:
    """Export one local ``.utm`` bundle from its own option set.

    Args:
        _argv: Remainder arguments following the ``export`` subcommand.

    """
    p: ArgumentParser = ArgumentParser(
        description=(
            "Export a stopped UTM QEMU VM to standalone QEMU with "
            "compressed QCOW2 disks + maximum-XZ archive."
        ),
        formatter_class=ArgumentDefaultsHelpFormatter,
    )
    p.add_argument("source", type=Path)
    p.add_argument("-o", "--output", type=Path)
    p.add_argument("-a", "--archive", type=Path)
    p.add_argument("--no-archive", action="store_true")
    p.add_argument("--keep-directory", action="store_true")
    p.add_argument("--qemu-img")
    p.add_argument("--compression", choices=("zstd", "zlib"), default="zstd")
    a: Namespace = p.parse_args(args=_argv)
    out: Path = a.output or a.source.with_name(name=a.source.stem + "-qemu")
    try:
        export(
            job=ExportJob(
                bundle=a.source,
                output=out,
                archive=None
                if a.no_archive
                else a.archive
                or a.source.with_name(name=a.source.stem + "-qemu.tar.xz"),
                qemu_img=a.qemu_img or which(cmd="qemu-img"),
                compression=a.compression,
                keep=a.keep_directory,
            ),
        )
    except (ExportError, OSError, InvalidFileException) as e:
        p.error(message=str(object=e))


def _batch_arguments(parser: ArgumentParser) -> None:
    """Attach the shared batch options to one subcommand.

    Args:
        parser: Subparser receiving the shared arguments.

    """
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path("qemu-images"),
        help="Batch workspace/output root.",
    )
    parser.add_argument(
        "--qemu-img",
        help="qemu-img executable; auto-detected by default.",
    )
    parser.add_argument(
        "--keep-work",
        action="store_true",
        help="Keep downloads and extracted temporary files.",
    )
    parser.add_argument(
        "--ssh-key",
        type=Path,
        help=(
            "Public key injected into every guest; a fresh keypair is "
            "generated beside each export when omitted."
        ),
    )


def _worker_lifecycle_arguments(
    *,
    add_parser: Callable[..., ArgumentParser],
    default_images: Path,
    archive_temporary_directory: Path | None,
) -> None:
    """Attach worker creation, execution and inspection subcommands.

    Args:
        add_parser: Subparser factory.
        default_images: Default images workspace.
        archive_temporary_directory: Default temporary chunk workspace.

    """
    runner: ArgumentParser = add_parser(
        name="run",
        help="Start a disposable QEMU or Docker worker.",
    )
    runner.add_argument("image", help="Image name, e.g. linux-arm64.")
    runner.add_argument(
        "--backend",
        choices=("qemu", "docker"),
        default="qemu",
    )
    runner.add_argument("--name", help="Worker name; auto when omitted.")
    runner.add_argument(
        "--ssh-key",
        type=Path,
        help="Docker public key or QEMU private identity override.",
    )
    runner.add_argument("-o", "--output", type=Path, default=default_images)
    runner.add_argument(
        "--archive-temp-dir",
        type=Path,
        default=archive_temporary_directory,
    )
    starter: ArgumentParser = add_parser(
        name="start",
        help="Start an existing stopped worker.",
    )
    starter.add_argument("name")
    starter.add_argument("--ssh-key", type=Path)
    starter.add_argument("-o", "--output", type=Path, default=default_images)
    user: ArgumentParser = add_parser(
        name="use",
        help="Create, start, or reuse a named worker.",
    )
    user.add_argument("image")
    user.add_argument("--name", required=True)
    user.add_argument("--backend", choices=("qemu", "docker"), default="qemu")
    user.add_argument("--ssh-key", type=Path)
    user.add_argument("-o", "--output", type=Path, default=default_images)
    user.add_argument(
        "--archive-temp-dir",
        type=Path,
        default=archive_temporary_directory,
    )
    executor: ArgumentParser = add_parser(
        name="exec",
        help="Run one command inside a worker over SSH.",
    )
    executor.add_argument("name")
    executor.add_argument(
        "remote_command",
        help="Command executed inside the worker.",
    )
    executor.add_argument("--json", action="store_true")
    executor.add_argument("-o", "--output", type=Path, default=default_images)
    for verb in ("stop", "rm"):
        sub: ArgumentParser = add_parser(
            name=verb,
            help=("Remove" if verb == "rm" else "Stop")
            + " one managed worker.",
        )
        sub.add_argument("name")
        sub.add_argument("-o", "--output", type=Path, default=default_images)
    fetcher: ArgumentParser = add_parser(
        name="fetch-recovery",
        help="Download and verify the Intel macOS recovery image.",
    )
    fetcher.add_argument("-o", "--output", type=Path, default=default_images)
    fetcher.add_argument("--board", default=RecoveryConstants.default_board)
    fetcher.add_argument(
        "--os",
        choices=("latest", "default"),
        default="latest",
        help="Release to request: the newest the board supports, or its own.",
    )
    fetcher.add_argument(
        "--accept-apple-licence",
        action="store_true",
        help="Confirm macOS runs only on Apple hardware (needed off a Mac).",
    )
    preparer: ArgumentParser = add_parser(
        name="prepare",
        help="Extract and verify one QEMU image's base without a worker.",
    )
    preparer.add_argument("image", help="Image name such as linux-arm64.")
    preparer.add_argument("-o", "--output", type=Path, default=default_images)
    for verb in ("ps", "images", "logs", "inspect"):
        sub = add_parser(name=verb, help=f"Worker {verb} operation.")
        if verb in ("logs", "inspect"):
            sub.add_argument("name")
        sub.add_argument("-o", "--output", type=Path, default=default_images)


def _worker_data_arguments(
    *,
    add_parser: Callable[..., ArgumentParser],
    default_images: Path,
) -> None:
    """Attach transfer and snapshot subcommands.

    Args:
        add_parser: Subparser factory.
        default_images: Default images workspace.

    """
    for verb in ("upload", "download"):
        transfer: ArgumentParser = add_parser(
            name=verb,
            help=f"{verb.title()} a worker file or directory.",
        )
        transfer.add_argument("name")
        transfer.add_argument("source")
        transfer.add_argument("destination")
        transfer.add_argument("--recursive", action="store_true")
        transfer.add_argument(
            "-o",
            "--output",
            type=Path,
            default=default_images,
        )
    snapshotter: ArgumentParser = add_parser(
        name="snapshot",
        help="Save the mutable state of one worker.",
    )
    snapshotter.add_argument("name")
    snapshotter.add_argument("snapshot")
    snapshotter.add_argument("--replace", action="store_true")
    snapshotter.add_argument(
        "-o",
        "--output",
        type=Path,
        default=default_images,
    )
    restorer: ArgumentParser = add_parser(
        name="restore",
        help="Restore one QEMU or Docker worker snapshot.",
    )
    restorer.add_argument("name")
    restorer.add_argument("snapshot")
    restorer.add_argument("-o", "--output", type=Path, default=default_images)
    rekeyer: ArgumentParser = add_parser(
        name="rekey",
        help="Install and verify a new Linux worker SSH identity.",
    )
    rekeyer.add_argument("name")
    rekeyer.add_argument("--public-key", type=Path, required=True)
    rekeyer.add_argument("--private-key", type=Path, required=True)
    rekeyer.add_argument("-o", "--output", type=Path, default=default_images)
    sealer: ArgumentParser = add_parser(
        name="seal",
        help="Commit a QEMU worker into its immutable image archive.",
    )
    sealer.add_argument("name")
    sealer.add_argument("-o", "--output", type=Path, default=default_images)


def _build_parser(
    *,
    default_images: Path = Path("images"),
    archive_temporary_directory: Path | None = None,
) -> ArgumentParser:
    """Create the top-level parser with every subcommand.

    Args:
        default_images: Default root for image archives and worker state.
        archive_temporary_directory: Default temporary chunk workspace.

    Returns:
        The configured argument parser.

    """
    parser: ArgumentParser = ArgumentParser(
        description=(
            "Download UTM/Vagrant VM artifacts and produce "
            "maximally compressed standalone-QEMU archives."
        ),
        formatter_class=RawDescriptionHelpFormatter,
        epilog=(
            dedent(
                text="""\
    Examples:
      %(prog)s build-all
      %(prog)s registry \\
        --box ubuntu-amd64=bento/ubuntu-26.04@202606.01.0:utm:amd64 \\
        --box ubuntu-arm64=bento/ubuntu-26.04@202606.01.0:utm:arm64
      %(prog)s batch --url ubuntu-amd64=URL --url ubuntu-arm64=URL
      %(prog)s export MyVM.utm --keep-directory

    Batch output is named from the guest OS and architecture detected
    inside config.plist.
    Signed URLs can expire; obtain fresh URLs before a large batch.
    """,
            )
        ),
    )
    add_parser: Callable[..., ArgumentParser] = parser.add_subparsers(
        dest="command",
        required=True,
    ).add_parser
    builder: ArgumentParser = add_parser(
        name="build-all",
        help="Resolve and build Linux/Windows for amd64/arm64.",
    )
    _batch_arguments(parser=builder)
    registry: ArgumentParser = add_parser(
        name="registry",
        help="Resolve HCP Vagrant coordinates, then download and convert.",
    )
    registry.add_argument(
        "--box",
        action="append",
        required=True,
        metavar="NAME=REGISTRY/BOX@VERSION:PROVIDER:ARCH",
        help="Stable registry artifact; repeat once per desired image.",
    )
    _batch_arguments(parser=registry)
    batcher: ArgumentParser = add_parser(
        name="batch",
        help="Download and convert multiple explicit URLs.",
    )
    batcher.add_argument(
        "--url",
        action="append",
        required=True,
        metavar="NAME=URL",
        help="Artifact label and URL; repeat once per image.",
    )
    _batch_arguments(parser=batcher)
    exporter: ArgumentParser = add_parser(
        name="export",
        help="Export one local .utm bundle.",
    )
    exporter.add_argument("args", nargs=REMAINDER)
    refresher: ArgumentParser = add_parser(
        name="refresh",
        help="Upgrade exported bundles/archives with keys and firmware.",
    )
    refresher.add_argument(
        "archives",
        nargs="*",
        type=Path,
        help="Exported directories or ``*-qemu.tar.xz`` archives.",
    )
    refresher.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path("qemu-images") / "archives",
        help="Directory scanned when no archive paths are given.",
    )
    refresher.add_argument("--qemu-img", help="qemu-img executable hint.")
    refresher.add_argument("--ssh-key", type=Path)
    refresher.add_argument("--ssh-port-base", type=int, default=2221)
    docker_parser: ArgumentParser = add_parser(
        name="docker-build",
        help=(
            "Prebuild and export offline Python/SSH Docker workers for "
            "amd64/arm64."
        ),
    )
    docker_parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path("docker-images"),
    )
    docker_parser.add_argument("--python-version", default="3.13")
    docker_parser.add_argument("--image-name", default="exactus-python-ssh")
    docker_parser.add_argument(
        "--arch",
        action="append",
        choices=("amd64", "arm64"),
        help="Repeat to select platforms; defaults to both.",
    )
    docker_parser.add_argument("--ssh-port", type=int, default=2222)
    docker_parser.add_argument("--overwrite", action="store_true")
    docker_parser.add_argument("--dry-run", action="store_true")
    _worker_lifecycle_arguments(
        add_parser=add_parser,
        default_images=default_images,
        archive_temporary_directory=archive_temporary_directory,
    )
    _worker_data_arguments(
        add_parser=add_parser,
        default_images=default_images,
    )
    builder.add_argument(
        "--with-docker",
        action="store_true",
        help="Also build and export both Linux Docker worker architectures.",
    )
    return parser


def _qemu_img(args: Namespace) -> str | None:
    """Resolve the ``qemu-img`` executable argument.

    Args:
        args: Parsed command-line namespace.

    Returns:
        Explicit ``--qemu-img`` value or the ``PATH`` lookup result.

    """
    return args.qemu_img or which(cmd="qemu-img")


def _registry_specs(
    args: Namespace,
    parser: ArgumentParser,
) -> tuple[RegistrySpec, ...]:
    """Parse every ``--box`` coordinate into registry specs.

    Args:
        args: Parsed namespace carrying ``box`` items.
        parser: Top-level parser used for syntax errors.

    Returns:
        One registry spec per ``--box`` item.

    """
    specs: list[RegistrySpec] = []
    item: str
    for item in args.box:
        if "=" not in item:
            parser.error(
                message=(
                    f"--box must be NAME=REGISTRY/BOX@VERSION:PROVIDER:ARCH: "
                    f"{item}"
                ),
            )
        name, value = item.split(sep="=", maxsplit=1)
        try:
            registry_box, rest = value.split(sep="@", maxsplit=1)
            registry, box = registry_box.split(sep="/", maxsplit=1)
            version, provider, architecture = rest.rsplit(sep=":", maxsplit=2)
        except ValueError:
            parser.error(message=f"Invalid --box syntax: {item}")
        specs.append(
            RegistrySpec(
                registry=registry,
                box=box,
                version=version,
                provider=provider,
                architecture=architecture,
                name=name,
            ),
        )
    return tuple(specs)


def _download_specs(
    args: Namespace,
    parser: ArgumentParser,
) -> tuple[DownloadSpec, ...]:
    """Parse every ``--url`` item into download specs.

    Args:
        args: Parsed namespace carrying ``url`` items.
        parser: Top-level parser used for syntax errors.

    Returns:
        One download spec per ``--url`` item.

    """
    specs: list[DownloadSpec] = []
    item: str
    for item in args.url:
        if "=" not in item:
            parser.error(message=f"--url must be NAME=URL: {item}")
        name, url = item.split(sep="=", maxsplit=1)
        specs.append(DownloadSpec(name=name, url=url))
    return tuple(specs)


def _refresh_dispatch(args: Namespace, parser: ArgumentParser) -> None:
    """Run the ``refresh`` subcommand over archives or directories.

    Args:
        args: Parsed namespace carrying refresh options.
        parser: Top-level parser used for errors.

    """
    archives: Path = (
        args.output / "archives"
        if (args.output / "archives").is_dir()
        else args.output
    )
    targets: list[Path] = list(args.archives) or sorted(
        archives.glob(pattern="*-qemu.tar.xz"),
    )
    if not targets:
        parser.error(message=f"nothing to refresh under {archives}")
    else:
        for index, item in enumerate(iterable=targets, start=1):
            target: Path = item.expanduser().resolve()
            if target.is_dir():
                refresh(
                    directory=target,
                    ssh_port=args.ssh_port_base + index,
                    ssh_key=args.ssh_key,
                    qemu_img=_qemu_img(args=args),
                )
                continue
            with TemporaryDirectory() as tmp:
                with TarFile.open(name=target, mode="r:xz") as tar:
                    tar.extractall(path=Path(tmp), filter="data")
                bundles: list[Path] = [
                    x for x in Path(tmp).iterdir() if x.is_dir()
                ]
                if len(bundles) != 1:
                    parser.error(
                        message=f"unexpected archive layout: {target}",
                    )
                else:
                    refresh(
                        directory=bundles[0],
                        ssh_port=args.ssh_port_base + index,
                        ssh_key=args.ssh_key,
                        qemu_img=_qemu_img(args=args),
                    )
                    with (
                        LZMAFile(
                            filename=target,
                            mode="wb",
                            preset=9 | PRESET_EXTREME,
                        ) as xz,
                        TarFile.open(
                            fileobj=xz,
                            mode="w|",
                            format=PAX_FORMAT,
                        ) as tar,
                    ):
                        tar.add(name=bundles[0], arcname=bundles[0].name)
                    stdout.write(f"rewrote {target.name}\n")


@final
class Constants:
    """Group module-level constants.

    Attributes:
        worker_commands: Grouped module constant.

    """

    worker_commands: Final[frozenset[str]] = frozenset(
        {
            "run",
            "start",
            "use",
            "exec",
            "upload",
            "download",
            "snapshot",
            "restore",
            "rekey",
            "seal",
            "stop",
            "rm",
            "prepare",
            "ps",
            "images",
            "logs",
            "inspect",
        },
    )


def _worker_activation_dispatch(*, command: str, args: Namespace) -> int:
    """Dispatch creation, start, reuse or execution.

    Args:
        command: Parsed subcommand name.
        args: Parsed namespace carrying worker options.

    Returns:
        The command exit status, or ``0`` for lifecycle operations.

    """
    if command == "run":
        worker_run(
            images=args.output,
            image=args.image,
            name=args.name or f"{args.image}-{token_hex(nbytes=3)}",
            backend=args.backend,
            options=WorkerRunOptions(
                key=args.ssh_key,
                temporary_directory=args.archive_temp_dir,
            ),
        )
    elif command == "start":
        worker_start(images=args.output, name=args.name, key=args.ssh_key)
    elif command == "use":
        worker_use(
            images=args.output,
            image=args.image,
            name=args.name,
            backend=args.backend,
            options=WorkerRunOptions(
                key=args.ssh_key,
                temporary_directory=args.archive_temp_dir,
            ),
        )
    elif command == "exec":
        if not args.json:
            return worker_exec(
                images=args.output,
                name=args.name,
                command=args.remote_command,
            )
        result: CommandResult = worker_command(
            images=args.output,
            name=args.name,
            command=args.remote_command,
        )
        stdout.write(
            dumps(
                obj={
                    "command": list(result.command),
                    "return_code": result.return_code,
                    "stdout": result.stdout,
                    "stderr": result.stderr,
                },
                indent=2,
            )
            + "\n",
        )
        return result.return_code
    return 0


def _worker_data_dispatch(*, command: str, args: Namespace) -> int:
    """Dispatch worker transfer and snapshot operations.

    Args:
        command: Parsed subcommand name.
        args: Parsed namespace carrying worker options.

    Returns:
        Always ``0``.

    """
    if command == "upload":
        worker_upload(
            images=args.output,
            name=args.name,
            source=Path(args.source),
            destination=args.destination,
            recursive=args.recursive,
        )
    elif command == "download":
        worker_download(
            images=args.output,
            name=args.name,
            source=args.source,
            destination=Path(args.destination),
            recursive=args.recursive,
        )
    elif command == "snapshot":
        metadata: dict[str, Json] = worker_snapshot(
            images=args.output,
            name=args.name,
            snapshot=args.snapshot,
            replace=args.replace,
        )
        stdout.write(dumps(obj=metadata, indent=2) + "\n")
    elif command == "restore":
        worker_restore(
            images=args.output,
            name=args.name,
            snapshot=args.snapshot,
        )
    elif command == "rekey":
        worker_rekey(
            images=args.output,
            name=args.name,
            public_key=args.public_key,
            private_key=args.private_key,
        )
    elif command == "seal":
        archive: Path = worker_seal(images=args.output, name=args.name)
        stdout.write(f"{archive}\n")
    return 0


def _worker_status_dispatch(*, command: str, args: Namespace) -> int:
    """Dispatch worker stop, listing, log and inspection operations.

    Args:
        command: Parsed subcommand name.
        args: Parsed namespace carrying worker options.

    Returns:
        Always ``0``.

    """
    if command in ("stop", "rm"):
        worker_stop(images=args.output, name=args.name, remove=command == "rm")
    elif command == "prepare":
        stdout.write(f"{worker_base(images=args.output, image=args.image)}\n")
    elif command == "ps":
        worker_ps(images=args.output)
    elif command == "images":
        worker_images(images=args.output)
    elif command == "logs":
        worker_logs(images=args.output, name=args.name)
    else:
        worker_inspect(images=args.output, name=args.name)
    return 0


def _fetch_recovery(*, args: Namespace) -> None:
    """Download, verify and report the Intel macOS recovery image.

    Args:
        args: Parsed namespace carrying the recovery options.

    """
    require_licence(accepted=args.accept_apple_licence)
    fetched: RecoveryImage = fetch_recovery(
        request=RecoveryRequest(board_id=args.board, os_type=args.os),
        directory=media_root(destination=args.output) / "macos",
        name=RecoveryConstants.image_name,
    )
    stdout.write(f"{fetched.image}\n")


def _worker_dispatch(*, command: str, args: Namespace) -> int:
    """Dispatch one worker lifecycle subcommand.

    Args:
        command: Parsed subcommand name.
        args: Parsed namespace carrying worker options.

    Returns:
        The exit status for the ``exec`` command, ``0`` otherwise.

    """
    if command in {"run", "start", "use", "exec"}:
        return _worker_activation_dispatch(command=command, args=args)
    if command in {
        "upload",
        "download",
        "snapshot",
        "restore",
        "rekey",
        "seal",
    }:
        return _worker_data_dispatch(command=command, args=args)
    return _worker_status_dispatch(command=command, args=args)


def _artifact_dispatch(
    *,
    command: str,
    args: Namespace,
    parser: ArgumentParser,
) -> None:
    """Dispatch one image-producing subcommand.

    Args:
        command: Parsed subcommand name.
        args: Parsed namespace carrying options.
        parser: Top-level parser used for errors.

    """
    if command == "export":
        export_main(_argv=args.args)
    elif command == "docker-build":
        docker_bundle(
            job=DockerJob(
                destination=args.output,
                python_version=args.python_version,
                image_name=args.image_name,
                architectures=tuple(args.arch or ("amd64", "arm64")),
                ssh_port=args.ssh_port,
                overwrite=args.overwrite,
                dry_run=args.dry_run,
            ),
        )
    elif command == "build-all":
        build_all(
            destination=args.output,
            qemu_img=_qemu_img(args=args),
            keep_work=args.keep_work,
            ssh_key=args.ssh_key,
        )
        if args.with_docker:
            docker_bundle(job=DockerJob(destination=args.output / "docker"))
    elif command == "refresh":
        _refresh_dispatch(args=args, parser=parser)
    elif command == "registry":
        registry_batch(
            specs=_registry_specs(args=args, parser=parser),
            destination=args.output,
            qemu_img=_qemu_img(args=args),
            keep_work=args.keep_work,
            archive_options=BatchArchiveOptions(ssh_key=args.ssh_key),
        )
    else:
        batch(
            specs=_download_specs(args=args, parser=parser),
            destination=args.output,
            qemu_img=_qemu_img(args=args),
            keep_work=args.keep_work,
            archive_options=BatchArchiveOptions(ssh_key=args.ssh_key),
        )


def main(
    arguments: list[str] | None = None,
    *,
    default_images: Path = Path("images"),
) -> None:
    """Dispatch one artifact subcommand.

    With no arguments, defaults to building all four images into an
    ``images`` directory beside this script.

    Args:
        arguments: Command arguments excluding the executable name. Uses
            ``sys.argv[1:]`` when omitted.
        default_images: Default root for image archives and worker state.

    Raises:
        SystemExit: After worker ``exec`` and error paths complete.

    """
    arguments = argv[1:] if arguments is None else arguments
    if not arguments:
        arguments = [
            "build-all",
            "-o",
            str(object=Path(__file__).resolve().parent / "images"),
        ]
    settings: Settings = SettingsLoader.load()
    args: Namespace = (
        parser := _build_parser(
            default_images=default_images,
            archive_temporary_directory=(
                settings.archives_temporary_directory
            ),
        )
    ).parse_args(args=arguments)
    command: str = args.command
    try:
        if command == "fetch-recovery":
            _fetch_recovery(args=args)
        elif command in Constants.worker_commands:
            raise SystemExit(_worker_dispatch(command=command, args=args))
        else:
            _artifact_dispatch(command=command, args=args, parser=parser)
    except (ExportError, OSError, InvalidFileException) as error:
        parser.error(message=str(object=error))
