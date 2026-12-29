"""Container-like worker lifecycle over QEMU VMs and Docker containers.

Workers are disposable instances spawned from immutable image archives:
QCOW2 overlays over an extracted base for QEMU, bind-mounted keys for
Docker. One state directory powers ``ps``, ``exec``, ``logs``,
``inspect``, ``stop`` and ``rm`` uniformly across both backends.

"""

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass, replace
from hashlib import sha256
from json import JSONDecodeError, dumps, loads
from lzma import PRESET_EXTREME, LZMAFile
from os import kill
from pathlib import Path
from platform import machine as host_machine
from platform import system as host_system
from re import fullmatch
from shlex import quote as shell_quote
from shutil import copy2, rmtree, which
from signal import SIGKILL, SIGTERM
from socket import AF_INET, SOCK_STREAM, socket
from subprocess import DEVNULL, CompletedProcess, run
from sys import stdout
from tarfile import PAX_FORMAT, TarFile
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from typing import Final

from tools.conjure.archive_chunks import (
    ArchiveMetadata,
    ChunkedArchive,
    archive_exists,
    archive_signature,
    materialized_archive,
    opened_archive,
    partition_archive,
    plain_archive,
    resolve_archive,
)
from tools.conjure.models import CommandResult
from tools.conjure.qemu_images import (
    ExportError,
    Json,
    build_cloud_init_seed,
    jsonify,
    refresh,
    sha,
)
from tools.conjure.qemu_snapshot import OperationResult, QemuSnapshotManager


class Constants:
    """Group worker-runtime constants.

    Attributes:
        name_pattern: Safe image and worker identifier syntax.
        qemu_ssh_timeout: Legacy-manifest SSH readiness timeout.
        shutdown_timeout: Maximum graceful QEMU shutdown wait.
        force_timeout: Maximum wait after terminating QEMU.
        maximum_startup_timeout: Longest operator-selected startup wait.

    """

    name_pattern: Final[str] = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}"
    qemu_ssh_timeout: Final[int] = 120
    shutdown_timeout: Final[int] = 30
    force_timeout: Final[int] = 5
    maximum_startup_timeout: Final[int] = 3600


def _safe_name(*, value: str, label: str) -> str:
    """Validate one filesystem- and process-safe identifier.

    Args:
        value: Candidate identifier.
        label: Human-readable field name for errors.

    Returns:
        The validated identifier.

    Raises:
        ExportError: When the value can escape managed namespaces.

    """
    if fullmatch(pattern=Constants.name_pattern, string=value) is None:
        msg: str = f"Invalid {label}: {value!r}"
        raise ExportError(msg)
    return value


def os_family(image: str) -> str:
    """Return the operating-system folder name of an image identifier.

    Args:
        image: Identifier such as ``windows-arm64`` or ``linux-amd64``.

    Returns:
        The leading dash-separated token, for example ``windows``.

    """
    return image.partition("-")[0]


def docker_sources(*, images: Path, image: str) -> Path:
    """Return the Docker build-context directory of one operating system.

    Args:
        images: Images root directory.
        image: Safe image identifier such as ``linux-arm64``.

    Returns:
        ``sources/docker/<os>`` beside the images root.

    """
    return images.parent / "sources" / "docker" / os_family(image=image)


def worker_root(destination: Path) -> Path:
    """Return the managed worker state root.

    Args:
        destination: Images root directory.

    Returns:
        ``sources/workers`` beside the images root.

    """
    return destination.parent / "sources" / "workers"


def media_root(destination: Path) -> Path:
    """Return the install-media directory.

    Args:
        destination: Images root directory.

    Returns:
        ``sources/iso`` beside the images root.

    """
    return destination.parent / "sources" / "iso"


def snapshot_root(destination: Path) -> Path:
    """Return the managed-snapshot directory.

    Args:
        destination: Images root directory.

    Returns:
        ``sources/snapshots`` beside the images root.

    """
    return destination.parent / "sources" / "snapshots"


def keys_root(destination: Path) -> Path:
    """Return the managed SSH identity directory.

    Args:
        destination: Images root directory.

    Returns:
        ``keys`` beside the images root.

    """
    return destination.parent / "keys"


def archive_directory(*, images: Path, backend: str, image: str) -> Path:
    """Return the directory that holds one image's archive.

    Args:
        images: Images root directory.
        backend: Worker backend, either ``qemu`` or ``docker``.
        image: Safe image identifier.

    Returns:
        ``qemu/<os>`` or ``docker/<os>`` below the images root.

    """
    return images / backend / os_family(image=image)


def worker_dir(*, images: Path, image: str, backend: str) -> Path:
    """Return the state directory of one image and backend.

    Args:
        images: Images root directory.
        image: Safe image identifier.
        backend: Worker backend, either ``qemu`` or ``docker``.

    Returns:
        ``<os>/<image>-<backend>`` below the worker root.

    """
    return (
        worker_root(destination=images)
        / os_family(image=image)
        / f"{image}-{backend}"
    )


def image_directories(*, root: Path) -> list[Path]:
    """List every per-image state directory below a worker root.

    Args:
        root: Worker state root holding ``<os>/<image>-<backend>``.

    Returns:
        Sorted image state directories, empty when the root is missing.

    """
    if not root.is_dir():
        return []
    return [
        image_directory
        for family in sorted(root.iterdir())
        if family.is_dir()
        for image_directory in sorted(family.iterdir())
        if image_directory.is_dir()
    ]


def _archive_path(*, images: Path, image: str, backend: str) -> Path:
    """Resolve a worker archive path inside its operating-system folder.

    Args:
        images: Images root directory.
        image: Safe image identifier.
        backend: Worker backend, either ``qemu`` or ``docker``.

    Returns:
        The existing archive or chunk set, otherwise the path a new archive
        is written to.

    """
    suffix: str = "qemu.tar.xz" if backend == "qemu" else "docker.tar"
    archive: Path = (
        archive_directory(images=images, backend=backend, image=image)
        / f"{image}-{suffix}"
    )
    return (
        resolve_archive(archive=archive)
        if archive_exists(archive=archive)
        else archive
    )


def _free_port() -> int:
    """Allocate one free localhost TCP port.

    Returns:
        An ephemeral port number.

    """
    with socket(family=AF_INET, type=SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def ssh_ready(*, port: int, deadline: float) -> bool:
    """Probe an SSH banner on localhost until the deadline.

    Args:
        port: Host forwarded port.
        deadline: ``monotonic`` timestamp to stop probing.

    Returns:
        ``True`` when an SSH banner answered.

    """
    while monotonic() < deadline:
        try:
            with socket(family=AF_INET, type=SOCK_STREAM) as sock:
                sock.settimeout(2.0)
                sock.connect(("127.0.0.1", port))
                banner: bytes = sock.recv(4)
            if banner.startswith(b"SSH"):
                return True
        except OSError:
            pass
        sleep(1.0)
    return False


def _state_path(*, root: Path, name: str) -> Path:
    """Return the instance state file path.

    Args:
        root: Worker state root.
        name: Worker name.

    Returns:
        The state JSON path.

    """
    safe_name: str = _safe_name(value=name, label="worker name")
    return root / "instances" / f"{safe_name}.json"


def _state_save(*, root: Path, name: str, state: Json) -> Path:
    """Persist one instance state document.

    Args:
        root: Worker state root.
        name: Worker name.
        state: State mapping to persist.

    Returns:
        The written state path.

    """
    path: Path = _state_path(root=root, name=name)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path = path.with_suffix(suffix=".json.tmp")
    temporary.write_text(
        data=dumps(obj=state, indent=2) + "\n",
        encoding="utf-8",
    )
    _ = temporary.replace(target=path)
    return path


def state_load(*, root: Path, name: str) -> dict[str, Json]:
    """Load one instance state document.

    Args:
        root: Worker state root.
        name: Worker name.

    Returns:
        The decoded state mapping.

    Raises:
        ExportError: When the worker is unknown.

    """
    path: Path = _state_path(root=root, name=name)
    msg: str
    if not path.is_file():
        msg = f"Unknown worker: {name}"
        raise ExportError(msg)
    state: Json = jsonify(v=loads(s=path.read_text(encoding="utf-8")))
    if not isinstance(state, dict):
        msg = f"Invalid worker state: {path}"
        raise ExportError(msg)
    return state


def _states(*, root: Path) -> list[dict[str, Json]]:
    """Load every stored instance state.

    Args:
        root: Worker state root.

    Returns:
        All decodable state mappings.

    """
    states: list[dict[str, Json]] = []
    for state_file in sorted((root / "instances").glob(pattern="*.json")):
        try:
            state: Json = jsonify(
                v=loads(s=state_file.read_text(encoding="utf-8")),
            )
        except (JSONDecodeError, OSError):
            continue
        if isinstance(state, dict):
            state["name"] = state_file.stem
            states.append(state)
    return states


def worker_alive(state: dict[str, Json]) -> bool:
    """Check whether one stored worker is still running.

    Args:
        state: Stored worker state.

    Returns:
        ``True`` when the recorded process/container is alive.

    """
    if state.get("backend") == "docker":
        if which(cmd="docker") is None:
            return False
        names: CompletedProcess[str] = run(
            args=["docker", "ps", "--format", "{{.Names}}"],
            capture_output=True,
            text=True,
            check=False,
        )
        return state.get("container") in names.stdout.split()
    pid: Json | None = state.get("pid")
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        kill(pid, 0)
    except OSError:
        return False
    return True


def _record_prepared(*, prepared: Path, archive: Path) -> None:
    """Record which archive a prepared base was extracted from.

    Args:
        prepared: Prepared-base metadata file.
        archive: Source archive or chunk set.

    """
    identity: str = sha256(
        data=archive_signature(archive=archive).encode(),
    ).hexdigest()
    prepared.write_text(
        data=dumps(
            obj={
                "archive": str(object=archive.resolve()),
                "identity": identity,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def _refresh_prepared(*, prepared: Path, archive: Path) -> None:
    """Re-record prepared metadata when its archive was moved.

    The base is still valid because its content identity matched, so only
    the recorded location is stale.

    Args:
        prepared: Prepared-base metadata file.
        archive: Current source archive or chunk set.

    """
    try:
        metadata: Json = loads(s=prepared.read_text(encoding="utf-8"))
    except (JSONDecodeError, OSError):
        metadata = None
    if not isinstance(metadata, dict) or metadata.get("archive") != str(
        object=archive.resolve(),
    ):
        _record_prepared(prepared=prepared, archive=archive)


def _prepared_base_matches(*, prepared: Path, archive: Path) -> bool:
    """Check whether prepared metadata identifies the current archive.

    Args:
        prepared: Prepared-base metadata file.
        archive: Current source archive or chunk set.

    Returns:
        Whether the stored archive identity is current.

    """
    expected: str = sha256(
        data=archive_signature(archive=archive).encode(),
    ).hexdigest()
    try:
        metadata: Json = loads(s=prepared.read_text(encoding="utf-8"))
    except (JSONDecodeError, OSError):
        return False
    return isinstance(metadata, dict) and metadata.get("identity") == expected


def worker_base(*, images: Path, image: str) -> Path:
    """Extract one QEMU archive into a reusable base directory.

    Args:
        images: Images root directory.
        image: Worker image name (``linux-arm64`` and friends).

    Returns:
        The extracted base directory.

    Raises:
        ExportError: When the archive is missing.

    """
    image = _safe_name(value=image, label="image name")
    archive: Path = _archive_path(images=images, image=image, backend="qemu")
    image_root: Path = worker_dir(images=images, image=image, backend="qemu")
    base: Path = image_root / "base"
    prepared: Path = image_root / "prepared.json"
    msg: str
    if (base / "manifest.json").is_file():
        if not archive_exists(archive=plain_archive(path=archive)):
            return base
        if _prepared_base_matches(prepared=prepared, archive=archive):
            _refresh_prepared(prepared=prepared, archive=archive)
            return base
        rmtree(path=base)
    if not archive_exists(archive=plain_archive(path=archive)):
        msg = f"Missing image archive: {archive}"
        raise ExportError(msg)
    image_root.mkdir(parents=True, exist_ok=True)
    if base.exists():
        if (base / "manifest.json").is_file():
            return base
        rmtree(path=base)
    with TemporaryDirectory(prefix=".prepare-", dir=image_root) as temporary:
        staging: Path = Path(temporary)
        with (
            opened_archive(archive=archive) as stream,
            TarFile.open(fileobj=stream, mode="r|*") as tar,
        ):
            tar.extractall(path=staging, filter="data")
        extracted: list[Path] = [
            item for item in staging.iterdir() if item.is_dir()
        ]
        if (
            len(extracted) != 1
            or not (extracted[0] / "manifest.json").is_file()
        ):
            msg = f"Unexpected archive layout in {archive}"
            raise ExportError(msg)
        try:
            _ = extracted[0].rename(target=base)
        except FileExistsError as error:
            if not (base / "manifest.json").is_file():
                msg = f"Concurrent image preparation failed: {base}"
                raise ExportError(msg) from error
    _record_prepared(prepared=prepared, archive=archive)
    return base


def worker_adopt(*, images: Path, image: str) -> Path:
    """Declare an image's cached base current for its present archive.

    Sealing flattens a provisioned worker into the cached base and archives
    it, so the base already equals the archive's content. Archive identity
    is representation-specific, so this is called once the archive has its
    final form (for example after partitioning); otherwise the next
    ``worker_base`` would discard the base and extract it again.

    Args:
        images: Images root directory.
        image: Worker image name (``linux-arm64`` and friends).

    Returns:
        The adopted base directory.

    Raises:
        ExportError: When the base or the archive is missing.

    """
    image = _safe_name(value=image, label="image name")
    archive: Path = _archive_path(images=images, image=image, backend="qemu")
    image_root: Path = worker_dir(images=images, image=image, backend="qemu")
    base: Path = image_root / "base"
    if not (base / "manifest.json").is_file():
        msg: str = f"No prepared base to adopt for {image}"
        raise ExportError(msg)
    if not archive_exists(archive=plain_archive(path=archive)):
        msg = f"Missing image archive: {archive}"
        raise ExportError(msg)
    _record_prepared(prepared=image_root / "prepared.json", archive=archive)
    return base


@dataclass(frozen=True, slots=True)
class DiskSpec:
    """Describe one immutable base disk attached to a worker.

    Attributes:
        path: Bundle-relative base disk path.
        format: QEMU disk format.
        interface: QEMU drive interface.

    """

    path: str
    format: str
    interface: str


@dataclass(frozen=True, slots=True)
class WorkerImage:
    """Validated runtime configuration loaded from an image bundle.

    Attributes:
        architecture: Guest CPU architecture.
        qemu_binary: Host QEMU system executable name.
        machine: Optional QEMU machine type.
        memory_mib: Guest memory allocation.
        cpu_cores: Guest virtual CPU count.
        acceleration: ``auto``, ``hvf``, ``kvm`` or ``tcg``.
        disks: Immutable base disk specifications.
        firmware_code: Optional read-only firmware code path.
        firmware_vars: Optional writable firmware-variable template.
        seed: Optional cloud-init seed path.
        network_device: Emulated network device model.
        ssh_guest_port: Guest SSH port forwarded to the host.
        ssh_user: Guest SSH account.
        ssh_identity: Optional bundle-relative SSH private-key path.
        readiness_command: Command proving authenticated guest readiness.
        readiness_timeout_seconds: Maximum startup wait.
        guest_os: Guest operating-system family.
        legacy: Whether the image uses the version-one asset manifest.
        cpu: Optional explicit QEMU CPU model; ``host`` or ``max`` when unset.
        tcg_options: Options appended to the ``tcg`` accelerator, such as
            ``thread=multi``.
        extra_args: Extra QEMU arguments in order; ``{base}`` stands for the
            extracted image directory.

    """

    architecture: str
    qemu_binary: str
    machine: str | None
    memory_mib: int
    cpu_cores: int
    acceleration: str
    disks: tuple[DiskSpec, ...]
    firmware_code: str | None
    firmware_vars: str | None
    seed: str | None
    network_device: str
    ssh_guest_port: int
    ssh_user: str
    ssh_identity: str | None
    readiness_command: str
    readiness_timeout_seconds: int
    guest_os: str
    legacy: bool
    cpu: str | None = None
    tcg_options: str = ""
    extra_args: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class WorkerRunOptions:
    """Configure backend-specific worker activation.

    Attributes:
        key: Public Docker key or private QEMU identity override.
        temporary_directory: Root used for archive materialization.

    """

    key: Path | None = None
    temporary_directory: Path | None = None


def _object_file(*, path: Path, label: str) -> dict[str, Json]:
    """Load one JSON object from disk.

    Args:
        path: JSON document path.
        label: Description used in validation errors.

    Returns:
        The decoded JSON object.

    Raises:
        ExportError: When the file is missing, malformed or not an object.

    """
    try:
        value: Json = jsonify(v=loads(s=path.read_text(encoding="utf-8")))
    except (JSONDecodeError, OSError) as error:
        msg: str = f"Invalid {label}: {path}: {error}"
        raise ExportError(msg) from error
    if not isinstance(value, dict):
        msg = f"Invalid {label}: {path} must contain an object"
        raise ExportError(msg)
    return value


def _text(*, value: Json | None, default: str = "") -> str:
    """Return a JSON string or a deterministic default.

    Args:
        value: Candidate JSON value.
        default: Fallback value.

    Returns:
        ``value`` when it is a string, otherwise ``default``.

    """
    return value if isinstance(value, str) else default


def _text_list(*, value: Json | None) -> tuple[str, ...]:
    """Return the string items of a JSON list.

    Args:
        value: Candidate JSON value.

    Returns:
        The string items in order; empty when ``value`` is not a list.

    """
    return (
        tuple(item for item in value if isinstance(item, str))
        if isinstance(value, list)
        else ()
    )


def _positive_int(*, value: Json | None, default: int) -> int:
    """Return a positive JSON integer or a default.

    Args:
        value: Candidate JSON value.
        default: Positive fallback.

    Returns:
        The validated integer.

    """
    return (
        value
        if isinstance(value, int) and not isinstance(value, bool) and value > 0
        else default
    )


def _bundle_file(
    *,
    base: Path,
    relative: str | None,
    label: str,
    required: bool,
) -> str | None:
    """Validate one bundle-relative file reference.

    Args:
        base: Extracted image root.
        relative: Manifest path, or ``None`` for an omitted optional file.
        label: Description used in errors.
        required: Whether absence is invalid.

    Returns:
        The normalized relative path, or ``None``.

    Raises:
        ExportError: When the path is unsafe or missing.

    """
    if relative is None or not relative:
        if required:
            msg: str = f"Missing {label} in {base}"
            raise ExportError(msg)
        return None
    candidate: Path = (base / relative).resolve()
    try:
        normalized: Path = candidate.relative_to(base.resolve())
    except ValueError as error:
        msg = f"Unsafe {label} path: {relative}"
        raise ExportError(msg) from error
    if not candidate.is_file():
        msg = f"Missing {label}: {candidate}"
        raise ExportError(msg)
    return str(object=normalized)


def _legacy_disks(*, manifest: dict[str, Json]) -> tuple[DiskSpec, ...]:
    """Decode disk entries from a version-one export manifest.

    Args:
        manifest: Legacy image manifest.

    Returns:
        Decoded disk specifications.

    """
    assets: Json | None = manifest.get("assets")
    return tuple(
        DiskSpec(
            path=_text(value=asset.get("output")),
            format=(
                "qcow2"
                if _text(value=asset.get("output")).endswith(".qcow2")
                else "raw"
            ),
            interface="virtio",
        )
        for asset in (assets if isinstance(assets, list) else [])
        if isinstance(asset, dict) and asset.get("kind") == "disk"
    )


def _runtime_disks(*, runtime: dict[str, Json]) -> tuple[DiskSpec, ...]:
    """Decode disk entries from the runtime manifest.

    Args:
        runtime: Versioned QEMU runtime object.

    Returns:
        Decoded disk specifications.

    """
    values: Json | None = runtime.get("disks")
    return tuple(
        DiskSpec(
            path=_text(value=value.get("path")),
            format=_text(value=value.get("format"), default="qcow2"),
            interface=_text(value=value.get("interface"), default="virtio"),
        )
        for value in (values if isinstance(values, list) else [])
        if isinstance(value, dict)
    )


def _legacy_firmware_vars(*, manifest: dict[str, Json]) -> str | None:
    """Find writable UEFI variables in a legacy asset list.

    Args:
        manifest: Version-one image manifest.

    Returns:
        Bundle-relative variables path, or ``None``.

    """
    assets: Json | None = manifest.get("assets")
    names: frozenset[str] = frozenset(
        {"efi_vars.fd", "edk2-vars.fd", "ovmf_vars.fd", "vars.fd"},
    )
    return next(
        (
            output
            for asset in (assets if isinstance(assets, list) else [])
            if isinstance(asset, dict)
            and (output := _text(value=asset.get("output")))
            and Path(output).name.lower() in names
        ),
        None,
    )


def _legacy_configuration(*, base: Path) -> dict[str, Json]:
    """Load optional UTM metadata retained by version-one exports.

    Args:
        base: Extracted image bundle root.

    Returns:
        Original UTM configuration, or an empty mapping.

    """
    path: Path = base / "original-config.json"
    return (
        _object_file(path=path, label="original UTM configuration")
        if path.is_file()
        else {}
    )


def _legacy_network_device(*, original: dict[str, Json]) -> str:
    """Return the shared UTM network adapter model.

    Args:
        original: Original UTM configuration.

    Returns:
        QEMU device model, defaulting to virtio networking.

    """
    networks: Json | None = original.get("Network")
    if not isinstance(networks, list):
        return "virtio-net-pci"
    return next(
        (
            hardware
            for network in networks
            if isinstance(network, dict)
            and _text(value=network.get("Mode")).lower() == "shared"
            and (hardware := _text(value=network.get("Hardware")))
        ),
        "virtio-net-pci",
    )


def _legacy_guest_os(
    *,
    original: dict[str, Json],
    manifest: dict[str, Json],
) -> str:
    """Infer the legacy guest operating-system family.

    Args:
        original: Original UTM configuration.
        manifest: Legacy export manifest.

    Returns:
        ``windows`` or ``linux``.

    """
    information: Json | None = original.get("Information")
    configured_name: str = (
        _text(value=information.get("Name"))
        if isinstance(information, dict)
        else ""
    )
    names: str = (
        f"{configured_name} {_text(value=manifest.get('name'))}".lower()
    )
    return "windows" if "windows" in names else "linux"


def _worker_image(*, base: Path) -> WorkerImage:
    """Load and validate one prepared image runtime contract.

    Args:
        base: Extracted image bundle root.

    Returns:
        The validated runtime configuration.

    Raises:
        ExportError: When required image metadata or files are invalid.

    """
    manifest: dict[str, Json] = _object_file(
        path=base / "manifest.json",
        label="image manifest",
    )
    runtime_reference: str = _text(value=manifest.get("runtime"))
    runtime: dict[str, Json] = (
        _object_file(
            path=base / runtime_reference,
            label="QEMU runtime manifest",
        )
        if runtime_reference
        else manifest
    )
    disks: tuple[DiskSpec, ...] = (
        _runtime_disks(runtime=runtime)
        if runtime_reference
        else _legacy_disks(manifest=manifest)
    )
    if not disks:
        msg: str = f"No disk asset in {base}"
        raise ExportError(msg)
    validated_disks: tuple[DiskSpec, ...] = tuple(
        DiskSpec(
            path=_bundle_file(
                base=base,
                relative=disk.path,
                label="base disk",
                required=True,
            )
            or "",
            format=disk.format,
            interface=disk.interface,
        )
        for disk in disks
    )
    firmware: Json | None = runtime.get("firmware")
    cloud_init: Json | None = runtime.get("cloud_init")
    network: Json | None = runtime.get("network")
    ssh: Json | None = runtime.get("ssh")
    firmware_object: dict[str, Json] = (
        firmware if isinstance(firmware, dict) else {}
    )
    cloud_object: dict[str, Json] = (
        cloud_init if isinstance(cloud_init, dict) else {}
    )
    network_object: dict[str, Json] = (
        network if isinstance(network, dict) else {}
    )
    ssh_object: dict[str, Json] = ssh if isinstance(ssh, dict) else {}
    identity_value: Json | None = (
        ssh_object.get("identity")
        if runtime_reference
        else manifest.get("ssh_identity")
    )
    identity: str = _text(
        value=identity_value,
        default="" if runtime_reference else "ssh/id_ed25519",
    )
    image_name: str = _text(value=manifest.get("name")).lower()
    original: dict[str, Json] = (
        _legacy_configuration(base=base) if not runtime_reference else {}
    )
    guest_os: str = (
        _text(value=runtime.get("guest_os"))
        if runtime_reference
        else _legacy_guest_os(original=original, manifest=manifest)
    )
    return WorkerImage(
        architecture=_text(
            value=runtime.get("architecture"),
            default=_text(value=manifest.get("architecture")),
        ),
        qemu_binary=_text(
            value=runtime.get("qemu_binary"),
            default="qemu-system-x86_64",
        ),
        machine=_text(value=runtime.get("machine")) or None,
        memory_mib=_positive_int(
            value=runtime.get("memory_mib"),
            default=2048,
        ),
        cpu_cores=_positive_int(value=runtime.get("cpu_cores"), default=2),
        acceleration=_text(value=runtime.get("acceleration"), default="auto"),
        disks=validated_disks,
        firmware_code=_bundle_file(
            base=base,
            relative=_text(
                value=firmware_object.get("code")
                if runtime_reference
                else manifest.get("firmware"),
            )
            or None,
            label="firmware code",
            required=False,
        ),
        firmware_vars=_bundle_file(
            base=base,
            relative=(
                _text(value=firmware_object.get("vars")) or None
                if runtime_reference
                else _legacy_firmware_vars(manifest=manifest)
            ),
            label="firmware variables",
            required=False,
        ),
        seed=_bundle_file(
            base=base,
            relative=_text(
                value=cloud_object.get("seed")
                if runtime_reference
                else manifest.get("seed"),
            )
            or None,
            label="cloud-init seed",
            required=False,
        ),
        network_device=_text(
            value=network_object.get("device"),
            default=(
                "virtio-net-pci"
                if runtime_reference
                else _legacy_network_device(original=original)
            ),
        ),
        ssh_guest_port=_positive_int(
            value=network_object.get("ssh_guest_port"),
            default=22,
        ),
        ssh_user=_text(value=ssh_object.get("user"), default="vagrant"),
        ssh_identity=_bundle_file(
            base=base,
            relative=identity or None,
            label="SSH identity",
            required=False,
        ),
        readiness_command=_text(
            value=ssh_object.get("readiness_command"),
            default="true",
        ),
        readiness_timeout_seconds=_positive_int(
            value=ssh_object.get("readiness_timeout_seconds"),
            default=Constants.qemu_ssh_timeout,
        ),
        guest_os=guest_os
        or ("windows" if "windows" in image_name else "linux"),
        legacy=not runtime_reference,
        cpu=_text(value=runtime.get("cpu")) or None,
        tcg_options=_text(value=runtime.get("tcg_options")),
        extra_args=_text_list(value=runtime.get("extra_args")),
    )


def _worker_identity(
    *,
    base: Path,
    configuration: WorkerImage,
    override: Path | None,
) -> Path:
    """Resolve the private SSH identity for a QEMU worker.

    Args:
        base: Prepared image root.
        configuration: Validated image runtime configuration.
        override: Optional host identity supplied by the caller.

    Returns:
        Existing private-key path.

    Raises:
        ExportError: When no identity is available.

    """
    identity: Path = (
        override.expanduser().resolve()
        if override is not None
        else base / configuration.ssh_identity
        if configuration.ssh_identity is not None
        else Path()
    )
    if not identity.is_file():
        msg: str = "A private SSH identity is required for this QEMU image"
        raise ExportError(msg)
    return identity


def _create_overlays(
    *,
    configuration: WorkerImage,
    base: Path,
    instances: Path,
    name: str,
    qemu_img: str,
) -> tuple[Path, ...]:
    """Create disposable overlays for every immutable base disk.

    Args:
        configuration: Image runtime configuration.
        base: Prepared image root.
        instances: Per-image runtime directory.
        name: Worker identifier.
        qemu_img: Resolved ``qemu-img`` executable.

    Returns:
        Created overlay paths in disk order.

    Raises:
        ExportError: When a path exists or ``qemu-img`` fails.

    """
    overlays: list[Path] = []
    for index, disk in enumerate(iterable=configuration.disks, start=1):
        overlay: Path = instances / (
            f"{name}.qcow2" if index == 1 else f"{name}-{index}.qcow2"
        )
        if overlay.exists():
            msg: str = f"Worker overlay already exists: {overlay}"
            raise ExportError(msg)
        result: CompletedProcess[str] = run(
            args=[
                qemu_img,
                "create",
                "-f",
                "qcow2",
                "-F",
                disk.format,
                "-b",
                str(object=base / disk.path),
                str(object=overlay),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode:
            for created in overlays:
                created.unlink(missing_ok=True)
            msg = f"qemu-img overlay failed: {result.stderr[-400:]}"
            raise ExportError(msg)
        overlays.append(overlay)
    return tuple(overlays)


def _instance_firmware(
    *,
    configuration: WorkerImage,
    base: Path,
    instances: Path,
    name: str,
) -> Path | None:
    """Copy writable firmware variables for one worker.

    Args:
        configuration: Image runtime configuration.
        base: Prepared image root.
        instances: Per-image runtime directory.
        name: Worker identifier.

    Returns:
        Per-instance variables path, or ``None``.

    """
    if configuration.firmware_vars is None:
        return None
    variables: Path = instances / f"{name}.vars.fd"
    source: Path = base / configuration.firmware_vars
    if (
        not configuration.firmware_vars.startswith("firmware/")
        and (
            compatible := _host_firmware_variables(configuration=configuration)
        )
        is not None
    ):
        source = compatible
    copy2(src=source, dst=variables)
    return variables


def _instance_seed(
    *,
    configuration: WorkerImage,
    base: Path,
    image_root: Path,
) -> Path | None:
    """Resolve cloud-init media, upgrading legacy Vagrant metadata once.

    Args:
        configuration: Image runtime configuration.
        base: Prepared image root.
        image_root: Managed cache root for the image.

    Returns:
        Seed image path, or ``None``.

    """
    if configuration.guest_os == "windows":
        return None
    seed: Path | None = (
        base / configuration.seed if configuration.seed is not None else None
    )
    if not configuration.legacy:
        return seed
    public_key: Path = base / "ssh" / "id_ed25519.pub"
    if not public_key.is_file():
        return seed
    prepared: Path = image_root / "prepared" / "cloud-init"
    prepared_seed: Path = prepared / "seed.iso"
    if prepared_seed.is_file():
        return prepared_seed
    generated: Path | None = build_cloud_init_seed(
        directory=prepared,
        public_key=public_key,
        name=image_root.name,
    )
    return generated or seed


def _host_firmware_variables(*, configuration: WorkerImage) -> Path | None:
    """Find host firmware variables for a legacy UTM variables file.

    Version-two exports bundle a matching template under ``firmware/``.
    Version-one UTM exports may instead contain a small UTM-specific NVRAM
    file that QEMU's pflash device cannot use directly.

    Args:
        configuration: Image runtime configuration.

    Returns:
        Matching host template for legacy compatibility, or ``None``.

    """
    executable: str | None = which(cmd=configuration.qemu_binary)
    if executable is None:
        return None
    architecture: str = configuration.architecture.lower()
    names: dict[str, tuple[str, ...]] = {
        "aarch64": ("edk2-arm-vars.fd",),
        "arm64": ("edk2-arm-vars.fd",),
        "arm": ("edk2-arm-vars.fd",),
        "x86_64": ("edk2-i386-vars.fd", "OVMF_VARS.fd"),
        "amd64": ("edk2-i386-vars.fd", "OVMF_VARS.fd"),
        "x64": ("edk2-i386-vars.fd", "OVMF_VARS.fd"),
        "i386": ("edk2-i386-vars.fd", "OVMF_VARS.fd"),
        "riscv64": ("edk2-riscv-vars.fd",),
    }
    qemu: Path = Path(executable).resolve()
    directories: tuple[Path, ...] = (
        qemu.parent.parent / "share" / "qemu",
        Path("/opt/homebrew/share/qemu"),
        Path("/usr/local/share/qemu"),
        Path("/usr/share/qemu"),
        Path("/usr/share/OVMF"),
    )
    return next(
        (
            candidate
            for directory in directories
            for filename in names.get(architecture, ())
            if (candidate := directory / filename).is_file()
        ),
        None,
    )


def _cleanup_qemu_start(
    *,
    overlays: tuple[Path, ...],
    variables: Path | None,
    pid_file: Path,
    pid: int | None = None,
) -> None:
    """Clean disposable files after a failed QEMU start.

    Args:
        overlays: Created disk overlays.
        variables: Optional writable firmware file.
        pid_file: QEMU PID file.
        pid: Started QEMU process identifier, when known.

    """
    if pid is not None:
        with suppress(OSError):
            kill(pid, SIGTERM)
    for created in overlays:
        created.unlink(missing_ok=True)
    if variables is not None:
        variables.unlink(missing_ok=True)
    pid_file.unlink(missing_ok=True)


def _qemu_state(
    *,
    image: str,
    launch: QemuLaunch,
    identity: Path,
    pid: int,
) -> dict[str, Json]:
    """Build persistent connection and ownership metadata.

    Args:
        image: Source image name.
        launch: Complete QEMU launch configuration.
        identity: Private SSH identity.
        pid: QEMU process identifier.

    Returns:
        Serializable worker state.

    """
    return {
        "backend": "qemu",
        "image": image,
        "container": "",
        "pid": pid,
        "port": launch.port,
        "user": launch.configuration.ssh_user,
        "key": str(object=identity),
        "overlay": str(object=launch.overlays[0]),
        "overlays": [str(object=overlay) for overlay in launch.overlays],
        "log": str(object=launch.log_file),
        "pidfile": str(object=launch.pid_file),
        "firmware_vars": (
            str(object=launch.firmware_vars) if launch.firmware_vars else ""
        ),
        "guest_os": launch.configuration.guest_os,
        "network_restricted": launch.restricted_network,
        "status": "starting",
    }


@dataclass(frozen=True, slots=True, kw_only=True)
class QemuStartup:
    """Select bounded startup behavior independently of an image manifest.

    Attributes:
        restricted_network: Isolate guest egress while retaining control SSH.
        timeout_seconds: Optional startup deadline for slow guest emulation.

    """

    restricted_network: bool = False
    timeout_seconds: int | None = None


def spawn_qemu(
    *,
    images: Path,
    image: str,
    name: str,
    key: Path | None = None,
    restricted_network: bool = False,
) -> dict[str, Json]:
    """Launch an overlay using the image's configured readiness deadline.

    Args:
        images: Prepared image catalog root.
        image: Approved immutable image identifier.
        name: Host-generated worker identifier.
        key: Optional private SSH identity override.
        restricted_network: Isolate guest egress, retaining control SSH.

    Returns:
        Persisted disposable worker state.

    """
    return spawn_qemu_with_settings(
        images=images,
        image=image,
        name=name,
        key=key,
        startup=QemuStartup(restricted_network=restricted_network),
    )


def _startup_image(*, base: Path, startup: QemuStartup) -> WorkerImage:
    """Validate an operator deadline before selecting the prepared image.

    Args:
        base: Extracted immutable image directory.
        startup: Requested startup bounds.

    Returns:
        Image configuration with the optional readiness deadline applied.

    Raises:
        ExportError: When the deadline is not a bounded positive integer.

    """
    timeout: int | None = startup.timeout_seconds
    if timeout is not None and (
        type(timeout) is not int
        or not 0 < timeout <= Constants.maximum_startup_timeout
    ):
        msg: str = "Startup timeout must be an integer within one hour"
        raise ExportError(msg)
    configuration: WorkerImage = _worker_image(base=base)
    return (
        configuration
        if timeout is None
        else replace(configuration, readiness_timeout_seconds=timeout)
    )


def spawn_qemu_with_settings(
    *,
    images: Path,
    image: str,
    name: str,
    key: Path | None = None,
    startup: QemuStartup,
) -> dict[str, Json]:
    """Launch a QEMU worker over a disposable overlay.

    Args:
        images: Images root directory.
        image: Base image name.
        name: Worker name.
        key: Optional private SSH identity override.
        startup: Approved networking and guest readiness configuration.

    Returns:
        The persisted worker state.

    Raises:
        ExportError: When the image, disk, binary or SSH wait fails.

    """
    image = _safe_name(value=image, label="image name")
    name = _safe_name(value=name, label="worker name")
    root: Path = worker_root(destination=images)
    existing, _ = find_worker(root=root, name=name)
    if existing is not None:
        msg: str = f"Worker already exists: {name}"
        raise ExportError(msg)
    base: Path = worker_base(images=images, image=image)
    configuration: WorkerImage = _startup_image(base=base, startup=startup)
    identity: Path = _worker_identity(
        base=base,
        configuration=configuration,
        override=key,
    )
    instances: Path = (
        worker_dir(images=images, image=image, backend="qemu") / "instances"
    )
    instances.mkdir(parents=True, exist_ok=True)
    qemu_img: str | None = which(cmd="qemu-img")
    if qemu_img is None:
        msg = "qemu-img is required for QEMU workers"
        raise ExportError(msg)
    overlays: tuple[Path, ...] = _create_overlays(
        configuration=configuration,
        base=base,
        instances=instances,
        name=name,
        qemu_img=qemu_img,
    )
    port: int = _free_port()
    pid_file: Path = instances / f"{name}.pid"
    log_file: Path = instances / f"{name}.log"
    variables: Path | None = _instance_firmware(
        configuration=configuration,
        base=base,
        instances=instances,
        name=name,
    )
    seed: Path | None = _instance_seed(
        configuration=configuration,
        base=base,
        image_root=worker_dir(images=images, image=image, backend="qemu"),
    )
    launch: QemuLaunch = QemuLaunch(
        configuration=configuration,
        base=base,
        overlays=overlays,
        port=port,
        log_file=log_file,
        pid_file=pid_file,
        firmware_vars=variables,
        seed=seed,
        restricted_network=startup.restricted_network,
    )
    arguments: list[str] = _qemu_argv(launch=launch)
    qemu_binary: str = arguments[0]
    if which(cmd=qemu_binary) is None:
        _cleanup_qemu_start(
            overlays=overlays,
            variables=variables,
            pid_file=pid_file,
        )
        msg = f"QEMU binary not found: {qemu_binary}"
        raise ExportError(msg)
    result: CompletedProcess[str] = run(
        args=arguments,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode or not pid_file.is_file():
        _cleanup_qemu_start(
            overlays=overlays,
            variables=variables,
            pid_file=pid_file,
        )
        msg = f"QEMU start failed: {result.stderr[-400:]}"
        raise ExportError(msg)
    pid: int = int(pid_file.read_text(encoding="utf-8").strip())
    state: dict[str, Json] = _qemu_state(
        image=image,
        launch=launch,
        identity=identity,
        pid=pid,
    )
    deadline: float = monotonic() + configuration.readiness_timeout_seconds
    banner_ready: bool = ssh_ready(port=port, deadline=deadline)
    authenticated: bool = banner_ready and _wait_authenticated(
        state=state,
        command=configuration.readiness_command,
        deadline=deadline,
    )
    if not authenticated:
        _cleanup_qemu_start(
            overlays=overlays,
            variables=variables,
            pid_file=pid_file,
            pid=pid,
        )
        stage: str = "authentication" if banner_ready else "banner"
        msg = f"SSH {stage} did not become ready on port {port}"
        raise ExportError(msg)
    state["status"] = "running"
    _state_save(
        root=worker_dir(images=images, image=image, backend="qemu"),
        name=name,
        state=state,
    )
    return state


@dataclass(frozen=True, slots=True)
class QemuLaunch:
    """Describe one worker QEMU launch request.

    Attributes:
        configuration: Validated image runtime configuration.
        base: Extracted base directory.
        overlays: Per-instance overlay paths.
        port: Forwarded SSH port.
        log_file: Serial log destination.
        pid_file: PID file destination.
        firmware_vars: Per-instance writable firmware-variable file.
        seed: Cloud-init seed media selected for this instance.
        restricted_network: Block guest access to the host and outside network.

    """

    configuration: WorkerImage
    base: Path
    overlays: tuple[Path, ...]
    port: int
    log_file: Path
    pid_file: Path
    firmware_vars: Path | None
    seed: Path | None
    restricted_network: bool = False


def _qemu_argv(launch: QemuLaunch) -> list[str]:
    """Render the QEMU argv for one worker instance.

    Args:
        launch: Launch parameters.

    Returns:
        The QEMU argument vector.

    """
    configuration: WorkerImage = launch.configuration
    accelerator: str = _accelerator(configuration=configuration)
    arguments: list[str] = [
        configuration.qemu_binary,
        "-m",
        str(object=configuration.memory_mib),
        "-smp",
        str(object=configuration.cpu_cores),
        "-accel",
        (
            f"{accelerator},{configuration.tcg_options}"
            if accelerator == "tcg" and configuration.tcg_options
            else accelerator
        ),
        "-cpu",
        configuration.cpu
        or ("host" if accelerator in {"hvf", "kvm"} else "max"),
    ]
    arguments += [
        "-machine",
        configuration.machine or _default_machine(configuration=configuration),
    ]
    if configuration.firmware_code is not None:
        arguments += [
            "-drive",
            f"file={launch.base / configuration.firmware_code},"
            "if=pflash,format=raw,readonly=on",
        ]
    if launch.firmware_vars is not None:
        arguments += [
            "-drive",
            f"file={launch.firmware_vars},if=pflash,format=raw",
        ]
    if launch.seed is not None:
        arguments += [
            "-drive",
            f"file={launch.seed},if=virtio,format=raw,media=cdrom",
        ]
    for index, (disk, overlay) in enumerate(
        iterable=zip(configuration.disks, launch.overlays, strict=True),
    ):
        if disk.interface == "nvme":
            arguments += [
                "-drive",
                f"file={overlay},if=none,format=qcow2,id=d{index}",
                "-device",
                f"nvme,drive=d{index},serial=conjure{index}",
            ]
        else:
            arguments += [
                "-drive",
                f"file={overlay},if={disk.interface},format=qcow2,id=d{index}",
            ]
    arguments += [
        item.replace("{base}", str(object=launch.base))
        for item in configuration.extra_args
    ]
    arguments += [
        "-netdev",
        f"user,id=net0,{('restrict=on,' if launch.restricted_network else '')}"
        f"hostfwd=tcp:127.0.0.1:{launch.port}"
        f"-:{configuration.ssh_guest_port}",
        "-device",
        f"{configuration.network_device},netdev=net0",
        "-display",
        "none",
        "-serial",
        f"file:{launch.log_file}",
        "-daemonize",
        "-pidfile",
        str(object=launch.pid_file),
        "-no-reboot",
    ]
    return arguments


def _default_machine(*, configuration: WorkerImage) -> str:
    """Return a portable machine default for one guest architecture.

    Args:
        configuration: Image runtime configuration.

    Returns:
        QEMU machine type suitable for the guest architecture.

    """
    architecture: str = configuration.architecture.lower()
    if architecture in {"arm64", "aarch64", "arm", "riscv64"}:
        return "virt"
    if architecture in {"amd64", "x86_64", "x64"}:
        return "q35"
    return "pc"


def _accelerator(*, configuration: WorkerImage) -> str:
    """Select a supported accelerator for the host and guest.

    Args:
        configuration: Image runtime configuration.

    Returns:
        ``hvf`` or ``kvm`` for matching hosts, otherwise ``tcg``.

    Raises:
        ExportError: When an explicit accelerator is unsupported.

    """
    requested: str = configuration.acceleration.lower()
    if requested not in {"auto", "hvf", "kvm", "tcg"}:
        msg: str = f"Unsupported QEMU accelerator: {requested}"
        raise ExportError(msg)
    if requested != "auto":
        return requested
    host: str = host_machine().lower()
    guest: str = configuration.architecture.lower()
    matching: bool = (
        host in {"arm64", "aarch64"} and guest in {"arm64", "aarch64"}
    ) or (host in {"amd64", "x86_64"} and guest in {"amd64", "x86_64", "x64"})
    if matching and host_system() == "Darwin":
        return "hvf"
    if matching and host_system() == "Linux" and Path("/dev/kvm").exists():
        return "kvm"
    return "tcg"


def _ssh_authenticated(*, state: dict[str, Json], command: str) -> bool:
    """Check authenticated SSH command readiness.

    Args:
        state: Candidate worker connection state.
        command: Readiness command supplied by the image manifest.

    Returns:
        ``True`` when the command exits successfully.

    """
    return (
        run(
            args=ssh_argv(state=state, command=command),
            stdout=DEVNULL,
            stderr=DEVNULL,
            check=False,
        ).returncode
        == 0
    )


def _wait_authenticated(
    *,
    state: dict[str, Json],
    command: str,
    deadline: float,
) -> bool:
    """Retry authenticated SSH until guest initialization completes.

    Args:
        state: Candidate worker connection state.
        command: Readiness command supplied by the image manifest.
        deadline: Monotonic startup deadline.

    Returns:
        ``True`` after a successful command, otherwise ``False`` at timeout.

    """
    while monotonic() < deadline:
        if _ssh_authenticated(state=state, command=command):
            return True
        sleep(1.0)
    return False


def spawn_docker(
    *,
    images: Path,
    image: str,
    name: str,
    key: Path | None,
    temporary_directory: Path | None = None,
) -> dict[str, Json]:
    """Launch a Docker worker from an exported image archive.

    Args:
        images: Images root directory.
        image: Base image name.
        name: Worker name.
        key: Public key mounted into the container.
        temporary_directory: Root used to reconstruct chunked archives.

    Returns:
        The persisted worker state.

    Raises:
        ExportError: When the archive, docker or SSH wait fails.

    """
    image = _safe_name(value=image, label="image name")
    name = _safe_name(value=name, label="worker name")
    root: Path = worker_root(destination=images)
    existing, _ = find_worker(root=root, name=name)
    msg: str
    if existing is not None:
        msg = f"Worker already exists: {name}"
        raise ExportError(msg)
    if "windows" in image:
        msg = "Docker workers are Linux-only"
        raise ExportError(msg)
    arch: str = image.rsplit(sep="-", maxsplit=1)[-1]
    archive: Path = _archive_path(images=images, image=image, backend="docker")
    if not archive_exists(archive=plain_archive(path=archive)):
        msg = f"Missing image archive: {archive}"
        raise ExportError(msg)
    if which(cmd="docker") is None:
        msg = "Docker executable is required for docker workers"
        raise ExportError(msg)
    tag: str = f"exactus-python-ssh:{arch}"
    inspected: CompletedProcess[bytes] = run(
        args=["docker", "image", "inspect", tag],
        stdout=DEVNULL,
        stderr=DEVNULL,
        check=False,
    )
    if inspected.returncode:
        with materialized_archive(
            archive=archive,
            temporary_directory=temporary_directory,
        ) as load_path:
            loaded: CompletedProcess[str] = run(
                args=["docker", "load", "-i", str(object=load_path)],
                capture_output=True,
                text=True,
                check=False,
            )
        if loaded.returncode:
            msg = f"docker load failed: {loaded.stderr[-400:]}"
            raise ExportError(msg)
    public: Path = (key or _default_key(images=images)).expanduser().resolve()
    if not public.is_file():
        msg = f"Public key not found: {public}"
        raise ExportError(msg)
    port: int = _free_port()
    result: CompletedProcess[str] = run(
        args=[
            "docker",
            "run",
            "-d",
            "--name",
            name,
            "-p",
            f"127.0.0.1:{port}:22",
            "--platform",
            f"linux/{arch}",
            "--mount",
            f"type=bind,src={public},"
            "dst=/home/worker/.ssh/authorized_keys,readonly",
            "--tmpfs",
            "/run/sshd:rw,nosuid,nodev",
            tag,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        msg = f"docker run failed: {result.stderr[-400:]}"
        raise ExportError(msg)
    if not ssh_ready(port=port, deadline=monotonic() + 60):
        _ = run(
            args=["docker", "rm", "-f", name],
            stdout=DEVNULL,
            stderr=DEVNULL,
            check=False,
        )
        msg = f"SSH did not become ready on port {port}"
        raise ExportError(msg)
    private: Path = public.with_suffix(suffix="")
    state: dict[str, Json] = {
        "backend": "docker",
        "image": image,
        "container": name,
        "pid": 0,
        "port": port,
        "user": "worker",
        "key": str(object=private),
        "overlay": "",
        "log": "",
        "pidfile": "",
        "firmware_vars": "",
        "guest_os": "linux",
        "status": "running",
    }
    _state_save(
        root=worker_dir(images=images, image=image, backend="docker"),
        name=name,
        state=state,
    )
    return state


def _default_key(*, images: Path) -> Path:
    """Return the images workspace SSH public key.

    Args:
        images: Images root directory.

    Returns:
        The generated shared public key path.

    Raises:
        ExportError: When ``ssh-keygen`` cannot create the identity.

    """
    identity: Path = keys_root(destination=images) / "id_ed25519"
    if not identity.is_file():
        identity.parent.mkdir(parents=True, exist_ok=True)
        result: CompletedProcess[bytes] = run(
            args=[
                "ssh-keygen",
                "-q",
                "-t",
                "ed25519",
                "-N",
                "",
                "-f",
                str(object=identity),
            ],
            stdout=DEVNULL,
            stderr=DEVNULL,
            check=False,
        )
        if result.returncode:
            msg: str = "ssh-keygen failed while creating the worker identity"
            raise ExportError(msg)
    return identity.with_suffix(suffix=".pub")


def ssh_argv(*, state: dict[str, Json], command: str) -> list[str]:
    """Render the ssh invocation for one worker.

    Args:
        state: Stored worker state.
        command: Remote command text.

    Returns:
        The ssh argument vector.

    """
    return [
        "ssh",
        "-i",
        str(object=state.get("key") or ""),
        "-p",
        str(object=state.get("port") or 22),
        "-o",
        "StrictHostKeyChecking=no",
        "-o",
        "UserKnownHostsFile=/dev/null",
        "-o",
        "ConnectTimeout=8",
        "-o",
        "BatchMode=yes",
        f"{state.get('user')}@127.0.0.1",
        "--",
        command,
    ]


def worker_run(
    *,
    images: Path,
    image: str,
    name: str,
    backend: str,
    options: WorkerRunOptions | None = None,
) -> dict[str, Json]:
    """Create and start one worker, printing SSH access details.

    Args:
        images: Images root directory.
        image: Base image name.
        name: Worker name.
        backend: ``qemu`` or ``docker``.
        options: Backend identity and temporary archive options.

    Returns:
        Connection metadata for the ready worker.

    """
    state: dict[str, Json]
    selected: WorkerRunOptions = options or WorkerRunOptions()
    if backend == "docker":
        state = spawn_docker(
            images=images,
            image=image,
            name=name,
            key=selected.key,
            temporary_directory=selected.temporary_directory,
        )
    else:
        state = spawn_qemu(
            images=images,
            image=image,
            name=name,
            key=selected.key,
        )
    stdout.write(
        f"worker {name} ({state.get('backend')}) ready on "
        f"127.0.0.1:{state.get('port')}\n"
        f"  ssh -i {state.get('key')} -p {state.get('port')} "
        f"{state.get('user')}@127.0.0.1\n",
    )
    return state


def _require_worker(
    *,
    images: Path,
    name: str,
) -> tuple[dict[str, Json], Path]:
    """Return one managed worker and its image directory.

    Args:
        images: Images root directory.
        name: Worker name.

    Returns:
        Stored worker state and its image directory.

    Raises:
        ExportError: When the worker is unknown.

    """
    found: dict[str, Json] | None
    image_dir: Path | None
    found, image_dir = find_worker(
        root=worker_root(destination=images),
        name=name,
    )
    if found is None or image_dir is None:
        msg: str = f"Unknown worker: {name}"
        raise ExportError(msg)
    return (found, image_dir)


def worker_command(
    *,
    images: Path,
    name: str,
    command: str,
    check: bool = False,
) -> CommandResult:
    """Execute and capture one command inside a running worker.

    Args:
        images: Images root directory.
        name: Worker name.
        command: Remote command text.
        check: Raise when the command exits unsuccessfully.

    Returns:
        Captured stdout, stderr and remote exit status.

    Raises:
        ExportError: When the worker is missing or the operation fails.

    """
    found, _ = _require_worker(images=images, name=name)
    if not worker_alive(state=found):
        msg: str = f"Worker is not running: {name}"
        raise ExportError(msg)
    arguments: list[str] = (
        ["docker", "exec", name, "sh", "-lc", command]
        if found.get("backend") == "docker"
        else ssh_argv(state=found, command=command)
    )
    completed: CompletedProcess[str] = run(
        args=arguments,
        capture_output=True,
        text=True,
        check=False,
    )
    result: CommandResult = CommandResult(
        command=(command,),
        return_code=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
    )
    if check and result.return_code:
        msg = (
            f"Worker command failed with exit status "
            f"{result.return_code}: {command}"
        )
        raise ExportError(msg)
    return result


def worker_exec(*, images: Path, name: str, command: str) -> int:
    """Execute one command inside a running worker.

    Args:
        images: Images root directory.
        name: Worker name.
        command: Remote command text.

    Returns:
        The remote exit status.

    Raises:
        ExportError: When the worker is missing or stopped.

    """
    result: CommandResult = worker_command(
        images=images,
        name=name,
        command=command,
    )
    stdout.write(result.stdout)
    return result.return_code


def _scp_arguments(
    *,
    state: dict[str, Json],
    source: str,
    destination: str,
    recursive: bool,
) -> list[str]:
    """Render an SCP invocation for one worker transfer.

    Args:
        state: Stored worker connection state.
        source: SCP source operand.
        destination: SCP destination operand.
        recursive: Transfer a directory recursively.

    Returns:
        Complete SCP argument vector.

    """
    return [
        "scp",
        *(("-r",) if recursive else ()),
        "-i",
        str(object=state.get("key") or ""),
        "-P",
        str(object=state.get("port") or 22),
        "-o",
        "StrictHostKeyChecking=no",
        "-o",
        "UserKnownHostsFile=/dev/null",
        "-o",
        "ConnectTimeout=8",
        "-o",
        "BatchMode=yes",
        source,
        destination,
    ]


def worker_upload(
    *,
    images: Path,
    name: str,
    source: Path,
    destination: str,
    recursive: bool | None = None,
) -> None:
    """Upload a host file or directory into a running worker.

    Args:
        images: Images root directory.
        name: Worker name.
        source: Existing host path.
        destination: Guest/container destination path.
        recursive: Transfer directories recursively; inferred when omitted.

    Raises:
        FileNotFoundError: When the source does not exist.
        ExportError: When the worker is stopped or the copy fails.

    """
    if not source.exists():
        raise FileNotFoundError(source)
    state, _ = _require_worker(images=images, name=name)
    if not worker_alive(state=state):
        msg: str = f"Worker is not running: {name}"
        raise ExportError(msg)
    arguments: list[str] = (
        ["docker", "cp", str(object=source), f"{name}:{destination}"]
        if state.get("backend") == "docker"
        else _scp_arguments(
            state=state,
            source=str(object=source),
            destination=f"{state.get('user')}@127.0.0.1:{destination}",
            recursive=source.is_dir() if recursive is None else recursive,
        )
    )
    result: CompletedProcess[str] = run(
        args=arguments,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        msg = f"Worker upload failed: {result.stderr[-400:]}"
        raise ExportError(msg)


def worker_download(
    *,
    images: Path,
    name: str,
    source: str,
    destination: Path,
    recursive: bool = False,
) -> None:
    """Download a worker file or directory to the host.

    Args:
        images: Images root directory.
        name: Worker name.
        source: Guest/container source path.
        destination: Host destination path.
        recursive: Transfer a directory recursively.

    Raises:
        ExportError: When the worker is stopped or the copy fails.

    """
    state, _ = _require_worker(images=images, name=name)
    if not worker_alive(state=state):
        msg: str = f"Worker is not running: {name}"
        raise ExportError(msg)
    destination.parent.mkdir(parents=True, exist_ok=True)
    arguments: list[str] = (
        ["docker", "cp", f"{name}:{source}", str(object=destination)]
        if state.get("backend") == "docker"
        else _scp_arguments(
            state=state,
            source=f"{state.get('user')}@127.0.0.1:{source}",
            destination=str(object=destination),
            recursive=recursive,
        )
    )
    result: CompletedProcess[str] = run(
        args=arguments,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        msg = f"Worker download failed: {result.stderr[-400:]}"
        raise ExportError(msg)


def _stored_overlays(
    *,
    state: dict[str, Json],
    directory: Path,
) -> tuple[Path, ...]:
    """Resolve and validate the overlays recorded for one worker.

    Args:
        state: Stored worker state.
        directory: Managed instance directory.

    Returns:
        Validated overlay paths.

    Raises:
        ExportError: When state has no overlays or one escapes the directory.

    """
    raw: Json | None = state.get("overlays")
    values: list[str] = (
        [item for item in raw if isinstance(item, str)]
        if isinstance(raw, list)
        else []
    )
    legacy: Json | None = state.get("overlay")
    if not values and isinstance(legacy, str) and legacy:
        values.append(legacy)
    overlays: list[Path] = []
    for value in values:
        overlay: Path = Path(value).resolve()
        try:
            _ = overlay.relative_to(directory.resolve())
        except ValueError as error:
            msg: str = f"Unsafe worker overlay path: {overlay}"
            raise ExportError(msg) from error
        if not overlay.is_file():
            msg = f"Worker overlay is missing: {overlay}"
            raise ExportError(msg)
        overlays.append(overlay)
    if not overlays:
        msg = "Worker state contains no QEMU overlays"
        raise ExportError(msg)
    return tuple(overlays)


def _start_existing_qemu(
    *,
    image_dir: Path,
    name: str,
    state: dict[str, Json],
    key: Path | None,
) -> dict[str, Json]:
    """Restart a stopped QEMU worker from its existing overlays.

    Args:
        image_dir: Managed image directory.
        name: Worker name.
        state: Stored stopped-worker state.
        key: Optional replacement private identity.

    Returns:
        Updated running state.

    Raises:
        ExportError: When launch or authenticated readiness fails.

    """
    base: Path = image_dir / "base"
    configuration: WorkerImage = _worker_image(base=base)
    instances: Path = image_dir / "instances"
    overlays: tuple[Path, ...] = _stored_overlays(
        state=state,
        directory=instances,
    )
    if len(overlays) != len(configuration.disks):
        msg: str = "Worker overlay count no longer matches the image"
        raise ExportError(msg)
    stored_key: Json | None = state.get("key")
    identity: Path = (
        key.expanduser().resolve()
        if key is not None
        else Path(stored_key).resolve()
        if isinstance(stored_key, str) and stored_key
        else Path()
    )
    if not identity.is_file():
        msg = f"Worker SSH identity is missing: {identity}"
        raise ExportError(msg)
    port: int = _free_port()
    pid_file: Path = instances / f"{name}.pid"
    pid_file.unlink(missing_ok=True)
    log_file: Path = instances / f"{name}.log"
    raw_variables: Json | None = state.get("firmware_vars")
    variables: Path | None = (
        Path(raw_variables).resolve()
        if isinstance(raw_variables, str) and raw_variables
        else None
    )
    seed: Path | None = _instance_seed(
        configuration=configuration,
        base=base,
        image_root=image_dir,
    )
    launch: QemuLaunch = QemuLaunch(
        configuration=configuration,
        base=base,
        overlays=overlays,
        port=port,
        log_file=log_file,
        pid_file=pid_file,
        firmware_vars=variables,
        seed=seed,
        restricted_network=state.get("network_restricted") is True,
    )
    arguments: list[str] = _qemu_argv(launch=launch)
    if which(cmd=arguments[0]) is None:
        msg = f"QEMU binary not found: {arguments[0]}"
        raise ExportError(msg)
    result: CompletedProcess[str] = run(
        args=arguments,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode or not pid_file.is_file():
        msg = f"QEMU restart failed: {result.stderr[-400:]}"
        raise ExportError(msg)
    pid: int = int(pid_file.read_text(encoding="utf-8").strip())
    state.update(
        {
            "pid": pid,
            "port": port,
            "key": str(object=identity),
            "log": str(object=log_file),
            "pidfile": str(object=pid_file),
            "status": "starting",
        },
    )
    deadline: float = monotonic() + configuration.readiness_timeout_seconds
    banner_ready: bool = ssh_ready(port=port, deadline=deadline)
    if not banner_ready or not _wait_authenticated(
        state=state,
        command=configuration.readiness_command,
        deadline=deadline,
    ):
        with suppress(OSError):
            kill(pid, SIGTERM)
        pid_file.unlink(missing_ok=True)
        stage: str = "authentication" if banner_ready else "banner"
        msg = f"SSH {stage} did not become ready on port {port}"
        raise ExportError(msg)
    state["status"] = "running"
    _state_save(root=image_dir, name=name, state=state)
    return state


def worker_start(
    *,
    images: Path,
    name: str,
    key: Path | None = None,
) -> dict[str, Json]:
    """Start a stopped worker, preserving its mutable state.

    Args:
        images: Images root directory.
        name: Worker name.
        key: Optional replacement private SSH identity for QEMU.

    Returns:
        Running worker state; an already-running worker is idempotent.

    Raises:
        ExportError: When the backend cannot restart the worker.

    """
    state, image_dir = _require_worker(images=images, name=name)
    if worker_alive(state=state):
        return state
    if state.get("backend") == "qemu":
        return _start_existing_qemu(
            image_dir=image_dir,
            name=name,
            state=state,
            key=key,
        )
    container: str = _text(value=state.get("container"), default=name)
    result: CompletedProcess[str] = run(
        args=["docker", "start", container],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        msg: str = f"Docker failed to start {name}: {result.stderr[-400:]}"
        raise ExportError(msg)
    port: int = _positive_int(value=state.get("port"), default=22)
    deadline: float = monotonic() + 60
    if not ssh_ready(port=port, deadline=deadline) or not _wait_authenticated(
        state=state,
        command="true",
        deadline=deadline,
    ):
        msg = f"Docker worker SSH did not become ready on port {port}"
        raise ExportError(msg)
    state["status"] = "running"
    _state_save(root=image_dir, name=name, state=state)
    return state


def worker_use(
    *,
    images: Path,
    image: str,
    name: str,
    backend: str,
    options: WorkerRunOptions | None = None,
) -> dict[str, Json]:
    """Return a ready worker, creating or restarting it as necessary.

    Args:
        images: Images root directory.
        image: Base image name.
        name: Stable worker name.
        backend: ``qemu`` or ``docker``.
        options: Backend identity and temporary archive options.

    Returns:
        Running worker connection state.

    Raises:
        ExportError: When an existing name refers to another image/backend.

    """
    existing, _ = find_worker(root=worker_root(destination=images), name=name)
    if existing is None:
        return worker_run(
            images=images,
            image=image,
            name=name,
            backend=backend,
            options=options,
        )
    if existing.get("image") != image or existing.get("backend") != backend:
        msg: str = f"Worker {name} does not match {backend}:{image}"
        raise ExportError(msg)
    selected: WorkerRunOptions = options or WorkerRunOptions()
    return worker_start(images=images, name=name, key=selected.key)


def worker_snapshot(
    *,
    images: Path,
    name: str,
    snapshot: str,
    replace: bool = False,
) -> dict[str, Json]:
    """Save the current mutable state of a QEMU or Docker worker.

    Running QEMU workers are stopped for a consistent offline qcow2 snapshot
    and restarted afterwards. Docker snapshots are committed and exported to
    the images workspace.

    Args:
        images: Images root directory.
        name: Worker name.
        snapshot: Snapshot label.
        replace: Replace an existing snapshot label.

    Returns:
        Serializable snapshot metadata.

    Raises:
        ExportError: When snapshot creation fails.

    """
    snapshot = _safe_name(value=snapshot, label="snapshot name")
    state: dict[str, Json]
    image_dir: Path
    state, image_dir = _require_worker(images=images, name=name)
    if state.get("backend") == "docker":
        tag: str = f"conjure-worker-{name.lower()}:{snapshot.lower()}"
        archive: Path = (
            snapshot_root(destination=images) / name / f"{snapshot}-docker.tar"
        )
        if archive.exists() and not replace:
            msg: str = f"Snapshot already exists: {snapshot}"
            raise ExportError(msg)
        archive.parent.mkdir(parents=True, exist_ok=True)
        committed: CompletedProcess[str] = run(
            args=["docker", "commit", name, tag],
            capture_output=True,
            text=True,
            check=False,
        )
        if committed.returncode:
            msg = f"Docker snapshot failed: {committed.stderr[-400:]}"
            raise ExportError(msg)
        saved: CompletedProcess[str] = run(
            args=["docker", "save", "-o", str(object=archive), tag],
            capture_output=True,
            text=True,
            check=False,
        )
        if saved.returncode:
            archive.unlink(missing_ok=True)
            msg = f"Docker snapshot export failed: {saved.stderr[-400:]}"
            raise ExportError(msg)
        metadata: dict[str, Json] = {
            "backend": "docker",
            "name": snapshot,
            "tag": tag,
            "archive": str(object=archive),
        }
    else:
        running: bool = worker_alive(state=state)
        if running:
            worker_stop(images=images, name=name, remove=False)
            state, image_dir = _require_worker(images=images, name=name)
        operations: list[Json] = []
        overlay: Path
        for overlay in _stored_overlays(
            state=state,
            directory=image_dir / "instances",
        ):
            operation: OperationResult = QemuSnapshotManager(
                image=overlay,
            ).create(name=snapshot, replace=replace)
            operations.append(
                {
                    "action": operation.action.value,
                    "snapshot": operation.snapshot,
                    "image": str(object=operation.image),
                    "command": list(operation.command),
                    "changed": operation.changed,
                    "dry_run": operation.dry_run,
                },
            )
        metadata = {
            "backend": "qemu",
            "name": snapshot,
            "operations": operations,
        }
        if running:
            state = worker_start(images=images, name=name)
    raw_snapshots: Json | None = state.get("snapshots")
    snapshots: dict[str, Json] = (
        raw_snapshots.copy() if isinstance(raw_snapshots, dict) else {}
    )
    snapshots[snapshot] = metadata
    state["snapshots"] = snapshots
    _state_save(root=image_dir, name=name, state=state)
    return metadata


def _restore_docker(
    *,
    image_dir: Path,
    name: str,
    snapshot: str,
    state: dict[str, Json],
) -> dict[str, Json]:
    """Restore one Docker worker from an exported committed image.

    Args:
        image_dir: Managed image state directory.
        name: Stable worker name.
        snapshot: Snapshot label.
        state: Stored worker state.

    Returns:
        Running restored worker state.

    Raises:
        ExportError: When metadata, assets or Docker restoration fail.

    """
    raw_snapshots: Json | None = state.get("snapshots")
    metadata: Json | None = (
        raw_snapshots.get(snapshot)
        if isinstance(raw_snapshots, dict)
        else None
    )
    if not isinstance(metadata, dict):
        msg: str = f"Unknown Docker snapshot: {snapshot}"
        raise ExportError(msg)
    tag: Json | None = metadata.get("tag")
    archive_text: Json | None = metadata.get("archive")
    if not isinstance(tag, str) or not isinstance(archive_text, str):
        msg = f"Invalid Docker snapshot metadata: {snapshot}"
        raise ExportError(msg)
    archive: Path = Path(archive_text)
    if not archive.is_file():
        msg = f"Docker snapshot archive is missing: {archive}"
        raise ExportError(msg)
    container: str = _text(value=state.get("container"), default=name)
    _ = run(
        args=["docker", "rm", "-f", container],
        stdout=DEVNULL,
        stderr=DEVNULL,
        check=False,
    )
    inspected: CompletedProcess[bytes] = run(
        args=["docker", "image", "inspect", tag],
        stdout=DEVNULL,
        stderr=DEVNULL,
        check=False,
    )
    if inspected.returncode:
        loaded: CompletedProcess[str] = run(
            args=["docker", "load", "-i", str(object=archive)],
            capture_output=True,
            text=True,
            check=False,
        )
        if loaded.returncode:
            msg = f"Docker snapshot load failed: {loaded.stderr[-400:]}"
            raise ExportError(msg)
    private_key: Path = Path(_text(value=state.get("key"), default=""))
    public_key: Path = private_key.with_suffix(suffix=".pub")
    if not public_key.is_file():
        msg = f"Docker worker public key is missing: {public_key}"
        raise ExportError(msg)
    image: str = _text(value=state.get("image"), default="linux-amd64")
    architecture: str = image.rsplit(sep="-", maxsplit=1)[-1]
    port: int = _free_port()
    restored: CompletedProcess[str] = run(
        args=[
            "docker",
            "run",
            "-d",
            "--name",
            container,
            "-p",
            f"127.0.0.1:{port}:22",
            "--platform",
            f"linux/{architecture}",
            "--mount",
            f"type=bind,src={public_key},"
            "dst=/home/worker/.ssh/authorized_keys,readonly",
            "--tmpfs",
            "/run/sshd:rw,nosuid,nodev",
            tag,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if restored.returncode:
        msg = f"Docker snapshot restore failed: {restored.stderr[-400:]}"
        raise ExportError(msg)
    deadline: float = monotonic() + 60
    state["port"] = port
    state["status"] = "starting"
    banner_ready: bool = ssh_ready(port=port, deadline=deadline)
    authenticated: bool = banner_ready and _wait_authenticated(
        state=state,
        command="true",
        deadline=deadline,
    )
    if not authenticated:
        msg = f"Restored Docker worker SSH did not become ready on {port}"
        raise ExportError(msg)
    state["status"] = "running"
    _state_save(root=image_dir, name=name, state=state)
    return state


def worker_restore(
    *,
    images: Path,
    name: str,
    snapshot: str,
) -> dict[str, Json]:
    """Restore a stopped or running worker snapshot.

    Args:
        images: Images root directory.
        name: Worker name.
        snapshot: Existing snapshot label.

    Returns:
        Worker state after restoration.

    Raises:
        ExportError: When snapshot metadata or restoration fails.

    """
    snapshot = _safe_name(value=snapshot, label="snapshot name")
    state, image_dir = _require_worker(images=images, name=name)
    if state.get("backend") == "docker":
        return _restore_docker(
            image_dir=image_dir,
            name=name,
            snapshot=snapshot,
            state=state,
        )
    if running := worker_alive(state=state):
        worker_stop(images=images, name=name, remove=False)
        state, image_dir = _require_worker(images=images, name=name)
    for overlay in _stored_overlays(
        state=state,
        directory=image_dir / "instances",
    ):
        _ = QemuSnapshotManager(image=overlay).revert(name=snapshot)
    return worker_start(images=images, name=name) if running else state


def worker_rekey(
    *,
    images: Path,
    name: str,
    public_key: Path,
    private_key: Path,
) -> None:
    """Replace a Linux worker's authorized key and verify the new identity.

    Args:
        images: Images root directory.
        name: Worker name.
        public_key: Public key installed in the guest.
        private_key: Matching host private identity.

    Raises:
        ExportError: When rotation or verification fails.

    """
    if not public_key.is_file() or not private_key.is_file():
        msg: str = "Both public and private SSH keys are required for rotation"
        raise ExportError(msg)
    state, image_dir = _require_worker(images=images, name=name)
    if state.get("guest_os") != "linux":
        msg = "Automatic SSH key rotation currently supports Linux workers"
        raise ExportError(msg)
    remote: str = ".conjure-authorized-key.pub"
    worker_upload(
        images=images,
        name=name,
        source=public_key,
        destination=remote,
    )
    _ = worker_command(
        images=images,
        name=name,
        command=(
            'install -d -m 700 "$HOME/.ssh" && '
            f'cat {shell_quote(s=remote)} > "$HOME/.ssh/authorized_keys" && '
            'chmod 600 "$HOME/.ssh/authorized_keys" && '
            f"rm -f {shell_quote(s=remote)}"
        ),
        check=True,
    )
    candidate: dict[str, Json] = dict(state)
    candidate["key"] = str(object=private_key.resolve())
    verified: CompletedProcess[str] = run(
        args=ssh_argv(state=candidate, command="true"),
        capture_output=True,
        text=True,
        check=False,
    )
    if verified.returncode:
        detail: str = verified.stderr[-400:]
        msg = f"Rotated SSH identity verification failed: {detail}"
        raise ExportError(msg)
    state["key"] = str(object=private_key.resolve())
    _state_save(root=image_dir, name=name, state=state)


def _refresh_committed_assets(
    *,
    base: Path,
    configuration: WorkerImage,
) -> None:
    """Refresh disk sizes and hashes before rewriting a sealed manifest.

    Args:
        base: Prepared bundle root.
        configuration: Runtime disk configuration.

    Raises:
        ExportError: When the manifest cannot be decoded.

    """
    manifest_path: Path = base / "manifest.json"
    decoded: Json = jsonify(
        v=loads(s=manifest_path.read_text(encoding="utf-8")),
    )
    if not isinstance(decoded, dict):
        msg: str = f"Invalid image manifest: {manifest_path}"
        raise ExportError(msg)
    assets: Json | None = decoded.get("assets")
    if isinstance(assets, list):
        for item in assets:
            if not isinstance(item, dict):
                continue
            output: Json | None = item.get("output")
            if not isinstance(output, str) or output not in {
                disk.path for disk in configuration.disks
            }:
                continue
            disk_path: Path = base / output
            item["output_bytes"] = disk_path.stat().st_size
            item["sha256"] = sha(path=disk_path)
            item["converted"] = True
    manifest_path.write_text(
        data=dumps(obj=decoded, indent=2) + "\n",
        encoding="utf-8",
    )


def _write_sealed_archive(*, base: Path, image: str, archive: Path) -> Path:
    """Write one sealed base in its existing whole or chunked format.

    Args:
        base: Prepared immutable image directory.
        image: Safe image identifier.
        archive: Existing or preferred archive representation.

    Returns:
        Complete archive file or replacement chunk directory.

    Raises:
        ExportError: If an existing chunk set has no manifest.

    """
    archive.parent.mkdir(parents=True, exist_ok=True)
    complete_archive: Path = plain_archive(path=archive)
    chunk_size: int | None = None
    if archive.is_dir():
        metadata: ArchiveMetadata | None = ChunkedArchive(
            path=archive,
        ).metadata
        if metadata is None:
            msg: str = f"Archive manifest not found: {archive}"
            raise ExportError(msg)
        chunk_size = metadata.chunk_size
    temporary_archive: Path = complete_archive.with_name(
        name=complete_archive.name + ".partial",
    )
    temporary_archive.unlink(missing_ok=True)
    with (
        LZMAFile(
            filename=temporary_archive,
            mode="wb",
            preset=9 | PRESET_EXTREME,
        ) as xz,
        TarFile.open(fileobj=xz, mode="w|", format=PAX_FORMAT) as tar,
    ):
        tar.add(name=base, arcname=f"{image}-qemu")
    _ = temporary_archive.replace(target=complete_archive)
    return (
        complete_archive
        if chunk_size is None
        else partition_archive(
            archive=complete_archive,
            chunk_size=chunk_size,
            replace=True,
            remove_source=True,
        )
    )


def _upgrade_legacy_bundle(
    *,
    base: Path,
    ssh_port: int,
    qemu_img: str,
) -> None:
    """Upgrade a UTM-derived bundle; natively built bundles are current.

    Args:
        base: Prepared base directory.
        ssh_port: Guest SSH port recorded in the manifest.
        qemu_img: Resolved ``qemu-img`` executable.

    """
    if (base / "original-config.json").is_file():
        refresh(directory=base, ssh_port=ssh_port, qemu_img=qemu_img)


def worker_seal(*, images: Path, name: str) -> Path:
    """Commit a provisioned QEMU worker into its immutable image archive.

    The worker is stopped, each overlay chain is flattened into its matching
    base disk, runtime metadata of legacy UTM-derived bundles is upgraded
    (natively built bundles are already current), and the archive is
    atomically replaced. The disposable worker is removed only after the
    archive exists.

    Args:
        images: Images root directory.
        name: QEMU worker name.

    Returns:
        Rewritten QEMU archive path.

    Raises:
        ExportError: When the worker is not QEMU or conversion fails.

    """
    state, image_dir = _require_worker(images=images, name=name)
    if state.get("backend") != "qemu":
        msg: str = "Only QEMU workers can be sealed into QEMU archives"
        raise ExportError(msg)
    if worker_alive(state=state):
        worker_stop(images=images, name=name, remove=False)
        state, image_dir = _require_worker(images=images, name=name)
    base: Path = image_dir / "base"
    configuration: WorkerImage = _worker_image(base=base)
    overlays: tuple[Path, ...] = _stored_overlays(
        state=state,
        directory=image_dir / "instances",
    )
    if len(overlays) != len(configuration.disks):
        msg = "Worker overlay count no longer matches the image"
        raise ExportError(msg)
    qemu_img: str | None = which(cmd="qemu-img")
    if qemu_img is None:
        msg = "qemu-img is required to seal QEMU workers"
        raise ExportError(msg)
    replacements: list[tuple[Path, Path]] = []
    for disk, overlay in zip(configuration.disks, overlays, strict=True):
        destination: Path = base / disk.path
        temporary: Path = destination.with_suffix(
            suffix=destination.suffix + ".conjure-commit",
        )
        temporary.unlink(missing_ok=True)
        converted: CompletedProcess[str] = run(
            args=[
                qemu_img,
                "convert",
                "-O",
                "qcow2",
                "-c",
                str(object=overlay),
                str(object=temporary),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if converted.returncode:
            for pending, _ in replacements:
                pending.unlink(missing_ok=True)
            temporary.unlink(missing_ok=True)
            detail: str = converted.stderr[-400:]
            msg = f"qemu-img commit conversion failed: {detail}"
            raise ExportError(msg)
        replacements.append((temporary, destination))
    for temporary, destination in replacements:
        _ = temporary.replace(target=destination)
    variables_text: Json | None = state.get("firmware_vars")
    if (
        configuration.firmware_vars is not None
        and isinstance(variables_text, str)
        and variables_text
        and Path(variables_text).is_file()
    ):
        copy2(src=Path(variables_text), dst=base / configuration.firmware_vars)
    _refresh_committed_assets(base=base, configuration=configuration)
    _upgrade_legacy_bundle(
        base=base,
        ssh_port=configuration.ssh_guest_port,
        qemu_img=qemu_img,
    )
    image: str = _text(value=state.get("image"), default=image_dir.name)
    archive: Path = _archive_path(images=images, image=image, backend="qemu")
    output: Path = _write_sealed_archive(
        base=base,
        image=image,
        archive=archive,
    )
    worker_stop(images=images, name=name, remove=True)
    return output


def worker_stop(*, images: Path, name: str, remove: bool) -> None:
    """Stop one worker, optionally deleting its runtime state.

    Args:
        images: Images root directory.
        name: Worker name.
        remove: Also remove overlay/state files or the container.



    Raises:
        ExportError: When the worker is missing or the operation fails.

    """
    root: Path = worker_root(destination=images)
    found: dict[str, Json] | None
    image_dir: Path | None
    found, image_dir = find_worker(root=root, name=name)
    msg: str
    if found is None or image_dir is None:
        msg = f"Unknown worker: {name}"
        raise ExportError(msg)
    alive: bool = worker_alive(state=found)
    if found.get("backend") == "docker":
        if alive or remove:
            container: str = _text(value=found.get("container"), default=name)
            result: CompletedProcess[bytes] = run(
                args=["docker", "rm", "-f", container]
                if remove
                else ["docker", "stop", container],
                stdout=DEVNULL,
                stderr=DEVNULL,
                check=False,
            )
            if result.returncode:
                operation: str = "remove" if remove else "stop"
                msg = f"Docker failed to {operation} {name}"
                raise ExportError(msg)
    elif alive:
        _stop_qemu(state=found)
    found["status"] = "stopped"
    found["pid"] = 0
    if remove:
        _remove_runtime_files(state=found, directory=image_dir / "instances")
        _state_path(root=image_dir, name=name).unlink(missing_ok=True)
    else:
        _state_save(root=image_dir, name=name, state=found)
    stdout.write(f"{'removed' if remove else 'stopped'} {name}\n")


def _stop_qemu(*, state: dict[str, Json]) -> None:
    """Request guest shutdown, then terminate only as a bounded fallback.

    Args:
        state: Running QEMU worker state.

    """
    shutdown: str = (
        "shutdown /s /t 0"
        if state.get("guest_os") == "windows"
        else "sudo shutdown -h now"
    )
    _ = run(
        args=ssh_argv(state=state, command=shutdown),
        stdout=DEVNULL,
        stderr=DEVNULL,
        check=False,
    )
    if _wait_stopped(
        state=state,
        deadline=monotonic() + Constants.shutdown_timeout,
    ):
        return
    pid: Json | None = state.get("pid")
    if not isinstance(pid, int) or pid <= 0:
        return
    with suppress(OSError):
        kill(pid, SIGTERM)
    if _wait_stopped(
        state=state,
        deadline=monotonic() + Constants.force_timeout,
    ):
        return
    with suppress(OSError):
        kill(pid, SIGKILL)


def _wait_stopped(*, state: dict[str, Json], deadline: float) -> bool:
    """Wait until a managed process is no longer alive.

    Args:
        state: Worker state used for liveness checks.
        deadline: Monotonic deadline.

    Returns:
        ``True`` when the process exits before the deadline.

    """
    while monotonic() < deadline:
        if not worker_alive(state=state):
            return True
        sleep(0.1)
    return not worker_alive(state=state)


def _remove_runtime_files(*, state: dict[str, Json], directory: Path) -> None:
    """Delete disposable files owned by one worker instance.

    Args:
        state: Worker state carrying managed paths.
        directory: Instance directory allowed to contain removable paths.

    Raises:
        ExportError: When a recorded path escapes the instance directory.

    """
    overlays: Json | None = state.get("overlays")
    paths: list[str] = (
        [item for item in overlays if isinstance(item, str)]
        if isinstance(overlays, list)
        else []
    )
    legacy_overlay: Json | None = state.get("overlay")
    if isinstance(legacy_overlay, str) and legacy_overlay not in paths:
        paths.append(legacy_overlay)
    for key in ("log", "pidfile", "firmware_vars"):
        value: Json | None = state.get(key)
        if isinstance(value, str):
            paths.append(value)
    for value in paths:
        if value:
            candidate: Path = Path(value).resolve()
            try:
                _ = candidate.relative_to(directory.resolve())
            except ValueError as error:
                msg: str = f"Unsafe worker runtime path: {candidate}"
                raise ExportError(msg) from error
            candidate.unlink(missing_ok=True)


def find_worker(
    *,
    root: Path,
    name: str,
) -> tuple[dict[str, Json] | None, Path | None]:
    """Locate one stored worker state by name.

    Args:
        root: Worker state root.
        name: Worker name.

    Returns:
        ``(state, image_dir)`` or ``(None, None)``.

    """
    for candidate in image_directories(root=root):
        try:
            return (state_load(root=candidate, name=name), candidate)
        except ExportError:
            continue
    return (None, None)


def worker_ps(*, images: Path) -> None:
    """List managed workers and their liveness.

    Args:
        images: Images root directory.

    """
    rows: list[str] = [
        f"{state.get('name')}\t{state.get('backend')}"
        f"\t{state.get('image')}\t{state.get('port')}"
        f"\t{'running' if worker_alive(state=state) else 'stopped'}"
        for image_dir in image_directories(
            root=worker_root(destination=images),
        )
        for state in _states(root=image_dir)
    ]
    stdout.write(
        "NAME\tBACKEND\tIMAGE\tPORT\tSTATUS\n" + "\n".join(rows) + "\n",
    )


def worker_images(*, images: Path) -> None:
    """List prepared worker images in the archive directory.

    Args:
        images: Images root directory.

    """
    rows: dict[tuple[str, str], str] = {}
    archive: Path
    archives: list[Path] = [
        archive
        for directory in (images / "qemu", images / "docker")
        for archive in directory.glob(pattern="*/*.tar*")
    ]
    for archive in sorted(archives):
        archive_name: str = archive.name.removesuffix(".chunks")
        kind: str = (
            "qemu"
            if archive_name.endswith("-qemu.tar.xz")
            else "docker"
            if archive_name.endswith("-docker.tar")
            else "other"
        )
        if kind != "other":
            suffix: str = f"-{kind}"
            archive_path: Path = Path(archive_name)
            name: str = archive_path.stem.removesuffix(".tar").removesuffix(
                suffix,
            )
            status: str = "chunks" if archive.is_dir() else "archive"
            rows[(name, kind)] = status
    image_directory: Path
    for image_directory in image_directories(
        root=worker_root(destination=images),
    ):
        if (image_directory / "base" / "manifest.json").is_file():
            rows[(image_directory.name.removesuffix("-qemu"), "qemu")] = (
                "prepared"
            )
    rendered: list[str] = [
        f"{name}\t{kind}\t{status}"
        for (name, kind), status in sorted(rows.items())
    ]
    stdout.write("IMAGE\tTYPE\tSTATUS\n" + "\n".join(rendered) + "\n")


def worker_logs(*, images: Path, name: str) -> None:
    """Print QEMU serial output or docker logs for one worker.

    Args:
        images: Images root directory.
        name: Worker name.



    Raises:
        ExportError: When the worker is missing or the operation fails.

    """
    root: Path = worker_root(destination=images)
    found, image_dir = find_worker(root=root, name=name)
    msg: str
    if found is None or image_dir is None:
        msg = f"Unknown worker: {name}"
        raise ExportError(msg)
    if found.get("backend") == "docker":
        _ = run(args=["docker", "logs", name], check=False)
        return
    log_file: Json | None = found.get("log")
    if isinstance(log_file, str) and log_file:
        candidate: Path = Path(log_file).resolve()
        try:
            _ = candidate.relative_to((image_dir / "instances").resolve())
        except ValueError as error:
            msg = f"Unsafe worker log path: {candidate}"
            raise ExportError(msg) from error
        if candidate.is_file():
            stdout.write(candidate.read_text(encoding="utf-8"))


def worker_inspect(*, images: Path, name: str) -> None:
    """Print stored state for one worker.

    Args:
        images: Images root directory.
        name: Worker name.



    Raises:
        ExportError: When the worker is missing or the operation fails.

    """
    root: Path = worker_root(destination=images)
    found, _ = find_worker(root=root, name=name)
    msg: str
    if found is None:
        msg = f"Unknown worker: {name}"
        raise ExportError(msg)
    found["alive"] = worker_alive(state=found)
    stdout.write(dumps(obj=found, indent=2) + "\n")
