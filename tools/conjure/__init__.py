"""Public API for host- and guest-agnostic execution backends."""

from tools.conjure.archive_chunks import (
    ArchiveMetadata,
    ChunkedArchive,
    ChunkMetadata,
    partition_archive,
)
from tools.conjure.attached import AttachedVm
from tools.conjure.config import (
    DockerConfig,
    GuestConfig,
    LocalConfig,
    QemuConfig,
    SshConfig,
    UtmConfig,
)
from tools.conjure.docker import DockerRunner
from tools.conjure.docker_inventory import DockerInventory
from tools.conjure.errors import (
    QemuRunnerError,
    QemuStartError,
    RemoteCommandError,
    SshTimeoutError,
    TransferError,
)
from tools.conjure.inventory import (
    DockerContainerInfo,
    DockerImageInfo,
    QemuImageInfo,
    QemuProcessInfo,
)
from tools.conjure.local import LocalRunner
from tools.conjure.models import CommandResult
from tools.conjure.qemu_inventory import QemuInventory
from tools.conjure.qemu_workers import (
    WorkerRunOptions,
    worker_command,
    worker_download,
    worker_restore,
    worker_snapshot,
    worker_start,
    worker_stop,
    worker_upload,
    worker_use,
)
from tools.conjure.registry import VmDefinition, VmRegistry
from tools.conjure.settings import Settings, SettingsLoader
from tools.conjure.ssh_installer import (
    BootstrapRunner,
    SshBootstrapInstruction,
    SshBootstrapServer,
    SshInstaller,
    SshInstallRequest,
    SshInstallResult,
    SshTarget,
)
from tools.conjure.utm import UtmQemuExtractor, UtmVm
from tools.conjure.utm_runner import UtmRunner
from tools.conjure.vm import QemuVm
from tools.conjure.windows_images import (
    WindowsBuildOptions,
    WindowsIsoSource,
    build_windows_iso_image,
)
from tools.conjure.worker_bowman import (
    BowmanActionResult,
    ConjureBowman,
    MachineAction,
    MachineRef,
)
from tools.conjure.worker_project import (
    DockerImageRequest,
    ProjectResult,
    ProvisionSpec,
    QemuImageRequest,
    WindowsRegistrySource,
    WorkerProject,
    build_project,
)

__all__: tuple[str, ...] = (
    "ArchiveMetadata",
    "AttachedVm",
    "BootstrapRunner",
    "BowmanActionResult",
    "ChunkMetadata",
    "ChunkedArchive",
    "CommandResult",
    "ConjureBowman",
    "DockerConfig",
    "DockerContainerInfo",
    "DockerImageInfo",
    "DockerImageRequest",
    "DockerInventory",
    "DockerRunner",
    "GuestConfig",
    "LocalConfig",
    "LocalRunner",
    "MachineAction",
    "MachineRef",
    "ProjectResult",
    "ProvisionSpec",
    "QemuConfig",
    "QemuImageInfo",
    "QemuImageRequest",
    "QemuInventory",
    "QemuProcessInfo",
    "QemuRunnerError",
    "QemuStartError",
    "QemuVm",
    "RemoteCommandError",
    "Settings",
    "SettingsLoader",
    "SshBootstrapInstruction",
    "SshBootstrapServer",
    "SshConfig",
    "SshInstallRequest",
    "SshInstallResult",
    "SshInstaller",
    "SshTarget",
    "SshTimeoutError",
    "TransferError",
    "UtmConfig",
    "UtmQemuExtractor",
    "UtmRunner",
    "UtmVm",
    "VmDefinition",
    "VmRegistry",
    "WindowsBuildOptions",
    "WindowsIsoSource",
    "WindowsRegistrySource",
    "WorkerProject",
    "WorkerRunOptions",
    "build_project",
    "build_windows_iso_image",
    "partition_archive",
    "worker_command",
    "worker_download",
    "worker_restore",
    "worker_snapshot",
    "worker_start",
    "worker_stop",
    "worker_upload",
    "worker_use",
)
