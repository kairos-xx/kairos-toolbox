"""Build unattended, SSH-ready Windows QEMU worker images from ISOs."""

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from hashlib import sha256
from json import dumps
from lzma import PRESET_EXTREME, LZMAFile
from os import kill
from pathlib import Path
from platform import machine as host_machine
from secrets import token_urlsafe
from shutil import copy2, which
from signal import SIGTERM
from socket import AF_INET, AF_UNIX, SOCK_STREAM, socket
from subprocess import DEVNULL, CompletedProcess, run
from tarfile import PAX_FORMAT, TarFile
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from typing import TYPE_CHECKING, Final, Literal, final

from tools.conjure.qemu_images import ExportError, Json
from tools.conjure.qemu_workers import archive_directory, keys_root

if TYPE_CHECKING:
    from _hashlib import HASH
type WindowsArchitecture = Literal["amd64", "arm64"]


@final
class Constants:
    """Group Windows image-builder defaults.

    Attributes:
        username: Provisioned administrator and SSH account.
        memory_mib: Installer memory allocation.
        cpu_cores: Installer virtual CPU count.
        disk_size: Virtual system disk size.
        install_timeout_seconds: Maximum unattended installation duration.
        ssh_poll_seconds: Delay between SSH readiness probes.
        sha256_length: Required hexadecimal digest length.

    """

    username: Final[str] = "conjure"
    memory_mib: Final[int] = 4096
    cpu_cores: Final[int] = 2
    disk_size: Final[str] = "64G"
    install_timeout_seconds: Final[float] = 7200.0
    ssh_poll_seconds: Final[float] = 2.0
    sha256_length: Final[int] = 64


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class WindowsIsoSource:
    """Describe one Windows installer used for a provisioned worker.

    Attributes:
        iso: Official Windows installer ISO.
        architecture: Guest CPU architecture.
        image_index: WIM image index selected by unattended setup.
        sha256: Required lowercase ISO SHA-256 digest.
        python_installer_url: Official architecture-specific Python installer.
        python_version: Python version verified after installation.
        language: Installer language present in the ISO.
        python_installer: Optional cached Python installer.
        product_key: Optional edition-selecting installation key.
        driver_iso: Optional signed guest-driver ISO.

    """

    iso: Path
    architecture: WindowsArchitecture
    image_index: int
    sha256: str
    python_installer_url: str
    language: str
    python_version: str = "3.13.9"
    python_installer: Path | None = None
    product_key: str | None = None
    driver_iso: Path | None = None

    @property
    def name(self) -> str:
        """Return the stable architecture-specific image name.

        Returns:
            Architecture-specific Windows worker name.

        """
        return f"windows-{self.architecture}"

    def __post_init__(self) -> None:
        """Validate immutable source coordinates."""
        if self.image_index <= 0:
            msg: str = "Windows WIM image index must be positive"
            raise ValueError(msg)
        if len(self.sha256) != Constants.sha256_length:
            msg = "Windows ISO SHA-256 must contain 64 hexadecimal digits"
            raise ValueError(msg)
        if not self.language:
            msg = "Windows installer language must not be empty"
            raise ValueError(msg)


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class WindowsBuildOptions:
    """Configure unattended Windows image construction.

    Attributes:
        memory_mib: Installer memory allocation.
        cpu_cores: Installer virtual CPU count.
        disk_size: QEMU virtual disk size.
        install_timeout_seconds: Maximum wait for authenticated SSH.
        qemu_img: QEMU image executable.
        answer_media_tool: Host tool used to construct answer media.
        temporary_directory: Optional build workspace root.
        answer_template: Optional unattended XML template override.
        provision_template: Optional PowerShell template override.

    """

    memory_mib: int = Constants.memory_mib
    cpu_cores: int = Constants.cpu_cores
    disk_size: str = Constants.disk_size
    install_timeout_seconds: float = Constants.install_timeout_seconds
    qemu_img: str = "qemu-img"
    answer_media_tool: str = "hdiutil"
    temporary_directory: Path | None = None
    answer_template: Path | None = None
    provision_template: Path | None = None


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class InstallLaunch:
    """Group paths and ports used by one installer QEMU process.

    Attributes:
        disk: Guest system disk.
        answer_media: Removable unattended setup media.
        firmware_code: Read-only UEFI firmware code.
        firmware_vars: Writable UEFI variable store.
        port: Host-forwarded SSH port.
        pid_file: QEMU daemon process identifier file.
        log_file: Guest serial log.
        monitor_file: QEMU monitor socket.

    """

    disk: Path
    answer_media: Path
    firmware_code: Path
    firmware_vars: Path
    port: int
    pid_file: Path
    log_file: Path
    monitor_file: Path


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class BundleInputs:
    """Group files copied into one portable Windows bundle.

    Attributes:
        disk: Provisioned guest system disk.
        firmware_code: UEFI firmware code.
        firmware_vars: Installed UEFI variable store.
        identity: Private SSH identity.
        public_key: Matching SSH public key.

    """

    disk: Path
    firmware_code: Path
    firmware_vars: Path
    identity: Path
    public_key: Path


def digest(*, path: Path) -> str:
    """Return the SHA-256 digest of a file.

    Args:
        path: File to hash.

    Returns:
        Lowercase hexadecimal digest.

    """
    digest: HASH = sha256()
    with path.open(mode="rb") as stream:
        while data := stream.read(1024 * 1024):
            digest.update(data)
    return digest.hexdigest()


def ensure_identity(*, directory: Path) -> tuple[Path, Path]:
    """Create or reuse the worker SSH identity.

    Args:
        directory: Directory receiving the keypair.

    Returns:
        Private and public key paths.

    Raises:
        ExportError: When ``ssh-keygen`` fails.

    """
    private: Path = directory / "id_ed25519"
    public: Path = private.with_suffix(suffix=".pub")
    if private.is_file() and public.is_file():
        return private, public
    directory.mkdir(parents=True, exist_ok=True)
    result: CompletedProcess[bytes] = run(
        args=[
            "ssh-keygen",
            "-q",
            "-t",
            "ed25519",
            "-N",
            "",
            "-f",
            str(object=private),
        ],
        stdout=DEVNULL,
        stderr=DEVNULL,
        check=False,
    )
    if result.returncode or not private.is_file() or not public.is_file():
        msg: str = "ssh-keygen failed for the Windows worker identity"
        raise ExportError(msg)
    return private, public


def _render_template(*, template: Path, replacements: dict[str, str]) -> str:
    """Render a checked-in deployment template using explicit tokens.

    Args:
        template: External template file.
        replacements: Token values keyed without braces.

    Returns:
        Fully rendered template text.

    """
    rendered: str = template.read_text(encoding="utf-8")
    for token, value in replacements.items():
        rendered = rendered.replace(f"{{{{{token}}}}}", value)
    return rendered


def unattend(
    *,
    source: WindowsIsoSource,
    password: str,
    template: Path,
) -> str:
    """Render an unattended Windows setup answer file.

    Args:
        source: Installer architecture, index, language, and product key.
        password: One-time local administrator password.
        template: External unattended-setup XML template.

    Returns:
        Complete ``Autounattend.xml`` document.

    """
    component_arch: str = (
        "amd64" if source.architecture == "amd64" else "arm64"
    )
    return _render_template(
        template=template,
        replacements={
            "ARCHITECTURE": component_arch,
            "IMAGE_INDEX": str(object=source.image_index),
            "LANGUAGE": source.language,
            "PASSWORD": password,
            "PRODUCT_KEY_XML": (
                ""
                if source.product_key is None
                else (
                    "<ProductKey><Key>"
                    f"{source.product_key}"
                    "</Key><WillShowUI>Never</WillShowUI></ProductKey>"
                )
            ),
        },
    )


def download(*, url: str, destination: Path) -> None:
    """Download one required installer with curl.

    Args:
        url: HTTPS source URL.
        destination: Local output file.

    Raises:
        ExportError: When curl fails.

    """
    if destination.is_file():
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    result: CompletedProcess[str] = run(
        args=[
            "curl",
            "-fL",
            "--retry",
            "3",
            "-o",
            str(object=destination),
            url,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        msg: str = f"Python installer download failed: {result.stderr[-400:]}"
        raise ExportError(msg)


def answer_media(
    *,
    directory: Path,
    source: WindowsIsoSource,
    public_key: Path,
    password: str,
    options: WindowsBuildOptions,
) -> Path:
    """Create directory-backed FAT media with setup and provisioning inputs.

    Args:
        directory: Build workspace.
        source: Windows source declaration.
        public_key: Worker public key.
        password: One-time local password.
        options: Build tools and external template locations.

    Returns:
        Directory exposed to QEMU as removable FAT media.

    Raises:
        ExportError: When answer media cannot be constructed.

    """
    content: Path = directory / "answer"
    content.mkdir(parents=True, exist_ok=True)
    python_filename: str = (
        f"python-{source.python_version}-{source.architecture}.exe"
    )
    installer: Path = content / python_filename
    if source.python_installer is None:
        download(url=source.python_installer_url, destination=installer)
    else:
        copy2(src=source.python_installer, dst=installer)
    (content / "Autounattend.xml").write_text(
        data=unattend(
            source=source,
            password=password,
            template=options.answer_template
            or Path(__file__).parent
            / "templates/images/windows/setup/Autounattend.xml",
        ),
        encoding="utf-8",
    )
    (content / "provision.ps1").write_text(
        data=_render_template(
            template=options.provision_template
            or Path(__file__).parent
            / "templates/images/windows/provision/provision.ps1",
            replacements={
                "PUBLIC_KEY": public_key.read_text(encoding="utf-8")
                .strip()
                .replace("'", "''"),
                "PYTHON_INSTALLER": python_filename,
                "DRIVER_ARCHITECTURE": (
                    "ARM64" if source.architecture == "arm64" else "amd64"
                ),
            },
        ),
        encoding="utf-8",
    )
    media: Path = directory / "answer.dmg"
    result: CompletedProcess[str] = run(
        args=[
            options.answer_media_tool,
            "create",
            "-size",
            "64m",
            "-fs",
            "MS-DOS",
            "-volname",
            "CONJURE",
            "-srcfolder",
            str(object=content),
            "-format",
            "UDRW",
            str(object=media),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode or not media.is_file():
        msg: str = f"FAT answer-media creation failed: {result.stderr[-400:]}"
        raise ExportError(msg)
    return media


def _firmware(*, architecture: WindowsArchitecture) -> tuple[Path, Path]:
    """Resolve QEMU firmware code and variables templates.

    Args:
        architecture: Guest architecture.

    Returns:
        Firmware code and variables paths.

    Raises:
        ExportError: When firmware is unavailable.

    """
    share: Path = Path("/opt/homebrew/share/qemu")
    code: Path = share / (
        "edk2-aarch64-code.fd"
        if architecture == "arm64"
        else "edk2-x86_64-code.fd"
    )
    variables: Path = share / (
        "edk2-arm-vars.fd" if architecture == "arm64" else "edk2-i386-vars.fd"
    )
    if not code.is_file() or not variables.is_file():
        msg: str = f"QEMU UEFI firmware is unavailable for {architecture}"
        raise ExportError(msg)
    return code, variables


def _free_port() -> int:
    """Reserve and return one free loopback TCP port.

    Returns:
        Ephemeral port number.

    """
    with socket(family=AF_INET, type=SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _ssh_ready(*, port: int, deadline: float) -> bool:
    """Wait for the Windows SSH banner.

    Args:
        port: Forwarded host port.
        deadline: Monotonic deadline.

    Returns:
        Whether an SSH banner answered.

    """
    while monotonic() < deadline:
        try:
            with socket(family=AF_INET, type=SOCK_STREAM) as probe:
                probe.settimeout(2.0)
                probe.connect(("127.0.0.1", port))
                if probe.recv(4).startswith(b"SSH"):
                    return True
        except OSError:
            pass
        sleep(Constants.ssh_poll_seconds)
    return False


def install_arguments(
    *,
    source: WindowsIsoSource,
    options: WindowsBuildOptions,
    launch: InstallLaunch,
) -> list[str]:
    """Render the QEMU unattended-install command.

    Args:
        source: Windows source declaration.
        options: Build options.
        launch: Installer paths and forwarded port.

    Returns:
        QEMU argument vector.

    """
    host_arch: str = host_machine().lower()
    matching: bool = (
        source.architecture == "arm64" and host_arch in {"arm64", "aarch64"}
    ) or (source.architecture == "amd64" and host_arch in {"amd64", "x86_64"})
    accelerator: str = "hvf" if matching else "tcg"
    binary: str = (
        "qemu-system-aarch64"
        if source.architecture == "arm64"
        else "qemu-system-x86_64"
    )
    arguments: list[str] = [
        binary,
        "-machine",
        "virt" if source.architecture == "arm64" else "q35",
        "-accel",
        accelerator,
        "-cpu",
        "host" if accelerator == "hvf" else "max",
        "-m",
        str(object=options.memory_mib),
        "-smp",
        str(object=options.cpu_cores),
        "-drive",
        f"file={launch.firmware_code},if=pflash,format=raw,readonly=on",
        "-drive",
        f"file={launch.firmware_vars},if=pflash,format=raw",
        "-drive",
        f"file={launch.disk},if=none,format=qcow2,id=system",
        "-device",
        "nvme,drive=system,serial=conjure",
        "-device",
        "qemu-xhci,id=xhci",
        "-device",
        "usb-kbd",
        "-drive",
        (
            f"file="
            f"{source.iso.resolve()}"
            f",if=none,media=cdrom,readonly=on,id=install"
        ),
        "-device",
        "usb-storage,drive=install",
        "-drive",
        f"file={launch.answer_media},if=none,format=raw,id=answer",
        "-device",
        "usb-storage,drive=answer,removable=on",
        "-netdev",
        f"user,id=net0,hostfwd=tcp:127.0.0.1:{launch.port}-:22",
        "-device",
        (
            "virtio-net-pci,netdev=net0"
            if source.driver_iso is not None
            else "e1000,netdev=net0"
        ),
        "-display",
        "none",
        "-serial",
        f"file:{launch.log_file}",
        "-daemonize",
        "-pidfile",
        str(object=launch.pid_file),
        "-monitor",
        f"unix:{launch.monitor_file},server=on,wait=off",
    ]
    if source.architecture == "arm64":
        arguments[1:1] = ["-device", "ramfb"]
    if source.architecture == "amd64":
        arguments[1:1] = ["-boot", "menu=off,once=d"]
    if source.driver_iso is not None:
        arguments += [
            "-drive",
            (
                f"file="
                f"{source.driver_iso}"
                f",if=none,media=cdrom,readonly=on,id=drivers"
            ),
            "-device",
            "usb-storage,drive=drivers,removable=on",
        ]
    return arguments


def _boot_installer(*, monitor_file: Path) -> None:
    """Press a key through QEMU's monitor for bootable Windows media.

    Args:
        monitor_file: QEMU monitor socket.

    Raises:
        ExportError: When the monitor does not become ready.

    """
    deadline: float = monotonic() + 20.0
    while monotonic() < deadline:
        try:
            with socket(family=AF_UNIX, type=SOCK_STREAM) as monitor:
                monitor.connect(str(object=monitor_file))
                attempts_remaining: int = 5
                while attempts_remaining:
                    sleep(2.0)
                    monitor.sendall(b"sendkey spc\n")
                    attempts_remaining -= 1
                return
        except OSError:
            sleep(0.25)
    msg: str = "QEMU monitor did not become ready for installer boot"
    raise ExportError(msg)


def _authenticated(*, port: int, identity: Path) -> bool:
    """Verify key authentication and Python readiness.

    Args:
        port: Forwarded SSH port.
        identity: Private worker key.

    Returns:
        Whether the readiness command succeeded.

    """
    result: CompletedProcess[str] = run(
        args=[
            "ssh",
            "-i",
            str(object=identity),
            "-p",
            str(object=port),
            "-o",
            "StrictHostKeyChecking=no",
            "-o",
            "UserKnownHostsFile=/dev/null",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=8",
            f"{Constants.username}@127.0.0.1",
            "python --version",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode == 0


def _wait_install(
    *,
    port: int,
    identity: Path,
    pid: int,
    deadline: float,
) -> None:
    """Wait for setup, SSH, and Python readiness.

    Args:
        port: Forwarded SSH port.
        identity: Private worker key.
        pid: QEMU process identifier.
        deadline: Monotonic deadline.

    Raises:
        ExportError: When QEMU exits or readiness times out.

    """
    while monotonic() < deadline:
        try:
            kill(pid, 0)
        except OSError as error:
            msg: str = "Windows installer QEMU exited before SSH readiness"
            raise ExportError(msg) from error
        if _ssh_ready(
            port=port,
            deadline=min(deadline, monotonic() + 5.0),
        ) and _authenticated(port=port, identity=identity):
            return
        sleep(Constants.ssh_poll_seconds)
    msg = f"Windows installation did not become SSH-ready on port {port}"
    raise ExportError(msg)


def _shutdown(*, port: int, identity: Path, pid: int) -> None:
    """Shut down the installed guest and wait for QEMU to exit.

    Args:
        port: Forwarded SSH port.
        identity: Private worker key.
        pid: QEMU process identifier.

    Raises:
        ExportError: When QEMU does not exit after shutdown.

    """
    _ = run(
        args=[
            "ssh",
            "-i",
            str(object=identity),
            "-p",
            str(object=port),
            "-o",
            "StrictHostKeyChecking=no",
            "-o",
            "UserKnownHostsFile=/dev/null",
            f"{Constants.username}@127.0.0.1",
            "shutdown /s /t 0",
        ],
        stdout=DEVNULL,
        stderr=DEVNULL,
        check=False,
    )
    deadline: float = monotonic() + 120.0
    while monotonic() < deadline:
        try:
            kill(pid, 0)
        except OSError:
            return
        sleep(2.0)
    kill(pid, SIGTERM)
    msg: str = "Windows guest required termination after shutdown timeout"
    raise ExportError(msg)


def write_bundle(
    *,
    bundle: Path,
    source: WindowsIsoSource,
    inputs: BundleInputs,
    options: WindowsBuildOptions,
) -> None:
    """Write the portable runtime bundle around a provisioned disk.

    Args:
        bundle: Bundle output root.
        source: Windows source declaration.
        inputs: Provisioned disk, firmware, and SSH identity files.
        options: Resource settings recorded for runtime launches.

    """
    disk_output: Path = bundle / "disk" / "base.qcow2"
    disk_output.parent.mkdir(parents=True, exist_ok=True)
    _ = inputs.disk.replace(target=disk_output)
    firmware_directory: Path = bundle / "firmware"
    firmware_directory.mkdir(parents=True, exist_ok=True)
    copy2(src=inputs.firmware_code, dst=firmware_directory / "code.fd")
    copy2(src=inputs.firmware_vars, dst=firmware_directory / "vars.fd")
    ssh_directory: Path = bundle / "ssh"
    ssh_directory.mkdir(parents=True, exist_ok=True)
    copy2(src=inputs.identity, dst=ssh_directory / "id_ed25519")
    copy2(src=inputs.public_key, dst=ssh_directory / "id_ed25519.pub")
    runtime: dict[str, Json] = {
        "schema_version": 1,
        "architecture": "aarch64"
        if source.architecture == "arm64"
        else "x86_64",
        "qemu_binary": "qemu-system-aarch64"
        if source.architecture == "arm64"
        else "qemu-system-x86_64",
        "machine": "virt" if source.architecture == "arm64" else "q35",
        "memory_mib": options.memory_mib,
        "cpu_cores": options.cpu_cores,
        "acceleration": "auto",
        "guest_os": "windows",
        "disks": [
            {
                "path": "disk/base.qcow2",
                "format": "qcow2",
                "interface": "nvme",
            },
        ],
        "firmware": {"code": "firmware/code.fd", "vars": "firmware/vars.fd"},
        "cloud_init": {"seed": None},
        "network": {
            "device": (
                "virtio-net-pci" if source.driver_iso is not None else "e1000"
            ),
            "ssh_guest_port": 22,
        },
        "ssh": {
            "user": Constants.username,
            "identity": "ssh/id_ed25519",
            "readiness_command": "python --version",
            "readiness_timeout_seconds": 600,
        },
    }
    runtime_path: Path = bundle / "runtime" / "qemu.json"
    runtime_path.parent.mkdir(parents=True, exist_ok=True)
    runtime_path.write_text(
        data=dumps(obj=runtime, indent=2) + "\n",
        encoding="utf-8",
    )
    manifest: dict[str, Json] = {
        "schema_version": 2,
        "name": source.name,
        "architecture": runtime["architecture"],
        "guest_os": "windows",
        "source_iso": source.iso.name,
        "source_sha256": source.sha256,
        "image_index": source.image_index,
        "python_version": source.python_version,
        "runtime": "runtime/qemu.json",
    }
    (bundle / "manifest.json").write_text(
        data=dumps(obj=manifest, indent=2) + "\n",
        encoding="utf-8",
    )


def archive(*, bundle: Path, destination: Path) -> None:
    """Compress one portable Windows bundle atomically.

    Args:
        bundle: Complete bundle directory.
        destination: Final ``tar.xz`` path.

    """
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial: Path = destination.with_suffix(
        suffix=destination.suffix + ".partial",
    )
    partial.unlink(missing_ok=True)
    with (
        LZMAFile(filename=partial, mode="wb", preset=9 | PRESET_EXTREME) as xz,
        TarFile.open(fileobj=xz, mode="w|", format=PAX_FORMAT) as archive,
    ):
        archive.add(name=bundle, arcname=bundle.name)
    _ = partial.replace(target=destination)


def _validated_iso(
    *,
    source: WindowsIsoSource,
    options: WindowsBuildOptions,
) -> None:
    """Validate source files and required host executables.

    Args:
        source: Windows installer declaration.
        options: Host build settings.

    Raises:
        ExportError: When media, checksums, drivers, or tools are invalid.

    """
    iso: Path = source.iso.expanduser().resolve()
    if not iso.is_file():
        msg: str = f"Windows installer ISO does not exist: {iso}"
        raise ExportError(msg)
    if digest(path=iso) != source.sha256.lower():
        msg = f"Windows installer ISO checksum mismatch: {iso}"
        raise ExportError(msg)
    if source.driver_iso is not None and not source.driver_iso.is_file():
        msg = f"Windows driver ISO does not exist: {source.driver_iso}"
        raise ExportError(msg)
    if which(cmd=options.qemu_img) is None:
        msg = f"QEMU image executable not found: {options.qemu_img}"
        raise ExportError(msg)


def build_windows_iso_image(
    *,
    source: WindowsIsoSource,
    destination: Path,
    options: WindowsBuildOptions | None = None,
) -> Path:
    """Install, provision, validate, and archive one Windows worker image.

    Args:
        source: Official Windows ISO declaration.
        destination: Images workspace root.
        options: Optional build overrides.

    Returns:
        Complete QEMU archive path.

    Raises:
        ExportError: When validation, setup, or provisioning fails.

    """
    selected: WindowsBuildOptions = options or WindowsBuildOptions()
    _validated_iso(source=source, options=selected)
    private, public = ensure_identity(
        directory=keys_root(destination=destination),
    )
    temporary_root: Path | None = (
        None
        if selected.temporary_directory is None
        else selected.temporary_directory.expanduser().resolve()
    )
    if temporary_root is not None:
        temporary_root.mkdir(parents=True, exist_ok=True)
    archive_path: Path = (
        archive_directory(
            images=destination,
            backend="qemu",
            image=source.name,
        )
        / f"{source.name}-qemu.tar.xz"
    )
    with TemporaryDirectory(
        prefix=f"conjure-{source.name}-",
        dir=temporary_root,
    ) as temporary_text:
        work: Path = Path(temporary_text)
        disk: Path = work / "system.qcow2"
        created: CompletedProcess[str] = run(
            args=[
                selected.qemu_img,
                "create",
                "-f",
                "qcow2",
                str(object=disk),
                selected.disk_size,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if created.returncode:
            msg: str = (
                f"Windows system disk creation failed: {created.stderr[-400:]}"
            )
            raise ExportError(msg)
        answer: Path = answer_media(
            directory=work,
            source=source,
            public_key=public,
            password=token_urlsafe(nbytes=32),
            options=selected,
        )
        code, clean_vars = _firmware(architecture=source.architecture)
        install_vars: Path = work / "install-vars.fd"
        copy2(src=clean_vars, dst=install_vars)
        port: int = _free_port()
        pid_file: Path = work / "qemu.pid"
        log_file: Path = work / "serial.log"
        monitor_file: Path = work / "monitor.sock"
        arguments: list[str] = install_arguments(
            source=source,
            options=selected,
            launch=InstallLaunch(
                disk=disk,
                answer_media=answer,
                firmware_code=code,
                firmware_vars=install_vars,
                port=port,
                pid_file=pid_file,
                log_file=log_file,
                monitor_file=monitor_file,
            ),
        )
        started: CompletedProcess[str] = run(
            args=arguments,
            capture_output=True,
            text=True,
            check=False,
        )
        if started.returncode or not pid_file.is_file():
            msg = f"Windows installer QEMU failed: {started.stderr[-400:]}"
            raise ExportError(msg)
        pid: int = int(pid_file.read_text(encoding="utf-8").strip())
        try:
            _boot_installer(monitor_file=monitor_file)
            _wait_install(
                port=port,
                identity=private,
                pid=pid,
                deadline=monotonic() + selected.install_timeout_seconds,
            )
            _shutdown(port=port, identity=private, pid=pid)
        except (ExportError, OSError, KeyboardInterrupt):
            with suppress(OSError):
                kill(pid, SIGTERM)
            raise
        bundle: Path = work / f"{source.name}-qemu"
        write_bundle(
            bundle=bundle,
            source=source,
            inputs=BundleInputs(
                disk=disk,
                firmware_code=code,
                firmware_vars=install_vars,
                identity=private,
                public_key=public,
            ),
            options=selected,
        )
        archive(bundle=bundle, destination=archive_path)
    return archive_path
