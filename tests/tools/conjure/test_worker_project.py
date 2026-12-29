"""Declarative Conjure image-project orchestration tests."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest

from tools.conjure import worker_project
from tools.conjure.archive_chunks import ArchiveMetadata, ChunkedArchive
from tools.conjure.models import CommandResult
from tools.conjure.qemu_images import DownloadSpec, ExportError, RegistrySpec
from tools.conjure.windows_images import WindowsIsoSource
from tools.conjure.worker_project import (
    DockerImageRequest,
    ProjectResult,
    ProvisionSpec,
    QemuImageRequest,
    WindowsRegistrySource,
    WorkerProject,
    build_project,
)

from .helpers import expect

if TYPE_CHECKING:
    from pathlib import Path


def _registry(*, name: str, architecture: str) -> RegistrySpec:
    """Create one stable registry source declaration.

    Args:
        name: Output image name.
        architecture: Registry guest architecture.

    Returns:
        Stable source coordinates.

    """
    return RegistrySpec(
        name=name,
        registry="bento",
        box="ubuntu-26.04",
        version="202606.01.0",
        provider="utm",
        architecture=architecture,
    )


def test_project_groups_sources_and_returns_archives(tmp_path: Path) -> None:
    """A declaration delegates acquisition and reports ordered outputs.

    Args:
        tmp_path: Isolated project workspace.

    """
    project: WorkerProject = WorkerProject(
        destination=tmp_path / "images",
        qemu_images=(
            QemuImageRequest(
                source=_registry(name="linux-arm64", architecture="arm64"),
            ),
            QemuImageRequest(
                source=DownloadSpec(
                    name="windows-arm64",
                    url="https://example.invalid/windows-arm64.zip",
                ),
            ),
        ),
        docker_images=(DockerImageRequest(architectures=("arm64",)),),
    )
    qemu_outputs: tuple[Path, ...] = (
        project.destination / "qemu" / "linux" / "linux-arm64-qemu.tar.xz",
        project.destination / "qemu" / "windows" / "windows-arm64-qemu.tar.xz",
    )
    docker_outputs: tuple[Path, ...] = (
        project.destination / "docker" / "linux" / "linux-arm64-docker.tar",
    )
    with (
        patch.object(
            target=worker_project,
            attribute="registry_batch",
        ) as registry_batch,
        patch.object(target=worker_project, attribute="batch") as direct_batch,
        patch.object(
            target=worker_project,
            attribute="_provision_qemu",
            side_effect=qemu_outputs,
        ),
        patch.object(
            target=worker_project,
            attribute="_build_docker",
            return_value=docker_outputs,
        ),
    ):
        result: ProjectResult = build_project(project=project)
    expect(actual=result.qemu_archives, expected=qemu_outputs)
    expect(actual=result.docker_archives, expected=docker_outputs)
    expect(actual=registry_batch.call_count, expected=1)
    expect(actual=direct_batch.call_count, expected=1)


def test_provision_rotates_key_checks_python_and_seals(tmp_path: Path) -> None:
    """Provisioning mechanics stay inside Conjure, not the declaration.

    Args:
        tmp_path: Isolated project workspace.

    """
    destination: Path = tmp_path / "images"
    base: Path = (
        destination.parent
        / "sources"
        / "workers"
        / "linux"
        / "linux-arm64-qemu"
        / "base"
    )
    private_key: Path = base / "ssh" / "id_ed25519"
    public_key: Path = private_key.with_suffix(suffix=".pub")
    public_key.parent.mkdir(parents=True)
    private_key.write_text(data="private", encoding="utf-8")
    public_key.write_text(data="public", encoding="utf-8")
    request: QemuImageRequest = QemuImageRequest(
        source=_registry(name="linux-arm64", architecture="arm64"),
        provisioning=ProvisionSpec(),
        bootstrap_identity=tmp_path / "bootstrap-key",
    )
    project: WorkerProject = WorkerProject(
        destination=destination,
        qemu_images=(request,),
    )
    failed: CommandResult = CommandResult(
        command=("python3 --version",),
        return_code=127,
        stdout="",
        stderr="missing",
    )
    passed: CommandResult = CommandResult(
        command=("python3 --version",),
        return_code=0,
        stdout="Python 3.13.0\n",
        stderr="",
    )
    archive: Path = destination / "qemu" / "linux" / "linux-arm64-qemu.tar.xz"
    with (
        patch.object(target=worker_project, attribute="_build_qemu"),
        patch.object(
            target=worker_project,
            attribute="_build_docker",
            return_value=(),
        ),
        patch.object(target=worker_project, attribute="worker_use") as use,
        patch.object(
            target=worker_project,
            attribute="worker_base",
            return_value=base,
        ),
        patch.object(target=worker_project, attribute="worker_rekey") as rekey,
        patch.object(
            target=worker_project,
            attribute="worker_command",
            side_effect=(passed, failed, passed, passed),
        ) as command,
        patch.object(
            target=worker_project,
            attribute="worker_snapshot",
        ) as snapshot,
        patch.object(
            target=worker_project,
            attribute="worker_seal",
            return_value=archive,
        ) as seal,
        patch.object(target=worker_project, attribute="worker_adopt") as adopt,
    ):
        result: ProjectResult = build_project(project=project)
    expect(actual=result.qemu_archives, expected=(archive,))
    expect(actual=use.call_count, expected=1)
    expect(actual=rekey.call_count, expected=1)
    expect(actual=command.call_count, expected=4)
    expect(actual=snapshot.call_count, expected=1)
    expect(actual=seal.call_count, expected=1)
    expect(actual=adopt.call_count, expected=1)


def test_project_rejects_duplicate_qemu_names(tmp_path: Path) -> None:
    """Each declarative QEMU output name is unique.

    Args:
        tmp_path: Isolated project workspace.

    """
    source: RegistrySpec = _registry(name="linux-arm64", architecture="arm64")
    with pytest.raises(
        expected_exception=ValueError,
        match="QEMU image request names must be unique",
    ):
        _ = WorkerProject(
            destination=tmp_path,
            qemu_images=(
                QemuImageRequest(source=source),
                QemuImageRequest(source=source),
            ),
        )


def test_project_partitions_all_generated_archives(tmp_path: Path) -> None:
    """One declaration partitions QEMU and Docker outputs identically.

    Args:
        tmp_path: Isolated project workspace.

    """
    destination: Path = tmp_path / "images"
    qemu_archive: Path = (
        destination / "qemu" / "linux" / "linux-arm64-qemu.tar.xz"
    )
    docker_archive: Path = (
        destination / "docker" / "linux" / "linux-arm64-docker.tar"
    )
    qemu_archive.parent.mkdir(parents=True)
    docker_archive.parent.mkdir(parents=True)
    qemu_archive.write_bytes(data=b"qemu-archive")
    docker_archive.write_bytes(data=b"docker-archive")
    project: WorkerProject = WorkerProject(
        destination=destination,
        qemu_images=(
            QemuImageRequest(
                source=_registry(name="linux-arm64", architecture="arm64"),
            ),
        ),
        docker_images=(DockerImageRequest(architectures=("arm64",)),),
        archive_chunk_size=4,
    )
    with (
        patch.object(target=worker_project, attribute="_build_qemu"),
        patch.object(
            target=worker_project,
            attribute="_provision_qemu",
            return_value=qemu_archive,
        ),
        patch.object(
            target=worker_project,
            attribute="_build_docker",
            return_value=(docker_archive,),
        ),
    ):
        result: ProjectResult = build_project(project=project)
    qemu_chunks: Path = qemu_archive.with_name(
        name=qemu_archive.name + ".chunks",
    )
    docker_chunks: Path = docker_archive.with_name(
        name=docker_archive.name + ".chunks",
    )
    expect(actual=result.qemu_archives, expected=(qemu_chunks,))
    expect(actual=result.docker_archives, expected=(docker_chunks,))
    qemu_metadata: ArchiveMetadata | None = ChunkedArchive(
        path=qemu_chunks,
    ).metadata
    docker_metadata: ArchiveMetadata | None = ChunkedArchive(
        path=docker_chunks,
    ).metadata
    expect(
        actual=None if qemu_metadata is None else qemu_metadata.chunk_count,
        expected=3,
    )
    expect(
        actual=(
            None if docker_metadata is None else docker_metadata.chunk_count
        ),
        expected=4,
    )
    expect(actual=qemu_archive.exists(), expected=False)
    expect(actual=docker_archive.exists(), expected=False)


def test_project_rejects_invalid_chunk_size(tmp_path: Path) -> None:
    """Chunk sizing is validated in the declarative project boundary.

    Args:
        tmp_path: Isolated project workspace.

    """
    with pytest.raises(expected_exception=ValueError, match="positive"):
        _ = WorkerProject(destination=tmp_path, archive_chunk_size=0)


def test_windows_discovery_and_docker_build_are_native(tmp_path: Path) -> None:
    """Conjure resolves Windows and creates Docker archives from declarations.

    Args:
        tmp_path: Isolated project workspace.

    """
    windows: RegistrySpec = _registry(
        name="windows-arm64",
        architecture="arm64",
    )
    qemu_archives: Path = tmp_path / "qemu"
    docker_archives: Path = tmp_path / "docker"
    project: WorkerProject = WorkerProject(
        destination=tmp_path,
        qemu_archive_directory=qemu_archives,
        docker_archive_directory=docker_archives,
        qemu_images=(
            QemuImageRequest(
                source=WindowsRegistrySource(architecture="arm64"),
            ),
        ),
        docker_images=(DockerImageRequest(architectures=("arm64",)),),
    )
    qemu_archive: Path = (
        qemu_archives / "windows" / "windows-arm64-qemu.tar.xz"
    )
    docker_archive: Path = docker_archives / "linux" / "linux-arm64-docker.tar"
    with (
        patch.object(
            target=worker_project,
            attribute="discover_windows",
            return_value=windows,
        ) as discovery,
        patch.object(
            target=worker_project,
            attribute="registry_batch",
        ) as registry,
        patch.object(
            target=worker_project,
            attribute="docker_bundle",
            return_value=(docker_archive,),
        ) as docker,
        patch.object(
            target=worker_project,
            attribute="which",
            return_value="qemu-img",
        ),
    ):
        result: ProjectResult = build_project(project=project)
    expect(actual=result.qemu_archives, expected=(qemu_archive,))
    expect(actual=result.docker_archives, expected=(docker_archive,))
    discovery.assert_called_once_with(architecture="arm64")
    registry.assert_called_once_with(
        specs=(windows,),
        destination=tmp_path.resolve(),
        qemu_img="qemu-img",
        keep_work=False,
        archive_options=worker_project.BatchArchiveOptions(
            directory=(qemu_archives / "windows").resolve(),
        ),
    )
    docker.assert_called_once_with(
        job=worker_project.DockerJob(
            destination=(docker_archives / "linux").resolve(),
            sources=(
                tmp_path.resolve().parent / "sources" / "docker" / "linux"
            ),
            python_version="3.13",
            image_name="exactus-python-ssh",
            architectures=("arm64",),
            ssh_port=2222,
            overwrite=False,
        ),
    )


def test_select_images_narrows_the_project(tmp_path: Path) -> None:
    """Named images are kept in declaration order and others are dropped.

    Args:
        tmp_path: Isolated project workspace.

    """
    project: WorkerProject = WorkerProject(
        destination=tmp_path,
        qemu_images=(
            QemuImageRequest(
                source=_registry(name="linux-arm64", architecture="arm64"),
            ),
            QemuImageRequest(
                source=_registry(name="linux-amd64", architecture="amd64"),
            ),
        ),
        docker_images=(DockerImageRequest(architectures=("arm64",)),),
    )
    one: WorkerProject = worker_project.select_images(
        project=project,
        names=("linux-amd64",),
    )
    expect(
        actual=tuple(item.name for item in one.qemu_images),
        expected=("linux-amd64",),
    )
    expect(actual=one.docker_images, expected=())
    both: WorkerProject = worker_project.select_images(
        project=project,
        names=("docker", "linux-arm64"),
    )
    expect(
        actual=tuple(item.name for item in both.qemu_images),
        expected=("linux-arm64",),
    )
    expect(actual=both.docker_images, expected=project.docker_images)
    expect(
        actual=worker_project.select_images(project=project, names=()),
        expected=project,
    )


def test_select_images_rejects_unknown_names(tmp_path: Path) -> None:
    """An unknown image fails clearly and lists the valid choices.

    Args:
        tmp_path: Isolated project workspace.

    """
    project: WorkerProject = WorkerProject(
        destination=tmp_path,
        qemu_images=(
            QemuImageRequest(
                source=_registry(name="linux-arm64", architecture="arm64"),
            ),
        ),
    )
    with pytest.raises(
        expected_exception=ExportError,
        match=r"Unknown image windows-x.*linux-arm64",
    ):
        _ = worker_project.select_images(project=project, names=("windows-x",))


def _provisioned(
    *,
    tmp_path: Path,
    spec: ProvisionSpec,
) -> tuple[WorkerProject, Path]:
    """Build a one-image project and the archive its sealing returns.

    Args:
        tmp_path: Isolated project workspace.
        spec: Capabilities the guest must demonstrate.

    Returns:
        The project and the sealed archive path.

    """
    destination: Path = tmp_path / "images"
    project: WorkerProject = WorkerProject(
        destination=destination,
        qemu_images=(
            QemuImageRequest(
                source=_registry(name="linux-arm64", architecture="arm64"),
                provisioning=spec,
            ),
        ),
    )
    return (
        project,
        destination / "qemu" / "linux" / "linux-arm64-qemu.tar.xz",
    )


def test_ssh_check_uses_the_guest_specific_command(tmp_path: Path) -> None:
    """A guest without ``true`` proves SSH with its own command.

    Args:
        tmp_path: Isolated project workspace.

    """
    project, archive = _provisioned(
        tmp_path=tmp_path,
        spec=ProvisionSpec(
            rotate_ssh_key=False,
            require_python=False,
            ssh_check_command="cmd /c exit 0",
        ),
    )
    passed: CommandResult = CommandResult(
        command=("cmd /c exit 0",),
        return_code=0,
        stdout="",
        stderr="",
    )
    with (
        patch.object(target=worker_project, attribute="_build_qemu"),
        patch.object(
            target=worker_project,
            attribute="_build_docker",
            return_value=(),
        ),
        patch.object(target=worker_project, attribute="worker_use"),
        patch.object(
            target=worker_project,
            attribute="worker_base",
            return_value=tmp_path,
        ),
        patch.object(
            target=worker_project,
            attribute="worker_command",
            return_value=passed,
        ) as command,
        patch.object(target=worker_project, attribute="worker_snapshot"),
        patch.object(
            target=worker_project,
            attribute="worker_seal",
            return_value=archive,
        ),
        patch.object(target=worker_project, attribute="worker_stop") as stop,
        patch.object(target=worker_project, attribute="worker_adopt"),
    ):
        _ = build_project(project=project)
    expect(
        actual=command.call_args.kwargs["command"],
        expected="cmd /c exit 0",
    )
    expect(actual=stop.call_count, expected=0)


def test_failed_provisioning_removes_the_worker(tmp_path: Path) -> None:
    """A failure never leaves the provisioning VM running.

    Args:
        tmp_path: Isolated project workspace.

    """
    project, _ = _provisioned(
        tmp_path=tmp_path,
        spec=ProvisionSpec(rotate_ssh_key=False, require_python=False),
    )
    with (
        patch.object(target=worker_project, attribute="_build_qemu"),
        patch.object(target=worker_project, attribute="worker_use"),
        patch.object(
            target=worker_project,
            attribute="worker_base",
            return_value=tmp_path,
        ),
        patch.object(
            target=worker_project,
            attribute="worker_command",
            side_effect=ExportError("ssh check failed"),
        ),
        patch.object(target=worker_project, attribute="worker_stop") as stop,
        pytest.raises(expected_exception=ExportError, match="ssh check"),
    ):
        _ = build_project(project=project)
    stop.assert_called_once_with(
        images=project.destination,
        name="prepare-linux-arm64",
        remove=True,
    )


def _windows_request(*, tmp_path: Path) -> QemuImageRequest:
    """Declare a Windows ISO image that needs no provisioning.

    Args:
        tmp_path: Isolated project workspace.

    Returns:
        The image request.

    """
    return QemuImageRequest(
        source=WindowsIsoSource(
            iso=tmp_path / "windows.iso",
            architecture="arm64",
            image_index=3,
            sha256="0" * 64,
            python_installer_url="https://example.invalid/python.exe",
            language="en-GB",
        ),
    )


def test_complete_unpartitioned_archive_is_resumed(tmp_path: Path) -> None:
    """The multi-hour installation is skipped when its archive exists.

    Args:
        tmp_path: Isolated project workspace.

    """
    destination: Path = tmp_path / "images"
    archive: Path = (
        destination / "qemu" / "windows" / "windows-arm64-qemu.tar.xz"
    )
    archive.parent.mkdir(parents=True)
    archive.write_bytes(data=b"complete")
    project: WorkerProject = WorkerProject(
        destination=destination,
        qemu_images=(_windows_request(tmp_path=tmp_path),),
    )
    with (
        patch.object(
            target=worker_project,
            attribute="build_windows_iso_image",
        ) as install,
        patch.object(target=worker_project, attribute="_build_docker"),
        patch.object(
            target=worker_project,
            attribute="_provision_qemu",
            return_value=archive,
        ),
    ):
        _ = build_project(project=project)
    expect(actual=install.call_count, expected=0)
    archive.unlink()
    with (
        patch.object(
            target=worker_project,
            attribute="build_windows_iso_image",
        ) as install,
        patch.object(target=worker_project, attribute="_build_docker"),
        patch.object(
            target=worker_project,
            attribute="_provision_qemu",
            return_value=archive,
        ),
    ):
        _ = build_project(project=project)
    expect(actual=install.call_count, expected=1)


def test_provisioned_bases_are_adopted_after_partitioning(
    tmp_path: Path,
) -> None:
    """Only provisioned images are adopted, once their archive is final.

    Args:
        tmp_path: Isolated project workspace.

    """
    destination: Path = tmp_path / "images"
    project: WorkerProject = WorkerProject(
        destination=destination,
        qemu_images=(
            QemuImageRequest(
                source=_registry(name="linux-arm64", architecture="arm64"),
                provisioning=ProvisionSpec(),
            ),
            QemuImageRequest(
                source=_registry(name="linux-amd64", architecture="amd64"),
            ),
        ),
    )
    order: list[str] = []

    def partitioned(**_: object) -> tuple[Path, ...]:
        """Record that archives were partitioned.

        Args:
            **_: Ignored partitioning arguments.

        Returns:
            No archives.

        """
        order.append("partition")
        return ()

    def adopted(**kwargs: object) -> None:
        """Record which image was adopted.

        Args:
            **kwargs: Adoption arguments.

        """
        order.append(f"adopt:{kwargs['image']}")

    with (
        patch.object(target=worker_project, attribute="_build_qemu"),
        patch.object(
            target=worker_project,
            attribute="_build_docker",
            return_value=(),
        ),
        patch.object(
            target=worker_project,
            attribute="_provision_qemu",
            return_value=destination / "archive.tar.xz",
        ),
        patch.object(
            target=worker_project,
            attribute="_partition_outputs",
            side_effect=partitioned,
        ),
        patch.object(
            target=worker_project,
            attribute="worker_adopt",
            side_effect=adopted,
        ),
    ):
        _ = build_project(project=project)
    expect(
        actual=order,
        expected=["partition", "partition", "adopt:linux-arm64"],
    )
