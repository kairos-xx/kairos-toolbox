#!/usr/bin/env python3
"""Declarative image pipeline for Conjure QEMU and Docker workers."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from dataclasses import replace
from importlib import import_module
from json import dumps, loads
from pathlib import Path
from sys import argv, path, stdout
from typing import TYPE_CHECKING, Final, final

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import ModuleType

    from tools.conjure.qemu_cli import export_main
    from tools.conjure.qemu_images import (
        Asset,
        DockerJob,
        DownloadSpec,
        ExportError,
        ExportJob,
        Json,
        Plist,
        RegistrySpec,
        Vm,
        api_json,
        batch,
        build_all,
        config_for_batch,
        convert,
        detect_identity,
        discover_windows,
        docker_bundle,
        download,
        export,
        extract_artifact,
        http_get,
        http_json,
        jsonify,
        launcher,
        qformat,
        refresh,
        registry_batch,
        resolve_registry,
        scalar,
        sha,
        verify_checksum,
        zstd_ok,
    )
    from tools.conjure.qemu_workers import (
        QemuLaunch,
        find_worker,
        spawn_docker,
        spawn_qemu,
        ssh_argv,
        ssh_ready,
        state_load,
        worker_alive,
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
        worker_root,
        worker_run,
        worker_seal,
        worker_snapshot,
        worker_start,
        worker_stop,
        worker_upload,
        worker_use,
    )
    from tools.conjure.settings import Settings, SettingsLoader
    from tools.conjure.windows_images import (
        WindowsBuildOptions,
        WindowsIsoSource,
    )
    from tools.conjure.worker_project import (
        DockerImageRequest,
        ProjectResult,
        ProvisionSpec,
        QemuImageRequest,
        WindowsRegistrySource,
        WorkerProject,
        build_project,
        select_images,
    )


@final
class Table:
    """Group module-level constants.

    Attributes:
        root: Repository root inserted into ``sys.path`` so ``tools`` resolves
            when this file is executed directly from ``tools_pipelines``.

    """

    root: Final[Path] = Path(__file__).resolve().parents[2]


if str(object=Table.root) not in path:
    path.insert(0, str(object=Table.root))
if not TYPE_CHECKING:
    _qi: Final[ModuleType] = import_module(name="tools.conjure.qemu_images")
    _qw: Final[ModuleType] = import_module(name="tools.conjure.qemu_workers")
    _qc: Final[ModuleType] = import_module(name="tools.conjure.qemu_cli")
    _wp: Final[ModuleType] = import_module(name="tools.conjure.worker_project")
    _wi: Final[ModuleType] = import_module(name="tools.conjure.windows_images")
    _settings: Final[ModuleType] = import_module(name="tools.conjure.settings")
    Asset: type = _qi.Asset
    DockerImageRequest: type = _wp.DockerImageRequest
    DockerJob: type = _qi.DockerJob
    DownloadSpec: type = _qi.DownloadSpec
    ExportError: type = _qi.ExportError
    ExportJob: type = _qi.ExportJob
    Json: type = _qi.Json
    Plist: type = _qi.Plist
    ProjectResult: type = _wp.ProjectResult
    ProvisionSpec: type = _wp.ProvisionSpec
    QemuImageRequest: type = _wp.QemuImageRequest
    QemuLaunch: type = _qw.QemuLaunch
    RegistrySpec: type = _qi.RegistrySpec
    Vm: type = _qi.Vm
    WindowsRegistrySource: type = _wp.WindowsRegistrySource
    WindowsBuildOptions: type = _wi.WindowsBuildOptions
    WindowsIsoSource: type = _wi.WindowsIsoSource
    Settings: type = _settings.Settings
    SettingsLoader: type = _settings.SettingsLoader
    WorkerProject: type = _wp.WorkerProject
    api_json: Callable[..., object] = _qi.api_json
    batch: Callable[..., object] = _qi.batch
    build_all: Callable[..., object] = _qi.build_all
    build_project: Callable[..., object] = _wp.build_project
    select_images: Callable[..., object] = _wp.select_images
    config_for_batch: Callable[..., object] = _qi.config_for_batch
    convert: Callable[..., object] = _qi.convert
    detect_identity: Callable[..., object] = _qi.detect_identity
    discover_windows: Callable[..., object] = _qi.discover_windows
    docker_bundle: Callable[..., object] = _qi.docker_bundle
    download: Callable[..., object] = _qi.download
    export: Callable[..., object] = _qi.export
    export_main: Callable[..., object] = _qc.export_main
    extract_artifact: Callable[..., object] = _qi.extract_artifact
    find_worker: Callable[..., object] = _qw.find_worker
    http_get: Callable[..., object] = _qi.http_get
    http_json: Callable[..., object] = _qi.http_json
    jsonify: Callable[..., object] = _qi.jsonify
    launcher: Callable[..., object] = _qi.launcher
    qformat: Callable[..., object] = _qi.qformat
    refresh: Callable[..., object] = _qi.refresh
    registry_batch: Callable[..., object] = _qi.registry_batch
    resolve_registry: Callable[..., object] = _qi.resolve_registry
    scalar: Callable[..., object] = _qi.scalar
    sha: Callable[..., object] = _qi.sha
    spawn_docker: Callable[..., object] = _qw.spawn_docker
    spawn_qemu: Callable[..., object] = _qw.spawn_qemu
    ssh_ready: Callable[..., object] = _qw.ssh_ready
    worker_base: Callable[..., object] = _qw.worker_base
    worker_root: Callable[..., object] = _qw.worker_root
    ssh_argv: Callable[..., object] = _qw.ssh_argv
    state_load: Callable[..., object] = _qw.state_load
    verify_checksum: Callable[..., object] = _qi.verify_checksum
    worker_alive: Callable[..., object] = _qw.worker_alive
    worker_command: Callable[..., object] = _qw.worker_command
    worker_download: Callable[..., object] = _qw.worker_download
    worker_exec: Callable[..., object] = _qw.worker_exec
    worker_images: Callable[..., object] = _qw.worker_images
    worker_inspect: Callable[..., object] = _qw.worker_inspect
    worker_logs: Callable[..., object] = _qw.worker_logs
    worker_ps: Callable[..., object] = _qw.worker_ps
    worker_rekey: Callable[..., object] = _qw.worker_rekey
    worker_restore: Callable[..., object] = _qw.worker_restore
    worker_run: Callable[..., object] = _qw.worker_run
    worker_seal: Callable[..., object] = _qw.worker_seal
    worker_snapshot: Callable[..., object] = _qw.worker_snapshot
    worker_start: Callable[..., object] = _qw.worker_start
    worker_stop: Callable[..., object] = _qw.worker_stop
    worker_upload: Callable[..., object] = _qw.worker_upload
    worker_use: Callable[..., object] = _qw.worker_use
    zstd_ok: Callable[..., object] = _qi.zstd_ok
__all__: Final[tuple[str, ...]] = (
    "ARCHIVE_CHUNK_SIZE",
    "DOCKER_ARCHIVES",
    "IMAGES",
    "LINUX",
    "PROJECT",
    "QEMU_ARCHIVES",
    "VAGRANT_BOOTSTRAP_IDENTITY",
    "WINDOWS",
    "Asset",
    "Constants",
    "DockerImageRequest",
    "DockerJob",
    "DownloadSpec",
    "ExportError",
    "ExportJob",
    "Json",
    "Plist",
    "ProjectResult",
    "ProvisionSpec",
    "QemuImageRequest",
    "QemuLaunch",
    "RegistrySpec",
    "Vm",
    "WindowsBuildOptions",
    "WindowsIsoSource",
    "WindowsRegistrySource",
    "WorkerProject",
    "api_json",
    "batch",
    "build",
    "build_all",
    "build_project",
    "config_for_batch",
    "convert",
    "detect_identity",
    "discover_windows",
    "docker_bundle",
    "download",
    "dumps",
    "export",
    "export_main",
    "extract_artifact",
    "find_worker",
    "http_get",
    "http_json",
    "jsonify",
    "launcher",
    "loads",
    "main",
    "qformat",
    "refresh",
    "registry_batch",
    "resolve_registry",
    "scalar",
    "sha",
    "spawn_docker",
    "spawn_qemu",
    "ssh_argv",
    "ssh_ready",
    "state_load",
    "verify_checksum",
    "worker_alive",
    "worker_base",
    "worker_command",
    "worker_download",
    "worker_exec",
    "worker_images",
    "worker_inspect",
    "worker_logs",
    "worker_ps",
    "worker_rekey",
    "worker_restore",
    "worker_root",
    "worker_run",
    "worker_seal",
    "worker_snapshot",
    "worker_start",
    "worker_stop",
    "worker_upload",
    "worker_use",
    "zstd_ok",
)


@final
class Constants:
    """Group module-level constants.

    Attributes:
        artifacts: Grouped module constant.
        images: Grouped module constant.
        sources: Grouped module constant.
        installers: Grouped module constant.
        windows_isos: Grouped module constant.
        windows_installers: Grouped module constant.
        windows_arm64: Grouped module constant.
        windows_amd64: Grouped module constant.
        archive_chunk_size: Grouped module constant.
        qemu_archives: Grouped module constant.
        docker_archives: Grouped module constant.
        vagrant_bootstrap_identity: Grouped module constant.
        linux: Grouped module constant.
        windows: Grouped module constant.
        project: Grouped module constant.

    """

    artifacts: Final[Path] = (
        Table.root / "artifacts" / "tools_pipelines" / "conjure"
    )
    images: Final[Path] = artifacts / "images"
    sources: Final[Path] = artifacts / "sources"
    installers: Final[Path] = artifacts / "installers"
    windows_isos: Final[Path] = sources / "iso" / "windows"
    windows_installers: Final[Path] = installers / "windows"
    windows_arm64: Final[str] = "windows-arm64-qemu"
    windows_amd64: Final[str] = "windows-amd64-qemu"
    archive_chunk_size: Final[int] = 64 * 1024 * 1024
    qemu_archives: Final[Path] = images / "qemu"
    docker_archives: Final[Path] = images / "docker"
    vagrant_bootstrap_identity: Final[Path] = (
        Table.root / "dev" / "images" / "bootstrap" / "vagrant-rsa"
    )
    linux: Final[ProvisionSpec] = ProvisionSpec(
        require_ssh=True,
        rotate_ssh_key=True,
        require_python=True,
        python_check_command="python3 --version",
        python_install_command=(
            "sudo apt-get update && sudo apt-get install -y python3"
        ),
    )
    windows: Final[ProvisionSpec] = ProvisionSpec(
        require_ssh=True,
        ssh_check_command="cmd /c exit 0",
        rotate_ssh_key=False,
        require_python=True,
        python_check_command="python --version",
        python_install_command=None,
    )
    project: Final[WorkerProject] = WorkerProject(
        destination=images,
        qemu_archive_directory=qemu_archives,
        docker_archive_directory=docker_archives,
        archive_chunk_size=archive_chunk_size,
        qemu_images=(
            QemuImageRequest(
                source=RegistrySpec(
                    registry="bento",
                    box="ubuntu-26.04",
                    version="202606.01.0",
                    provider="utm",
                    architecture="arm64",
                    name="linux-arm64",
                ),
                provisioning=linux,
                bootstrap_identity=vagrant_bootstrap_identity,
            ),
            QemuImageRequest(
                source=RegistrySpec(
                    registry="bento",
                    box="ubuntu-26.04",
                    version="202606.01.0",
                    provider="utm",
                    architecture="amd64",
                    name="linux-amd64",
                ),
                provisioning=linux,
                bootstrap_identity=vagrant_bootstrap_identity,
            ),
            QemuImageRequest(
                source=WindowsIsoSource(
                    iso=windows_isos / f"{windows_arm64}.iso",
                    architecture="arm64",
                    image_index=3,
                    sha256=(
                        "500bcb6f272b7c455156470ea06816f558f13b885723f84ee9eab"
                        "7534c7dee61"
                    ),
                    python_installer_url=(
                        "https://www.python.org/ftp/python/3.13.9/python-3.13."
                        "9-arm64.exe"
                    ),
                    language="en-GB",
                    product_key="VK7JG-NPHTM-C97JM-9MPGT-3V66T",
                    driver_iso=windows_isos / f"{windows_arm64}-drivers.iso",
                    python_installer=windows_installers
                    / f"{windows_arm64}.exe",
                ),
                provisioning=windows,
            ),
            QemuImageRequest(
                source=WindowsIsoSource(
                    iso=windows_isos / f"{windows_amd64}.iso",
                    architecture="amd64",
                    image_index=1,
                    sha256=(
                        "2cee70bd183df42b92a2e0da08cc2bb7a2a9ce3a3841955a012c0"
                        "f77aeb3cb29"
                    ),
                    python_installer_url=(
                        "https://www.python.org/ftp/python/3.13.9/python-3.13."
                        "9-amd64.exe"
                    ),
                    language="en-US",
                    python_installer=windows_installers
                    / f"{windows_amd64}.exe",
                ),
                provisioning=windows,
            ),
        ),
        docker_images=(
            DockerImageRequest(
                architectures=("arm64", "amd64"),
                python_version="3.13",
                image_name="exactus-python-ssh",
            ),
        ),
    )


ARCHIVE_CHUNK_SIZE: Final[int] = Constants.archive_chunk_size
DOCKER_ARCHIVES: Final[Path] = Constants.docker_archives
IMAGES: Final[Path] = Constants.images
LINUX: Final[ProvisionSpec] = Constants.linux
PROJECT: Final[WorkerProject] = Constants.project
VAGRANT_BOOTSTRAP_IDENTITY: Final[Path] = Constants.vagrant_bootstrap_identity
QEMU_ARCHIVES: Final[Path] = Constants.qemu_archives
WINDOWS: Final[ProvisionSpec] = Constants.windows


def build(
    *,
    windows_options: WindowsBuildOptions | None = None,
    images: tuple[str, ...] = (),
) -> ProjectResult:
    """Build the requested images through Conjure's native pipeline.

    Args:
        windows_options: Optional unattended Windows build overrides.
        images: Image names to build, such as ``windows-arm64``, plus
            ``docker`` for the Docker family. Empty builds everything.

    Returns:
        Final image archive paths.

    """
    settings: Settings = SettingsLoader.load(
        pyproject=Table.root / "pyproject.toml",
    )
    selected: WindowsBuildOptions = windows_options or WindowsBuildOptions(
        memory_mib=settings.windows_memory_mib,
        cpu_cores=settings.windows_cpu_cores,
        disk_size=settings.windows_disk_size,
        install_timeout_seconds=settings.windows_install_timeout_seconds,
        temporary_directory=settings.windows_temporary_directory,
        answer_template=settings.windows_answer_template,
        provision_template=settings.windows_provision_template,
    )
    return build_project(
        project=replace(
            select_images(project=Constants.project, names=images),
            windows_options=selected,
        ),
    )


def _build_arguments(
    *,
    arguments: list[str],
) -> tuple[WindowsBuildOptions, tuple[str, ...]]:
    """Parse CLI overrides for ``build-project``.

    Args:
        arguments: Command-line arguments following ``build-project``.

    Returns:
        Merged Windows build options and the selected image names.

    """
    parser: ArgumentParser = ArgumentParser(prog="build-project")
    parser.add_argument(
        "--image",
        action="append",
        default=[],
        help="Build only this image (repeatable); default builds all.",
    )
    parser.add_argument("--windows-memory-mib", type=int)
    parser.add_argument("--windows-cpu-cores", type=int)
    parser.add_argument("--windows-disk-size")
    parser.add_argument("--windows-install-timeout", type=float)
    parser.add_argument("--windows-temp-dir", type=Path)
    parser.add_argument("--windows-answer-template", type=Path)
    parser.add_argument("--windows-provision-template", type=Path)
    parsed: Namespace = parser.parse_args(args=arguments)
    settings: Settings = SettingsLoader.load(
        pyproject=Table.root / "pyproject.toml",
        overrides={
            "windows_memory_mib": parsed.windows_memory_mib,
            "windows_cpu_cores": parsed.windows_cpu_cores,
            "windows_disk_size": parsed.windows_disk_size,
            "windows_install_timeout_seconds": parsed.windows_install_timeout,
            "windows_temporary_directory": parsed.windows_temp_dir,
            "windows_answer_template": parsed.windows_answer_template,
            "windows_provision_template": parsed.windows_provision_template,
        },
    )
    options: WindowsBuildOptions = WindowsBuildOptions(
        memory_mib=settings.windows_memory_mib,
        cpu_cores=settings.windows_cpu_cores,
        disk_size=settings.windows_disk_size,
        install_timeout_seconds=settings.windows_install_timeout_seconds,
        temporary_directory=settings.windows_temporary_directory,
        answer_template=settings.windows_answer_template,
        provision_template=settings.windows_provision_template,
    )
    return (options, tuple(parsed.image))


def main(arguments: list[str] | None = None) -> None:
    """Build the declared project or dispatch the Conjure worker CLI.

    Args:
        arguments: Command arguments excluding the executable name. Uses
            ``sys.argv[1:]`` when omitted. An empty list or ``build-project``
            builds the embedded declarative project.

    Raises:
        SystemExit: On argparse errors and worker ``exec`` completion.

    """
    selected: list[str] = argv[1:] if arguments is None else arguments
    if not selected or selected[0] == "build-project":
        result: ProjectResult
        if len(selected) <= 1:
            result = build()
        else:
            windows_options, images = _build_arguments(arguments=selected[1:])
            result = build(windows_options=windows_options, images=images)
        payload: dict[str, list[str]] = {
            "docker_archives": [
                str(object=archive) for archive in result.docker_archives
            ],
            "qemu_archives": [
                str(object=archive) for archive in result.qemu_archives
            ],
        }
        _ = stdout.write(dumps(obj=payload, indent=2, sort_keys=True) + "\n")
        return
    import_module(name="tools.conjure.qemu_cli").main(
        arguments=selected,
        default_images=Constants.images,
    )


if __name__ == "__main__":
    main()
