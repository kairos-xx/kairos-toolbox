"""Declarative image acquisition, provisioning and archive production."""

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass, field, replace
from platform import machine as host_machine
from platform import system as host_system
from shutil import which
from sys import stdout
from typing import TYPE_CHECKING, Final, Literal, final

from tools.conjure.archive_chunks import partition_archive, resolve_archive
from tools.conjure.qemu_images import (
    BatchArchiveOptions,
    DockerJob,
    DownloadSpec,
    ExportError,
    RegistrySpec,
    batch,
    discover_windows,
    docker_bundle,
    registry_batch,
)
from tools.conjure.qemu_workers import (
    WorkerRunOptions,
    docker_sources,
    os_family,
    worker_adopt,
    worker_base,
    worker_command,
    worker_rekey,
    worker_seal,
    worker_snapshot,
    worker_stop,
    worker_use,
)
from tools.conjure.windows_images import (
    WindowsBuildOptions,
    WindowsIsoSource,
    build_windows_iso_image,
)

if TYPE_CHECKING:
    from pathlib import Path

    from tools.conjure.models import CommandResult
type DockerArchitecture = Literal["amd64", "arm64"]
type QemuArchitecture = Literal["amd64", "arm64"]


@dataclass(frozen=True, slots=True, kw_only=True)
class WindowsRegistrySource:
    """Declare discovery of one current public Windows UTM artifact.

    Attributes:
        architecture: Required Windows CPU architecture.

    """

    architecture: QemuArchitecture

    @property
    def name(self) -> str:
        """Return the stable output image name.

        Returns:
            Architecture-specific Windows image label.

        """
        return f"windows-{self.architecture}"


type QemuSource = (
    RegistrySpec | DownloadSpec | WindowsRegistrySource | WindowsIsoSource
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ProvisionSpec:
    """Describe guest capabilities required before an image is sealed.

    Attributes:
        require_ssh: Require authenticated SSH readiness before sealing.
        ssh_check_command: Guest command whose success proves SSH works.
        rotate_ssh_key: Replace the bootstrap identity with the image key.
        require_python: Verify a Python interpreter in the guest.
        python_check_command: Shell command proving Python is usable.
        python_install_command: Optional shell command installing Python.
        final_public_key: Public key to install; defaults to the image key.
        final_private_key: Matching host identity; defaults to the image key.
        snapshot_name: Named checkpoint created before sealing.

    """

    require_ssh: bool = True
    ssh_check_command: str = "true"
    rotate_ssh_key: bool = True
    require_python: bool = True
    python_check_command: str = "python3 --version"
    python_install_command: str | None = (
        "sudo apt-get update && sudo apt-get install -y python3"
    )
    final_public_key: Path | None = None
    final_private_key: Path | None = None
    snapshot_name: str = "provisioned"


@dataclass(frozen=True, slots=True, kw_only=True)
class QemuImageRequest:
    """Declare one downloadable QEMU image.

    Attributes:
        source: Stable registry coordinates or a direct artifact URL.
        provisioning: Required guest capabilities; ``None`` skips guest boot.
        bootstrap_identity: Existing source-image private key, when needed.

    """

    source: QemuSource
    provisioning: ProvisionSpec | None = None
    bootstrap_identity: Path | None = None

    @property
    def name(self) -> str:
        """Return the output image name.

        Returns:
            Source-provided image label.

        """
        return self.source.name


@dataclass(frozen=True, slots=True, kw_only=True)
class HostRequirement:
    """Restrict an image to the hosts that can build and run it.

    Attributes:
        system: ``platform.system()`` value the host must report.
        machines: Accepted ``platform.machine()`` values.
        label: Human-readable description used when a caller names an image
            this host cannot support.

    """

    system: str
    machines: tuple[str, ...]
    label: str

    def accepts(self, *, system: str, machine: str) -> bool:
        """Report whether a host satisfies this requirement.

        Args:
            system: Host ``platform.system()`` value.
            machine: Host ``platform.machine()`` value.

        Returns:
            ``True`` when both the system and the machine match.

        """
        return system == self.system and machine in self.machines


@final
class Constants:
    """Host requirements shared by image declarations.

    Attributes:
        apple_silicon: macOS running on an Apple Silicon Mac.

    """

    apple_silicon: Final[HostRequirement] = HostRequirement(
        system="Darwin",
        machines=("arm64",),
        label="macOS on Apple Silicon",
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class VzImageRequest:
    """Declare one Apple Silicon macOS image restored from an IPSW.

    Virtualization.framework only runs arm64 macOS guests on Apple Silicon, so
    the request carries a host requirement. Hosts that do not satisfy it leave
    the image out of every build and listing without any message.

    Attributes:
        name: Output image name, such as ``macos-arm64-vz``.
        ipsw: Local macOS restore image.
        cpus: Guest virtual CPUs, raised to the image's minimum.
        memory_gib: Guest memory in GiB, raised to the image's minimum.
        disk_gib: Sparse guest disk size in GiB.
        provisioning: Required guest capabilities; ``None`` skips guest boot.
        host: Hosts able to build and run this image.

    """

    name: str
    ipsw: Path
    cpus: int = 4
    memory_gib: int = 8
    disk_gib: int = 80
    provisioning: ProvisionSpec | None = None
    host: HostRequirement = Constants.apple_silicon


@dataclass(frozen=True, slots=True, kw_only=True)
class DockerImageRequest:
    """Declare one Python-and-SSH Docker image family.

    Attributes:
        architectures: Linux architectures to build concurrently through
            Docker Buildx.
        python_version: Python minor version installed in the image.
        image_name: Docker repository name written into the archives.
        ssh_port: Default SSH port recorded by generated helpers.
        overwrite: Replace existing Docker archives.

    """

    architectures: tuple[DockerArchitecture, ...] = ("amd64", "arm64")
    python_version: str = "3.13"
    image_name: str = "exactus-python-ssh"
    ssh_port: int = 2222
    overwrite: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class WorkerProject:
    """Declare every VM and container artifact in one workspace.

    Attributes:
        destination: Root receiving archives, caches and managed workers.
        qemu_images: QEMU image acquisition and provisioning requests.
        vz_images: Apple Silicon macOS images restored from IPSW files.
        docker_images: Docker image build requests.
        qemu_archive_directory: Optional final QEMU archive directory.
        docker_archive_directory: Optional final Docker archive directory.
        qemu_img: Optional explicit ``qemu-img`` executable.
        keep_work: Retain downloads and extracted source bundles.
        archive_chunk_size: Optional maximum generated archive chunk size.
        archive_temporary_directory: Optional temporary chunk workspace.
        windows_options: Unattended Windows build settings.

    """

    destination: Path
    qemu_images: tuple[QemuImageRequest, ...] = ()
    vz_images: tuple[VzImageRequest, ...] = ()
    docker_images: tuple[DockerImageRequest, ...] = ()
    qemu_archive_directory: Path | None = None
    docker_archive_directory: Path | None = None
    qemu_img: str | None = None
    keep_work: bool = False
    archive_chunk_size: int | None = None
    archive_temporary_directory: Path | None = None
    windows_options: WindowsBuildOptions = field(
        default_factory=WindowsBuildOptions,
    )

    def __post_init__(self) -> None:
        """Validate unique declarative image names.

        Raises:
            ValueError: When names collide or the chunk size is invalid.

        """
        names: tuple[str, ...] = tuple(item.name for item in self.qemu_images)
        if len(names) != len(set(names)):
            msg: str = "QEMU image request names must be unique"
            raise ValueError(msg)
        everything: tuple[str, ...] = (
            *names,
            *(item.name for item in self.vz_images),
        )
        if len(everything) != len(set(everything)):
            msg = "Image request names must be unique across backends"
            raise ValueError(msg)
        if (
            self.archive_chunk_size is not None
            and self.archive_chunk_size <= 0
        ):
            msg = "Archive chunk size must be positive"
            raise ValueError(msg)


def supported_images(
    *,
    project: WorkerProject,
    system: str | None = None,
    machine: str | None = None,
) -> WorkerProject:
    """Leave out every image the host cannot build or run.

    The exclusion is silent: a host that cannot support an image simply never
    sees it, so nobody has to know which images exist elsewhere.

    Args:
        project: Complete declarative project.
        system: Host ``platform.system()`` value; detected when ``None``.
        machine: Host ``platform.machine()`` value; detected when ``None``.

    Returns:
        The project restricted to images the host satisfies.

    """
    host: tuple[str, str] = (
        system or host_system(),
        machine or host_machine(),
    )
    return replace(
        project,
        vz_images=tuple(
            request
            for request in project.vz_images
            if request.host.accepts(system=host[0], machine=host[1])
        ),
    )


def select_images(
    *,
    project: WorkerProject,
    names: tuple[str, ...],
    system: str | None = None,
    machine: str | None = None,
) -> WorkerProject:
    """Narrow a project to the images the caller asked for.

    Without names the whole project is kept, minus any image this host cannot
    support. Naming an image explicitly is a deliberate request, so naming one
    this host cannot support is reported rather than ignored.

    Args:
        project: Complete declarative project.
        names: Requested image names, plus ``docker`` for the Docker family.
            An empty tuple keeps every image the host supports.
        system: Host ``platform.system()`` value; detected when ``None``.
        machine: Host ``platform.machine()`` value; detected when ``None``.

    Returns:
        The project restricted to the requested images, in declaration order.

    Raises:
        ExportError: When a name matches no declared image, or names an image
            this host cannot support.

    """
    host: WorkerProject = supported_images(
        project=project,
        system=system,
        machine=machine,
    )
    if not names:
        return host
    valid: tuple[str, ...] = (
        *(request.name for request in host.qemu_images),
        *(request.name for request in host.vz_images),
        *(("docker",) if host.docker_images else ()),
    )
    excluded: dict[str, str] = {
        request.name: request.host.label
        for request in project.vz_images
        if request not in host.vz_images
    }
    unsupported: tuple[str, ...] = tuple(
        name for name in names if name in excluded
    )
    if unsupported:
        msg: str = "; ".join(
            f"{name} needs {excluded[name]}" for name in unsupported
        )
        raise ExportError(msg)
    unknown: tuple[str, ...] = tuple(
        name for name in names if name not in valid
    )
    if unknown:
        msg = (
            f"Unknown image {', '.join(unknown)}; "
            f"choose from {', '.join(valid)}"
        )
        raise ExportError(msg)
    return replace(
        host,
        qemu_images=tuple(
            request for request in host.qemu_images if request.name in names
        ),
        vz_images=tuple(
            request for request in host.vz_images if request.name in names
        ),
        docker_images=host.docker_images if "docker" in names else (),
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class ProjectResult:
    """Report archives produced or reused by a project build.

    Attributes:
        qemu_archives: QEMU archive paths in declaration order.
        docker_archives: Docker archive paths in declaration order.

    """

    qemu_archives: tuple[Path, ...]
    docker_archives: tuple[Path, ...]


def _qemu_archive_directory(*, project: WorkerProject) -> Path:
    """Resolve the final QEMU archive directory.

    Args:
        project: Owning project declaration.

    Returns:
        Absolute QEMU archive directory.

    """
    configured: Path | None = project.qemu_archive_directory
    return (
        project.destination / "qemu"
        if configured is None
        else configured.expanduser().resolve()
    )


def _docker_archive_directory(*, project: WorkerProject) -> Path:
    """Resolve the final Docker archive directory.

    Args:
        project: Owning project declaration.

    Returns:
        Absolute Docker archive directory.

    """
    configured: Path | None = project.docker_archive_directory
    return (
        project.destination / "docker"
        if configured is None
        else configured.expanduser().resolve()
    )


def _family_directory(*, base: Path, image: str) -> Path:
    """Resolve the archive directory of one image's operating system.

    Args:
        base: Backend archive directory such as ``images/qemu``.
        image: Image identifier such as ``windows-arm64``.

    Returns:
        ``base/<os>``.

    """
    return base / os_family(image=image)


def _grouped[T: (RegistrySpec, DownloadSpec)](
    *,
    project: WorkerProject,
    specs: tuple[T, ...],
) -> dict[Path, tuple[T, ...]]:
    """Group download specifications by their archive directory.

    Args:
        project: Owning project declaration.
        specs: Registry or direct-download specifications.

    Returns:
        Specifications keyed by the directory receiving their archives, in
        declaration order.

    """
    directories: dict[Path, list[T]] = {}
    spec: T
    for spec in specs:
        directories.setdefault(
            _family_directory(
                base=_qemu_archive_directory(project=project),
                image=spec.name,
            ),
            [],
        ).append(spec)
    return {
        directory: tuple(members) for directory, members in directories.items()
    }


def _build_qemu(*, project: WorkerProject) -> None:
    """Build every declared QEMU source through Arach-backed batches.

    Args:
        project: Declarative project specification.

    """
    registry: tuple[RegistrySpec, ...] = tuple(
        discover_windows(architecture=request.source.architecture)
        if isinstance(request.source, WindowsRegistrySource)
        else request.source
        for request in project.qemu_images
        if isinstance(request.source, (RegistrySpec, WindowsRegistrySource))
    )
    direct: tuple[DownloadSpec, ...] = tuple(
        request.source
        for request in project.qemu_images
        if isinstance(request.source, DownloadSpec)
    )
    qemu_img: str | None = project.qemu_img or which(cmd="qemu-img")
    for directory, registry_specs in _grouped(
        project=project,
        specs=registry,
    ).items():
        registry_batch(
            specs=registry_specs,
            destination=project.destination,
            qemu_img=qemu_img,
            keep_work=project.keep_work,
            archive_options=BatchArchiveOptions(directory=directory),
        )
    for directory, direct_specs in _grouped(
        project=project,
        specs=direct,
    ).items():
        batch(
            specs=direct_specs,
            destination=project.destination,
            qemu_img=qemu_img,
            keep_work=project.keep_work,
            archive_options=BatchArchiveOptions(directory=directory),
        )
    for request in project.qemu_images:
        if isinstance(request.source, WindowsIsoSource):
            if _resumable(project=project, request=request):
                continue
            _ = build_windows_iso_image(
                source=request.source,
                destination=_qemu_archive_directory(project=project).parent,
                options=project.windows_options,
            )


def _resumable(*, project: WorkerProject, request: QemuImageRequest) -> bool:
    """Report whether a built-but-unfinished archive can be resumed.

    A complete whole ``.tar.xz`` exists only between installation and
    partitioning, so finding one means an earlier run stopped after the
    expensive install and the install must not be repeated.

    Args:
        project: Owning project specification.
        request: QEMU image declaration.

    Returns:
        ``True`` when the complete whole archive already exists.

    """
    archive: Path = (
        _family_directory(
            base=_qemu_archive_directory(project=project),
            image=request.name,
        )
        / f"{request.name}-qemu.tar.xz"
    )
    if not archive.is_file():
        return False
    stdout.write(f"resuming {request.name} from {archive}\n")
    return True


def _prove_guest(
    *,
    project: WorkerProject,
    request: QemuImageRequest,
    provision: ProvisionSpec,
    worker_name: str,
) -> None:
    """Rotate the key and prove the guest's SSH and Python capability.

    Args:
        project: Owning project specification.
        request: QEMU image declaration.
        provision: Capabilities the guest must demonstrate.
        worker_name: Disposable provisioning worker.

    Raises:
        ExportError: When required SSH or Python capability cannot be proven.

    """
    base: Path = worker_base(images=project.destination, image=request.name)
    private_key: Path = (
        provision.final_private_key.expanduser().resolve()
        if provision.final_private_key is not None
        else base / "ssh" / "id_ed25519"
    )
    public_key: Path = (
        provision.final_public_key.expanduser().resolve()
        if provision.final_public_key is not None
        else private_key.with_suffix(suffix=".pub")
    )
    if provision.rotate_ssh_key:
        worker_rekey(
            images=project.destination,
            name=worker_name,
            public_key=public_key,
            private_key=private_key,
        )
    if provision.require_ssh:
        _ = worker_command(
            images=project.destination,
            name=worker_name,
            command=provision.ssh_check_command,
            check=True,
        )
    if not provision.require_python:
        return
    result: CommandResult = worker_command(
        images=project.destination,
        name=worker_name,
        command=provision.python_check_command,
    )
    if result.return_code and provision.python_install_command is not None:
        _ = worker_command(
            images=project.destination,
            name=worker_name,
            command=provision.python_install_command,
            check=True,
        )
        result = worker_command(
            images=project.destination,
            name=worker_name,
            command=provision.python_check_command,
        )
    if result.return_code:
        msg: str = f"Python provisioning failed for {request.name}"
        raise ExportError(msg)


def _provision_qemu(
    *,
    project: WorkerProject,
    request: QemuImageRequest,
) -> Path:
    """Provision and seal one declared QEMU image when requested.

    The disposable provisioning worker is removed whenever sealing does not
    complete, so a failed run never leaves a VM running.

    Args:
        project: Owning project specification.
        request: QEMU image declaration.

    Returns:
        Final QEMU archive path.

    """
    archive: Path = (
        _family_directory(
            base=_qemu_archive_directory(project=project),
            image=request.name,
        )
        / f"{request.name}-qemu.tar.xz"
    )
    provision: ProvisionSpec | None = request.provisioning
    if provision is None:
        return resolve_archive(archive=archive)
    worker_name: str = f"prepare-{request.name}"
    _ = worker_use(
        images=project.destination,
        image=request.name,
        name=worker_name,
        backend="qemu",
        options=WorkerRunOptions(key=request.bootstrap_identity),
    )
    sealed: bool = False
    try:
        _prove_guest(
            project=project,
            request=request,
            provision=provision,
            worker_name=worker_name,
        )
        _ = worker_snapshot(
            images=project.destination,
            name=worker_name,
            snapshot=provision.snapshot_name,
            replace=True,
        )
        sealed_archive: Path = worker_seal(
            images=project.destination,
            name=worker_name,
        )
        sealed = True
    finally:
        if not sealed:
            with suppress(ExportError):
                worker_stop(
                    images=project.destination,
                    name=worker_name,
                    remove=True,
                )
    return sealed_archive


def _partition_outputs(
    *,
    archives: tuple[Path, ...],
    chunk_size: int | None,
    temporary_directory: Path | None,
) -> tuple[Path, ...]:
    """Partition generated archives when the project requests chunks.

    Args:
        archives: Generated complete archives or existing chunk sets.
        chunk_size: Maximum chunk size, or ``None`` to keep whole files.
        temporary_directory: Optional temporary chunk workspace.

    Returns:
        Final archive file or chunk-directory paths.

    """
    if chunk_size is None:
        return archives
    return tuple(
        partition_archive(
            archive=archive,
            chunk_size=chunk_size,
            replace=True,
            remove_source=True,
            temporary_directory=temporary_directory,
        )
        for archive in archives
    )


def _build_docker(*, project: WorkerProject) -> tuple[Path, ...]:
    """Build every declared Docker family into the shared archive directory.

    Args:
        project: Declarative project specification.

    Returns:
        Produced Docker archive paths.

    Raises:
        ExportError: When an architecture declaration is unsupported.

    """
    outputs: list[Path] = []
    for request in project.docker_images:
        architectures: tuple[DockerArchitecture, ...] = request.architectures
        if any(arch not in ("amd64", "arm64") for arch in architectures):
            msg: str = "Docker architectures must be amd64 or arm64"
            raise ExportError(msg)
        job: DockerJob = DockerJob(
            destination=_family_directory(
                base=_docker_archive_directory(project=project),
                image="linux",
            ),
            sources=docker_sources(images=project.destination, image="linux"),
            python_version=request.python_version,
            image_name=request.image_name,
            architectures=architectures,
            ssh_port=request.ssh_port,
            overwrite=request.overwrite,
        )
        outputs.extend(docker_bundle(job=job))
    return tuple(outputs)


def build_project(*, project: WorkerProject) -> ProjectResult:
    """Build, provision and save every image in one declaration.

    Arach performs concurrent network acquisition inside the QEMU batch
    functions. Conjure owns extraction, provisioning, key rotation, Python
    verification, snapshots, sealing and Docker archive generation.

    Args:
        project: Complete declarative build specification.

    Returns:
        Final image archive paths.

    """
    destination: Path = project.destination.expanduser().resolve()
    normalized: WorkerProject = WorkerProject(
        destination=destination,
        qemu_images=project.qemu_images,
        docker_images=project.docker_images,
        qemu_archive_directory=(
            None
            if project.qemu_archive_directory is None
            else project.qemu_archive_directory.expanduser().resolve()
        ),
        docker_archive_directory=(
            None
            if project.docker_archive_directory is None
            else project.docker_archive_directory.expanduser().resolve()
        ),
        qemu_img=project.qemu_img,
        keep_work=project.keep_work,
        archive_chunk_size=project.archive_chunk_size,
        archive_temporary_directory=(
            None
            if project.archive_temporary_directory is None
            else project.archive_temporary_directory.expanduser().resolve()
        ),
        windows_options=project.windows_options,
    )
    _build_qemu(project=normalized)
    complete_qemu_archives: tuple[Path, ...] = tuple(
        _provision_qemu(project=normalized, request=request)
        for request in normalized.qemu_images
    )
    complete_docker_archives: tuple[Path, ...] = _build_docker(
        project=normalized,
    )
    qemu_archives: tuple[Path, ...] = _partition_outputs(
        archives=complete_qemu_archives,
        chunk_size=normalized.archive_chunk_size,
        temporary_directory=normalized.archive_temporary_directory,
    )
    docker_archives: tuple[Path, ...] = _partition_outputs(
        archives=complete_docker_archives,
        chunk_size=normalized.archive_chunk_size,
        temporary_directory=normalized.archive_temporary_directory,
    )
    for request in normalized.qemu_images:
        if request.provisioning is not None:
            _ = worker_adopt(images=destination, image=request.name)
    return ProjectResult(
        qemu_archives=qemu_archives,
        docker_archives=docker_archives,
    )
