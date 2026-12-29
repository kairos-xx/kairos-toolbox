"""Standalone-QEMU image building: download, extract, export, docker.

This module holds the agnostic image-building core shared by
``tools_pipelines/conjure/utm_qemu_export.py`` and other drivers. It produces
self-contained QEMU bundles (disk + firmware + cloud-init seed + SSH keys) and
minimal Python+SSH docker image archives.

"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from datetime import datetime
from hashlib import new as hash_new
from hashlib import sha256
from http import HTTPStatus
from http.client import HTTPException, HTTPResponse, HTTPSConnection
from json import JSONDecodeError, dumps, loads
from lzma import PRESET_EXTREME, LZMAFile
from os import uname
from pathlib import Path
from plistlib import load as plist_load
from re import sub as re_sub
from shlex import quote as shell_quote
from shutil import copy2, rmtree, which
from stat import S_IXUSR
from subprocess import DEVNULL, CompletedProcess, run
from sys import stdout
from tarfile import PAX_FORMAT, TarFile, TarInfo, is_tarfile
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Final, Literal
from urllib.parse import SplitResult, quote, urlencode, urljoin, urlsplit
from zipfile import ZipFile, ZipInfo, is_zipfile

from tools.arach import Download, DownloadError, DownloadManager
from tools.conjure.archive_chunks import archive_exists

if TYPE_CHECKING:
    from _hashlib import HASH
type Json = bool | int | float | str | list[Json] | dict[str, Json] | None
type Plist = (
    bytes
    | str
    | int
    | float
    | bool
    | dict[str, Plist]
    | list[Plist]
    | datetime
    | None
)


class Constants:
    """Group module-level constants.

    Attributes:
        disks: Grouped module constant.
        arch: Grouped module constant.
        hcp_vagrant_api: Grouped module constant.
        redirects: Grouped module constant.

    """

    disks: Final[frozenset[str]] = frozenset(
        {".qcow", ".qcow2", ".img", ".raw", ".vhd", ".vhdx", ".vmdk"},
    )
    arch: Final[dict[str, str]] = {
        "arm64": "aarch64",
        "aarch64": "aarch64",
        "x86_64": "x86_64",
        "x64": "x86_64",
        "i386": "i386",
        "riscv64": "riscv64",
    }
    hcp_vagrant_api: Final[str] = (
        "https://api.cloud.hashicorp.com/vagrant/2022-09-30"
    )
    redirects: Final[frozenset[HTTPStatus]] = frozenset(
        {
            HTTPStatus.MOVED_PERMANENTLY,
            HTTPStatus.FOUND,
            HTTPStatus.SEE_OTHER,
            HTTPStatus.TEMPORARY_REDIRECT,
            HTTPStatus.PERMANENT_REDIRECT,
        },
    )


class ExportError(RuntimeError):
    """Export failure."""


@dataclass(frozen=True, slots=True)
class Asset:
    """Describe one exported file and its conversion result.

    Attributes:
        source: Asset path inside the source bundle.
        output: Asset path inside the exported bundle.
        kind: Asset category: ``disk``, ``media``, ``firmware`` or
            ``resource``.
        source_bytes: Original asset size in bytes.
        output_bytes: Exported asset size in bytes.
        sha256: SHA-256 hex digest of the exported file.
        converted: Whether ``qemu-img`` rewrote the asset.

    """

    source: str
    output: str
    kind: str
    source_bytes: int
    output_bytes: int
    sha256: str
    converted: bool


@dataclass(frozen=True, slots=True)
class Vm:
    """Describe one exported standalone-QEMU virtual machine.

    Attributes:
        name: Virtual machine display name.
        architecture: Guest CPU architecture.
        machine: QEMU machine type, when advertised by UTM.
        memory_mib: Guest memory size in MiB, when advertised.
        cpu_cores: Guest vCPU count, when advertised.
        qemu_binary: ``qemu-system-*`` executable for the guest.
        assets: Files exported alongside the launch script.
        firmware: Bundled UEFI firmware path, when included.
        firmware_vars: Bundled writable UEFI variables template.
        ssh_port: Host TCP port forwarded to guest SSH.
        seed: Bundled cloud-init seed ISO path, when included.
        ssh_identity: Private-key path for SSH logins, when generated.

    """

    name: str
    architecture: str
    machine: str | None
    memory_mib: int | None
    cpu_cores: int | None
    qemu_binary: str
    assets: tuple[Asset, ...]
    firmware: str | None = None
    firmware_vars: str | None = None
    ssh_port: int | None = None
    seed: str | None = None
    ssh_identity: str | None = None


@dataclass(frozen=True, slots=True)
class ExportJob:
    """Describe one UTM-to-standalone-QEMU export request.

    Attributes:
        bundle: Source ``.utm`` bundle path.
        output: Directory receiving the standalone bundle.
        archive: Optional ``.tar.xz`` destination.
        qemu_img: ``qemu-img`` executable, or ``None`` to copy disks.
        compression: Requested QCOW2 compression algorithm.
        keep: Keep the output directory after archiving.
        ssh_port: Host TCP port forwarded to guest SSH.
        ssh_key: Public key to inject via cloud-init, ``None`` to
            generate a fresh keypair in the export.

    """

    bundle: Path
    output: Path
    archive: Path | None
    qemu_img: str | None
    compression: str
    keep: bool
    ssh_port: int | None = None
    ssh_key: Path | None = None


@dataclass(frozen=True, slots=True)
class RegistrySpec:
    """Stable HCP Vagrant artifact coordinates.

    Attributes:
        registry: Registry namespace (for example ``bento``).
        box: Box name inside the registry.
        version: Published box version.
        provider: Provider plugin name (``utm``).
        architecture: Registry architecture name.
        name: Output label for the produced archive.

    """

    registry: str
    box: str
    version: str
    provider: str
    architecture: str
    name: str


@dataclass(frozen=True, slots=True)
class DownloadSpec:
    """Describe one remote UTM/Vagrant artifact.

    Attributes:
        name: Output label for the produced archive.
        url: Fully qualified download URL.

    """

    name: str
    url: str


def _config_plists(directory: Path) -> tuple[Path, ...]:
    """Locate unique ``config.plist`` files beneath one directory.

    Both common spellings are probed first; on case-insensitive
    filesystems both report the same file, so results are deduplicated by
    file identity. A recursive search runs only when no shallow match
    exists.

    Args:
        directory: Directory to probe for configuration files.

    Returns:
        Unique ``config.plist`` paths in probe order.

    """
    found: list[Path] = []
    for name in ("config.plist", "Config.plist"):
        candidate: Path = directory / name
        if candidate.is_file() and all(
            not candidate.samefile(other_path=existing) for existing in found
        ):
            found.append(candidate)
    if found:
        return tuple(found)
    return tuple(directory.rglob(pattern="config.plist"))


def scalar(
    value: Json,
    names: frozenset[str],
    kind: type[str | int],
) -> str | int | None:
    """Find the first scalar whose normalized key is in ``names``.

    Args:
        value: JSON-shaped tree searched recursively.
        names: Normalized key names accepted as matches.
        kind: Required scalar type of the returned value.

    Returns:
        The matched scalar, or ``None``.

    """
    if isinstance(value, dict):
        for k, v in value.items():
            if (
                re_sub(pattern="[^a-z0-9]", repl="", string=k.lower()) in names
                and isinstance(v, kind)
                and (not isinstance(v, bool))
            ):
                return v
        for v in value.values():
            if (x := scalar(value=v, names=names, kind=kind)) is not None:
                return x
    elif isinstance(value, list):
        for v in value:
            if (x := scalar(value=v, names=names, kind=kind)) is not None:
                return x
    return None


def jsonify(v: Plist) -> Json:
    """Convert one plist-loaded value into a JSON-safe value.

    Args:
        v: Value produced by ``plistlib``.

    Returns:
        JSON-serializable equivalent.

    """
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, bytes):
        return {"__bytes_hex__": v.hex()}
    if isinstance(v, list):
        return [jsonify(v=x) for x in v]
    if isinstance(v, datetime):
        return str(object=v)
    return {k: jsonify(v=x) for k, x in v.items()}


def sha(path: Path) -> str:
    """Hash one file with SHA-256.

    Args:
        path: File hashed in streaming mode.

    Returns:
        Lowercase hex digest.

    """
    h: HASH = sha256()
    with path.open(mode="rb") as f:
        while b := f.read(8 << 20):
            h.update(b)
    return h.hexdigest()


def qformat(exe: str, path: Path) -> str | None:
    """Return the ``qemu-img`` disk format of one image.

    Args:
        exe: ``qemu-img`` executable path or name.
        path: Disk image to identify.

    Returns:
        Format name such as ``qcow2``, or ``None`` when unknown.

    """
    r: CompletedProcess[str] = run(
        args=[exe, "info", "--output=json", str(object=path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if r.returncode:
        return None
    try:
        value: Json = loads(s=r.stdout)
    except JSONDecodeError:
        return None
    fmt: Json = value.get("format") if isinstance(value, dict) else None
    return fmt if isinstance(fmt, str) else None


def zstd_ok(exe: str) -> bool:
    """Probe whether ``qemu-img`` supports zstd QCOW2 compression.

    Args:
        exe: ``qemu-img`` executable path or name.

    Returns:
        ``True`` when a scratch conversion to zstd succeeds.

    """
    with TemporaryDirectory() as d:
        a, b = (Path(d) / "a.raw", Path(d) / "b.qcow2")
        a.write_bytes(data=b"\x00" * 4096)
        return (
            run(
                args=[
                    exe,
                    "convert",
                    "-f",
                    "raw",
                    "-O",
                    "qcow2",
                    "-c",
                    "-o",
                    "compression_type=zstd",
                    str(object=a),
                    str(object=b),
                ],
                stdout=DEVNULL,
                stderr=DEVNULL,
                check=False,
            ).returncode
            == 0
        )


def convert(exe: str, src: Path, dst: Path, compression: str) -> None:
    """Convert one disk image to compressed QCOW2.

    Args:
        exe: ``qemu-img`` executable path or name.
        src: Source image inside the bundle.
        dst: Destination ``.qcow2`` path.
        compression: Requested compression algorithm.

    Raises:
        ExportError: When ``qemu-img`` cannot identify or convert.

    """
    if not (fmt := qformat(exe=exe, path=src)):
        msg: str = f"qemu-img cannot identify {src}"
        raise ExportError(msg)
    alg: Literal["zlib", "zstd"] = (
        "zstd" if compression == "zstd" and zstd_ok(exe=exe) else "zlib"
    )
    dst.parent.mkdir(parents=True, exist_ok=True)
    if run(
        args=[
            exe,
            "convert",
            "-p",
            "-f",
            fmt,
            "-O",
            "qcow2",
            "-c",
            "-o",
            f"compat=1.1,compression_type={alg}",
            "-S",
            "4k",
            str(object=src),
            str(object=dst),
        ],
        check=False,
    ).returncode:
        dst.unlink(missing_ok=True)
        msg = f"qemu-img conversion failed: {src}"
        raise ExportError(msg)


def launcher(vm: Vm) -> str:
    """Render the portable POSIX ``run.sh`` for one exported VM.

    Args:
        vm: Exported virtual machine description.

    Returns:
        Executable shell script text.

    """
    a: list[str] = (
        [vm.qemu_binary]
        + (["-machine", vm.machine] if vm.machine else [])
        + (["-m", str(object=vm.memory_mib)] if vm.memory_mib else [])
        + (["-smp", str(object=vm.cpu_cores)] if vm.cpu_cores else [])
    )
    for i, x in enumerate(iterable=(y for y in vm.assets if y.kind == "disk")):
        a += [
            "-drive",
            f"file={x.output},if=virtio,format={
                ('qcow2' if x.output.endswith('.qcow2') else 'raw')
            },id=d{i}",
        ]
    if vm.firmware:
        a += ["-drive", f"file={vm.firmware},if=pflash,format=raw,readonly=on"]
    if vm.firmware_vars is not None:
        a += ["-drive", f"file={vm.firmware_vars},if=pflash,format=raw"]
    if vm.seed:
        a += ["-drive", f"file={vm.seed},if=virtio,format=raw,media=cdrom"]
    a += [
        "-nic",
        f"user,hostfwd=tcp:127.0.0.1:{vm.ssh_port}-:22"
        if vm.ssh_port
        else "user",
    ]
    return (
        (
            '#!/bin/sh\nset -eu\ncd "$(CDPATH= cd -- "$(dirname -- "$0")" && '
            'pwd)"\nexec '
        )
        + " \\\n  ".join(map(shell_quote, a))
        + ' "$@"\n'
    )


def _firmware(*, arch: str, qemu_img: str | None) -> Path | None:
    """Locate UEFI firmware for the guest architecture near QEMU.

    Args:
        arch: Guest CPU architecture name.
        qemu_img: Optional ``qemu-img`` executable hint.

    Returns:
        The first matching firmware path, or ``None``.

    """
    names: dict[str, tuple[str, ...]] = {
        "aarch64": ("edk2-aarch64-code.fd", "QEMU_EFI.fd"),
        "arm": ("edk2-arm-code.fd",),
        "x86_64": ("edk2-x86_64-code.fd", "OVMF_CODE.fd", "OVMF.fd"),
        "i386": ("edk2-i386-code.fd",),
        "riscv64": ("edk2-riscv-code.fd",),
    }
    candidates: list[Path] = [
        Path(exe).resolve().parent.parent / "share" / "qemu"
        for exe in (
            qemu_img,
            which(cmd=f"qemu-system-{arch}"),
            which(cmd="qemu-img"),
        )
        if exe
    ]
    candidates.extend(
        [
            Path(x)
            for x in (
                "/opt/homebrew/share/qemu",
                "/usr/local/share/qemu",
                "/usr/share/qemu",
                "/usr/share/edk2",
                "/usr/share/OVMF",
            )
        ],
    )
    for directory in candidates:
        for name in names.get(arch, ()):
            path: Path = directory / name
            if path.is_file():
                return path
    return None


def _bundle_firmware(
    *,
    vm: Vm,
    out: Path,
    arch: str,
    qemu_img: str | None,
) -> Vm:
    """Bundle UEFI firmware into the export tree when available.

    Args:
        vm: Exported VM description.
        out: Exported bundle directory.
        arch: Guest architecture name.
        qemu_img: ``qemu-img`` executable hint.

    Returns:
        The VM description, updated when firmware was bundled.

    """
    firmware: Path | None = _firmware(arch=arch, qemu_img=qemu_img)
    if firmware is None:
        return vm
    destination: Path = out / "firmware" / "code.fd"
    destination.parent.mkdir(parents=True, exist_ok=True)
    copy2(src=firmware, dst=destination)
    variables: Path | None = _firmware_variables(
        firmware=firmware,
        architecture=arch,
    )
    variables_relative: str | None = None
    if variables is not None:
        copy2(src=variables, dst=out / "firmware" / "vars.fd")
        variables_relative = "firmware/vars.fd"
    return replace(
        vm,
        firmware="firmware/code.fd",
        firmware_vars=variables_relative,
    )


def _firmware_variables(*, firmware: Path, architecture: str) -> Path | None:
    """Locate the variables template paired with bundled firmware.

    Args:
        firmware: Selected firmware code image.
        architecture: Normalized guest architecture.

    Returns:
        Matching variables template, or ``None``.

    """
    names: dict[str, tuple[str, ...]] = {
        "aarch64": ("edk2-arm-vars.fd",),
        "arm": ("edk2-arm-vars.fd",),
        "x86_64": ("edk2-i386-vars.fd", "OVMF_VARS.fd"),
        "i386": ("edk2-i386-vars.fd", "OVMF_VARS.fd"),
        "riscv64": ("edk2-riscv-vars.fd",),
    }
    return next(
        (
            candidate
            for name in names.get(architecture, ())
            if (candidate := firmware.parent / name).is_file()
        ),
        None,
    )


def _seed_iso(*, directory: Path, output: Path) -> bool:
    """Build a NoCloud ``cidata`` ISO from one directory.

    Args:
        directory: Directory holding ``user-data``/``meta-data``.
        output: Destination ISO path.

    Returns:
        ``True`` when an ISO tool produced the image.

    """
    for command in (
        ("cloud-localds", str(object=output), str(object=directory)),
        (
            "genisoimage",
            "-output",
            str(object=output),
            "-volid",
            "cidata",
            "-joliet",
            "-rock",
            str(object=directory),
        ),
        (
            "mkisofs",
            "-o",
            str(object=output),
            "-V",
            "cidata",
            "-J",
            "-R",
            str(object=directory),
        ),
        (
            "xorrisofs",
            "-o",
            str(object=output),
            "-V",
            "cidata",
            "-J",
            "-R",
            str(object=directory),
        ),
        (
            "hdiutil",
            "makehybrid",
            "-iso",
            "-joliet",
            "-o",
            str(object=output),
            "-default-volume-name",
            "cidata",
            str(object=directory),
        ),
    ):
        if not which(cmd=command[0]):
            continue
        if (
            run(
                args=list(command),
                stdout=DEVNULL,
                stderr=DEVNULL,
                check=False,
            ).returncode
            == 0
        ):
            return output.is_file()
    return False


def _ssh_keys(
    *,
    out: Path,
    ssh_key: Path | None,
    name: str,
) -> tuple[str | None, str | None]:
    """Prepare a cloud-init seed ISO and SSH identity for one export.

    Args:
        out: Exported bundle directory.
        ssh_key: Public key to inject; ``None`` to generate one.
        name: VM display name used as cloud-init hostname.

    Returns:
        ``(seed, identity)`` relative paths for the VM description,
        or ``(None, None)`` when seed creation was impossible.

    """
    identity: Path = out / "ssh" / "id_ed25519"
    if ssh_key is None:
        identity.parent.mkdir(parents=True, exist_ok=True)
        public: Path = identity.with_suffix(suffix=".pub")
        if (
            not identity.is_file()
            and not public.is_file()
            and (
                run(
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
                ).returncode
                != 0
            )
        ):
            return (None, None)
        if not identity.is_file() or not public.is_file():
            return (None, None)
    else:
        public = ssh_key.expanduser().resolve()
        if not public.is_file():
            return (None, None)
    seed_dir: Path = out / "cloud-init"
    if (
        build_cloud_init_seed(directory=seed_dir, public_key=public, name=name)
        is None
    ):
        return (None, None)
    return (
        "cloud-init/seed.iso",
        "ssh/id_ed25519" if ssh_key is None else None,
    )


def build_cloud_init_seed(
    *,
    directory: Path,
    public_key: Path,
    name: str,
) -> Path | None:
    """Create stable NoCloud metadata for one prepared worker image.

    The instance identifier is derived from the injected public key so it
    differs from the source Vagrant image while remaining stable across
    disposable overlays.

    Args:
        directory: Destination for metadata and ``seed.iso``.
        public_key: SSH public key injected into the guest.
        name: Guest hostname label.

    Returns:
        Seed ISO path, or ``None`` when no ISO builder is available.

    """
    key_text: str = public_key.read_text(encoding="utf-8").strip()
    if not key_text:
        return None
    instance_id: str = (
        "conjure-" + sha256(data=key_text.encode()).hexdigest()[:16]
    )
    directory.mkdir(parents=True, exist_ok=True)
    seed: Path = directory / "seed.iso"
    seed.unlink(missing_ok=True)
    (directory / "meta-data").write_text(
        data=f"instance-id: {instance_id}\nlocal-hostname: {name}\n",
        encoding="utf-8",
    )
    (directory / "user-data").write_text(
        data=(
            "#cloud-config\nusers:\n  - default\n"
            "  - name: vagrant\n    groups: sudo\n"
            "    sudo: ALL=(ALL) NOPASSWD:ALL\n"
            "    shell: /bin/sh\n    ssh_authorized_keys:\n"
            f"      - {key_text}\n"
            "ssh_pwauth: false\n"
        ),
        encoding="utf-8",
    )
    temporary_iso: Path = directory.parent / "seed.iso.tmp"
    if not _seed_iso(directory=directory, output=temporary_iso):
        temporary_iso.unlink(missing_ok=True)
        return None
    _ = temporary_iso.replace(target=seed)
    return seed


def _bundle_secrets(*, vm: Vm, out: Path, job: ExportJob) -> Vm:
    """Bundle the cloud-init seed and SSH identity into the export.

    Args:
        vm: Exported VM description.
        out: Exported bundle directory.
        job: Export request carrying key options.

    Returns:
        The VM description, updated when seed creation succeeded.

    """
    seed, identity = _ssh_keys(out=out, ssh_key=job.ssh_key, name=vm.name)
    if seed is None:
        return vm
    return replace(vm, seed=seed, ssh_identity=identity)


def _write_bundle(*, vm: Vm, out: Path) -> None:
    """Write the manifest and launch script for one export.

    Args:
        vm: Exported VM description.
        out: Exported bundle directory.

    """
    runtime_path: Path = out / "runtime" / "qemu.json"
    runtime_path.parent.mkdir(parents=True, exist_ok=True)
    firmware_vars: str | None = vm.firmware_vars or next(
        (
            asset.output
            for asset in vm.assets
            if Path(asset.output).name.lower()
            in {"efi_vars.fd", "edk2-vars.fd", "ovmf_vars.fd", "vars.fd"}
        ),
        None,
    )
    original: Json = jsonify(
        v=loads(s=(out / "original-config.json").read_text(encoding="utf-8")),
    )
    original_object: dict[str, Json] = (
        original if isinstance(original, dict) else {}
    )
    information: Json | None = original_object.get("Information")
    configured_name: str = (
        _js_text(value=information.get("Name"))
        if isinstance(information, dict)
        else None
    ) or vm.name
    guest_os: str = (
        "windows" if "windows" in configured_name.lower() else "linux"
    )
    networks: Json | None = original_object.get("Network")
    network_device: str = (
        next(
            (
                hardware
                for network in networks
                if isinstance(network, dict)
                and _js_text(value=network.get("Mode")) == "Shared"
                and (hardware := _js_text(value=network.get("Hardware")))
            ),
            "virtio-net-pci",
        )
        if isinstance(networks, list)
        else "virtio-net-pci"
    )
    runtime: dict[str, Json] = {
        "schema_version": 1,
        "architecture": vm.architecture,
        "qemu_binary": vm.qemu_binary,
        "machine": vm.machine,
        "memory_mib": vm.memory_mib or 2048,
        "cpu_cores": vm.cpu_cores or 2,
        "acceleration": "auto",
        "guest_os": guest_os,
        "disks": [
            {
                "path": asset.output,
                "format": "qcow2"
                if asset.output.endswith(".qcow2")
                else "raw",
                "interface": "virtio",
            }
            for asset in vm.assets
            if asset.kind == "disk"
        ],
        "firmware": {"code": vm.firmware, "vars": firmware_vars},
        "cloud_init": {"seed": vm.seed if guest_os == "linux" else None},
        "network": {"device": network_device, "ssh_guest_port": 22},
        "ssh": {
            "user": "vagrant",
            "identity": vm.ssh_identity,
            "readiness_command": "true",
            "readiness_timeout_seconds": 120,
        },
    }
    runtime_path.write_text(
        data=dumps(obj=runtime, indent=2) + "\n",
        encoding="utf-8",
    )
    firmware_config: Path = out / "firmware" / "firmware-config.json"
    firmware_config.parent.mkdir(parents=True, exist_ok=True)
    firmware_config.write_text(
        data=dumps(
            obj={
                "code": vm.firmware,
                "vars": firmware_vars,
                "code_read_only": True,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    manifest_data: dict[str, Json] = asdict(obj=vm)
    manifest_data.update(
        {
            "schema_version": 2,
            "runtime": "runtime/qemu.json",
            "firmware_config": "firmware/firmware-config.json",
        },
    )
    (out / "manifest.json").write_text(
        data=dumps(obj=manifest_data, indent=2) + "\n",
        encoding="utf-8",
    )
    script: Path = out / "run.sh"
    script.write_text(data=launcher(vm=vm))
    script.chmod(mode=script.stat().st_mode | S_IXUSR)


def _export_asset(
    *,
    source: Path,
    source_root: Path,
    output_root: Path,
    job: ExportJob,
    disk_index: int,
) -> tuple[Asset, int]:
    """Copy or convert one UTM bundle asset into the portable layout.

    Args:
        source: Source asset path.
        source_root: UTM bundle root used for relative metadata.
        output_root: Portable bundle root.
        job: Export conversion configuration.
        disk_index: Number of disks already exported.

    Returns:
        The exported asset metadata and updated disk count.

    """
    relative: Path = source.relative_to(source_root)
    disk: bool = source.suffix.lower() in Constants.disks
    firmware_vars: bool = source.name.lower() in {
        "efi_vars.fd",
        "edk2-vars.fd",
        "ovmf_vars.fd",
    }
    next_disk_index: int = disk_index + int(disk)
    if disk:
        disk_name: str = (
            "base.qcow2"
            if next_disk_index == 1
            else f"base-{next_disk_index}.qcow2"
        )
        output_relative: Path = Path("disk") / disk_name
    elif firmware_vars:
        output_relative = Path("firmware") / "vars.fd"
    else:
        output_relative = Path("assets") / relative
    output: Path = output_root / output_relative
    output.parent.mkdir(parents=True, exist_ok=True)
    if disk and job.qemu_img:
        convert(
            exe=job.qemu_img,
            src=source,
            dst=output,
            compression=job.compression,
        )
    else:
        copy2(src=source, dst=output)
    kind: str = (
        "disk"
        if disk
        else "firmware"
        if firmware_vars
        else "media"
        if source.suffix.lower() == ".iso"
        else "resource"
    )
    return (
        Asset(
            source=str(object=relative),
            output=str(object=output_relative),
            kind=kind,
            source_bytes=source.stat().st_size,
            output_bytes=output.stat().st_size,
            sha256=sha(path=output),
            converted=bool(disk and job.qemu_img),
        ),
        next_disk_index,
    )


def export(job: ExportJob) -> Vm:
    """Export one stopped ``.utm`` bundle as a standalone-QEMU tree.

    Args:
        job: Export request covering source, output and options.

    Returns:
        The exported virtual machine description.

    Raises:
        ExportError: When the bundle or conversion fails.

    """
    src: Path = job.bundle.expanduser().resolve()
    if not src.is_dir() or src.suffix.lower() != ".utm":
        msg: str = f"Not a .utm bundle: {src}"
        raise ExportError(msg)
    configs: tuple[Path, ...] = _config_plists(directory=src)
    if len(configs) != 1:
        msg = f"Expected one config.plist; found {len(configs)}"
        raise ExportError(msg)
    with configs[0].open(mode="rb") as stream:
        cfg: Json = jsonify(v=plist_load(fp=stream))
    if not isinstance(cfg, dict):
        msg = "Invalid config.plist root"
        raise ExportError(msg)
    arch: int | str = (
        scalar(
            value=cfg,
            names=frozenset({"architecture", "architectureidentifier"}),
            kind=str,
        )
        or uname().machine
    )
    machine: int | str | None = scalar(
        value=cfg,
        names=frozenset({"machine", "machinetype"}),
        kind=str,
    )
    mem: int | str | None = scalar(
        value=cfg,
        names=frozenset({"memory", "memorysize"}),
        kind=int,
    )
    cores: int | str | None = scalar(
        value=cfg,
        names=frozenset({"cpucores", "cpucount"}),
        kind=int,
    )
    out: Path = job.output
    if out.exists() and any(out.iterdir()):
        msg = f"Output is not empty: {out}"
        raise ExportError(msg)
    out.mkdir(parents=True, exist_ok=True)
    (out / "original-config.json").write_text(
        data=dumps(obj=cfg, indent=2, sort_keys=True) + "\n",
    )
    assets: list[Asset] = []
    disk_index: int = 0
    for f in sorted(
        x
        for x in src.rglob(pattern="*")
        if x.is_file()
        and x != configs[0]
        and (x.name != ".DS_Store")
        and (not x.name.startswith("._"))
    ):
        asset, disk_index = _export_asset(
            source=f,
            source_root=src,
            output_root=out,
            job=job,
            disk_index=disk_index,
        )
        assets.append(asset)
    arch_text: str = str(object=arch).lower()
    vm: Vm = Vm(
        name=src.stem,
        architecture=str(object=arch),
        machine=str(object=machine) if machine else None,
        memory_mib=int(mem) if mem else None,
        cpu_cores=int(cores) if cores else None,
        qemu_binary=f"qemu-system-{Constants.arch.get(arch_text, arch_text)}",
        assets=tuple(assets),
        ssh_port=job.ssh_port,
    )
    vm = _bundle_firmware(
        vm=vm,
        out=out,
        arch=Constants.arch.get(arch_text, arch_text),
        qemu_img=job.qemu_img,
    )
    vm = _bundle_secrets(vm=vm, out=out, job=job)
    _write_bundle(vm=vm, out=out)
    if job.archive:
        job.archive.parent.mkdir(parents=True, exist_ok=True)
        with (
            LZMAFile(
                filename=job.archive,
                mode="wb",
                preset=9 | PRESET_EXTREME,
            ) as xz,
            TarFile.open(fileobj=xz, mode="w|", format=PAX_FORMAT) as tar,
        ):
            tar.add(name=out, arcname=out.name)
        if not job.keep:
            rmtree(path=out)
    return vm


def http_get(
    url: str,
    *,
    timeout: int,
    headers: dict[str, str],
) -> tuple[HTTPSConnection, HTTPResponse]:
    """Open one HTTPS GET request, following redirects.

    The caller owns the returned connection and must close it after
    the response body has been read.

    Args:
        url: Fully qualified HTTPS URL.
        timeout: Per-request timeout in seconds.
        headers: Request headers to send.

    Returns:
        The open connection and its response.

    Raises:
        ExportError: When the scheme, redirect or request fails.

    """
    current: str = url
    for _attempt in range(8):
        parsed: SplitResult = urlsplit(url=current)
        host: str | None = parsed.hostname
        if parsed.scheme != "https" or host is None:
            msg: str = f"Refusing non-HTTPS URL: {current}"
            raise ExportError(msg)
        connection: HTTPSConnection = HTTPSConnection(
            host=host,
            port=parsed.port,
            timeout=timeout,
        )
        target: str = parsed.path or "/"
        if parsed.query:
            target += "?" + parsed.query
        try:
            connection.request(method="GET", url=target, headers=headers)
            response: HTTPResponse = connection.getresponse()
        except (OSError, HTTPException) as error:
            connection.close()
            msg = f"HTTPS request failed for {current}: {error}"
            raise ExportError(msg) from error
        if response.status not in Constants.redirects:
            return (connection, response)
        location: str | None = response.getheader(name="Location")
        response.read()
        connection.close()
        if not location:
            msg = f"Redirect without Location for {current}"
            raise ExportError(msg)
        current = urljoin(base=current, url=location)
    msg = f"Too many redirects fetching {url}"
    raise ExportError(msg)


def http_json(url: str, agent: str) -> Json:
    """Fetch one JSON value from an HTTPS endpoint.

    Args:
        url: Fully qualified endpoint URL.
        agent: ``User-Agent`` header value.

    Returns:
        Decoded JSON value.

    Raises:
        ExportError: When the request fails or is not JSON.

    """
    connection, response = http_get(
        url=url,
        timeout=30,
        headers={"Accept": "application/json", "User-Agent": agent},
    )
    try:
        if response.status != HTTPStatus.OK:
            msg: str = f"Request failed: {url}: HTTP {response.status}"
            raise ExportError(msg)
        payload: bytes = response.read()
    finally:
        connection.close()
    try:
        value: Json = jsonify(v=loads(s=payload))
    except JSONDecodeError as error:
        msg = f"Request failed: {url}: {error}"
        raise ExportError(msg) from error
    return value


def resolve_registry(
    spec: RegistrySpec,
) -> tuple[DownloadSpec, str | None, str | None]:
    """Resolve stable HCP Vagrant coordinates to a fresh URL.

    Args:
        spec: Stable registry coordinates.

    Returns:
        Download spec plus optional checksum and checksum kind.

    Raises:
        ExportError: When the registry lookup fails or has no URL.

    """
    parts: tuple[str, ...] = tuple(
        quote(string=x, safe="")
        for x in (
            spec.registry,
            spec.box,
            spec.version,
            spec.provider,
            spec.architecture,
        )
    )
    url: str = f"{Constants.hcp_vagrant_api}/registry/{parts[0]}/box/{
        parts[1]
    }/version/{parts[2]}/provider/{parts[3]}/architecture/{parts[4]}/download"
    value: Json = http_json(url=url, agent="utm-qemu-export/3")
    if not isinstance(value, dict):
        msg: str = f"HCP Vagrant returned no download URL for {spec.name}"
        raise ExportError(msg)
    download: Json = value.get("url")
    checksum: Json = value.get("checksum")
    checksum_type: Json = value.get("checksum_type")
    if not isinstance(download, str) or not download:
        msg = f"HCP Vagrant returned no download URL for {spec.name}"
        raise ExportError(msg)
    return (
        DownloadSpec(name=spec.name, url=download),
        checksum if isinstance(checksum, str) else None,
        checksum_type if isinstance(checksum_type, str) else None,
    )


def verify_checksum(
    path: Path,
    expected: str | None,
    kind: str | None,
) -> None:
    """Verify the registry checksum when one is supplied.

    Args:
        path: Downloaded artifact path.
        expected: Expected hex digest, or ``None`` to skip.
        kind: ``hashlib`` algorithm name, or ``None`` to skip.

    Raises:
        ExportError: When the algorithm is unsupported or mismatched.

    """
    if not expected or not kind:
        return
    try:
        digest: HASH = hash_new(name=kind.lower())
    except ValueError as error:
        msg: str = f"Unsupported registry checksum type: {kind}"
        raise ExportError(msg) from error
    with path.open(mode="rb") as stream:
        while chunk := stream.read(8 << 20):
            digest.update(chunk)
    if digest.hexdigest().lower() != expected.lower():
        msg = (
            f"Checksum mismatch for "
            f"{path.name}: expected {expected}, got {digest.hexdigest()}"
        )
        raise ExportError(msg)


def download(spec: DownloadSpec, directory: Path) -> Path:
    """Download one artifact with HTTP range resume when supported.

    Args:
        spec: Remote artifact coordinates.
        directory: Download cache directory.

    Returns:
        Completed download path.

    Raises:
        ExportError: When the request fails.

    """
    directory.mkdir(parents=True, exist_ok=True)
    target: Path = directory / f"{spec.name}.download"
    partial: Path = target.with_suffix(suffix=".part")
    start: int = partial.stat().st_size if partial.exists() else 0
    headers: dict[str, str] = {"User-Agent": "utm-qemu-export/2"}
    if start:
        headers["Range"] = f"bytes={start}-"
    connection, response = http_get(url=spec.url, timeout=60, headers=headers)
    try:
        if response.status == HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE:
            if not partial.exists():
                msg: str = (
                    f"Download failed for {spec.name}: HTTP {response.status}"
                )
                raise ExportError(msg)
            partial.replace(target=target)
            return target
        if response.status not in (HTTPStatus.OK, HTTPStatus.PARTIAL_CONTENT):
            msg = f"Download failed for {spec.name}: HTTP {response.status}"
            raise ExportError(msg)
        mode: Literal["ab", "wb"] = (
            "ab"
            if start and response.status == HTTPStatus.PARTIAL_CONTENT
            else "wb"
        )
        with partial.open(mode=mode) as stream:
            while chunk := response.read(amt=8 << 20):
                stream.write(chunk)
    finally:
        connection.close()
    partial.replace(target=target)
    return target


def _member_safe(destination: Path, member: Path) -> bool:
    """Check that one archive member stays inside the destination.

    Args:
        destination: Extraction root directory.
        member: Candidate member path to resolve.

    Returns:
        ``True`` when the resolved member remains inside the root.

    """
    try:
        member.resolve().relative_to(destination.resolve())
    except ValueError:
        return False
    return True


def _extract_zip(path: Path, destination: Path) -> None:
    """Extract one ZIP artifact after validating member paths.

    Args:
        path: ZIP archive path.
        destination: Extraction root directory.

    Raises:
        ExportError: When a member escapes the destination.

    """
    with ZipFile(file=path) as archive:
        info: ZipInfo
        for info in archive.infolist():
            member: Path = destination / info.filename
            if not _member_safe(destination=destination, member=member):
                msg: str = f"Unsafe ZIP member: {info.filename}"
                raise ExportError(msg)
            archive.extract(member=info, path=destination)


def _extract_tar(path: Path, destination: Path) -> None:
    """Extract one TAR artifact after validating member paths.

    Args:
        path: TAR archive path.
        destination: Extraction root directory.

    Raises:
        ExportError: When a member escapes the destination.

    """
    with TarFile.open(name=path, mode="r:*") as archive:
        member: TarInfo
        for member in archive.getmembers():
            if (
                not _member_safe(
                    destination=destination,
                    member=destination / member.name,
                )
                or member.issym()
                or member.islnk()
            ):
                msg: str = f"Unsafe TAR member: {member.name}"
                raise ExportError(msg)
            archive.extract(member=member, path=destination, filter="data")


def _locate_utm(path: Path, destination: Path) -> Path:
    """Locate exactly one UTM bundle inside an extracted artifact.

    Args:
        path: Artifact path used for diagnostics.
        destination: Extraction root to search.

    Returns:
        The contained ``.utm`` bundle directory.

    Raises:
        ExportError: When exactly one bundle cannot be found.

    """
    bundles: tuple[Path, ...] = tuple(destination.rglob(pattern="*.utm"))
    if len(bundles) == 1:
        return bundles[0]
    configs: tuple[Path, ...] = tuple(
        destination.rglob(pattern="config.plist"),
    )
    if len(configs) == 1:
        primary: Path = configs[0].parent
        extra: Path
        for extra in bundles:
            if extra == primary:
                continue
            f: Path
            for f in extra.rglob(pattern="*"):
                if not f.is_file() or f.name.startswith("._"):
                    continue
                rel: Path = f.relative_to(extra)
                dst: Path = primary / rel
                if dst.exists() or rel.name == "config.plist":
                    continue
                dst.parent.mkdir(parents=True, exist_ok=True)
                _ = f.rename(target=dst)
            rmtree(path=extra, ignore_errors=True)
        return primary
    msg: str = (
        f"Expected exactly one UTM VM in "
        f"{path.name}; found {len(bundles)} bundles/{len(configs)} configs."
    )
    raise ExportError(msg)


def extract_artifact(path: Path, destination: Path) -> Path:
    """Extract a ZIP/TAR Vagrant artifact and locate the UTM bundle.

    Args:
        path: Downloaded archive path.
        destination: Extraction root directory.

    Returns:
        The contained ``.utm`` bundle directory.

    Raises:
        ExportError: When extraction fails or no bundle is found.

    """
    if destination.exists():
        rmtree(path=destination)
    destination.mkdir(parents=True)
    if is_zipfile(filename=path):
        _extract_zip(path=path, destination=destination)
    elif is_tarfile(name=path):
        _extract_tar(path=path, destination=destination)
    else:
        msg: str = f"Unsupported downloaded archive format: {path}"
        raise ExportError(msg)
    return _locate_utm(path=path, destination=destination)


def detect_identity(bundle: Path, fallback: str) -> tuple[str, str]:
    """Detect guest family and architecture from UTM configuration.

    Args:
        bundle: Extracted UTM bundle root.
        fallback: Artifact name used as extra detection text.

    Returns:
        ``(os_name, arch_name)`` pair used for output naming.

    """
    cfg: Path = config_for_batch(bundle=bundle)
    with cfg.open(mode="rb") as stream:
        value: Json = jsonify(v=plist_load(fp=stream))
    arch: int | str | None = (
        scalar(
            value=value,
            names=frozenset({"architecture", "architectureidentifier"}),
            kind=str,
        )
        if isinstance(value, dict)
        else None
    )
    arch_name: str = {
        "x86_64": "amd64",
        "x64": "amd64",
        "amd64": "amd64",
        "aarch64": "arm64",
        "arm64": "arm64",
    }.get(str(object=arch).lower(), str(object=arch or "unknown").lower())
    text: str = fallback + " " + dumps(obj=value).lower()
    os_name: Literal["guest", "linux", "windows"] = (
        "windows"
        if "windows" in text
        else "linux"
        if any(x in text for x in ("ubuntu", "linux", "debian"))
        else "guest"
    )
    return (os_name, arch_name)


def config_for_batch(bundle: Path) -> Path:
    """Locate the single ``config.plist`` inside one UTM bundle.

    Args:
        bundle: UTM bundle directory to search.

    Returns:
        The ``config.plist`` path.

    Raises:
        ExportError: When exactly one configuration is not found.

    """
    candidates: tuple[Path, ...] = _config_plists(directory=bundle)
    if len(candidates) != 1:
        msg: str = (
            f"Expected one config.plist in {bundle}; found {len(candidates)}"
        )
        raise ExportError(msg)
    return candidates[0]


def _download_all(
    *,
    specs: tuple[DownloadSpec, ...],
    directory: Path,
) -> dict[str, Path]:
    """Download every spec concurrently through Arach.

    Args:
        specs: Remote artifacts to fetch.
        directory: Download cache directory.

    Returns:
        Completed download path per spec name.

    Raises:
        ExportError: When Arach cannot complete the concurrent batch.

    """
    directory.mkdir(parents=True, exist_ok=True)
    manager: DownloadManager = DownloadManager(output_dir=directory)
    try:
        fetched: tuple[Path, ...] = manager.download(
            links=[
                Download(url=spec.url, filename=f"{spec.name}.download")
                for spec in specs
            ],
        )
    except (DownloadError, OSError, RuntimeError) as error:
        msg: str = f"Arach download failed: {error}"
        raise ExportError(msg) from error
    return dict(zip((spec.name for spec in specs), fetched, strict=True))


@dataclass(frozen=True, slots=True, kw_only=True)
class BatchArchiveOptions:
    """Configure archive placement and guest SSH key injection.

    Attributes:
        directory: Optional final QEMU archive directory.
        ssh_key: Public key injected into every guest; ``None`` generates a
            fresh keypair per export.

    """

    directory: Path | None = None
    ssh_key: Path | None = None


def batch(
    specs: tuple[DownloadSpec, ...],
    destination: Path,
    qemu_img: str | None,
    *,
    keep_work: bool,
    archive_options: BatchArchiveOptions | None = None,
) -> None:
    """Download, identify, compact and archive every supplied VM.

    Args:
        specs: Remote artifacts to process.
        destination: Workspace and archive output root.
        qemu_img: ``qemu-img`` executable override.
        keep_work: Keep downloads and extracted files afterwards.
        archive_options: Optional archive destination and guest SSH options.

    """
    destination = destination.expanduser().resolve()
    options: BatchArchiveOptions = archive_options or BatchArchiveOptions()
    downloads: Path = destination / "downloads"
    work: Path = destination / "work"
    archives: Path = (
        destination / "archives"
        if options.directory is None
        else options.directory.expanduser().resolve()
    )
    archives.mkdir(parents=True, exist_ok=True)
    used: dict[str, int] = {}
    pending: tuple[DownloadSpec, ...] = tuple(
        spec
        for spec in specs
        if not archive_exists(archive=archives / f"{spec.name}-qemu.tar.xz")
    )
    for spec in specs:
        if spec not in pending:
            stdout.write(f"reusing {spec.name}-qemu.tar.xz\n")
    fetched: dict[str, Path] = _download_all(
        specs=pending,
        directory=downloads,
    )
    for port, spec in enumerate(iterable=pending, start=1):
        downloaded: Path = fetched[spec.name]
        extracted: Path = work / f"{spec.name}-source"
        bundle: Path = extract_artifact(path=downloaded, destination=extracted)
        guest, arch = detect_identity(bundle=bundle, fallback=spec.name)
        base: str = f"{guest}-{arch}"
        used[base] = used.get(base, 0) + 1
        label: str = base if used[base] == 1 else f"{base}-{used[base]}"
        out: Path = work / f"{label}-qemu"
        archive: Path = archives / f"{label}-qemu.tar.xz"
        export(
            job=ExportJob(
                bundle=bundle,
                output=out,
                archive=archive,
                qemu_img=qemu_img,
                compression="zstd",
                keep=keep_work,
                ssh_port=2221 + port,
                ssh_key=options.ssh_key,
            ),
        )
        if not keep_work:
            rmtree(path=extracted, ignore_errors=True)
    if not keep_work:
        rmtree(path=downloads, ignore_errors=True)
        rmtree(path=work, ignore_errors=True)


def registry_batch(
    specs: tuple[RegistrySpec, ...],
    destination: Path,
    qemu_img: str | None,
    *,
    keep_work: bool,
    archive_options: BatchArchiveOptions | None = None,
) -> None:
    """Resolve, download, verify, compact and archive registry VMs.

    Args:
        specs: Stable registry coordinates to process.
        destination: Workspace and archive output root.
        qemu_img: ``qemu-img`` executable override.
        keep_work: Keep downloads and extracted files afterwards.
        archive_options: Optional archive destination and guest SSH options.

    Raises:
        ExportError: When a guest architecture mismatches the spec.

    """
    destination = destination.expanduser().resolve()
    options: BatchArchiveOptions = archive_options or BatchArchiveOptions()
    downloads: Path = destination / "downloads"
    work: Path = destination / "work"
    archives: Path = (
        destination / "archives"
        if options.directory is None
        else options.directory.expanduser().resolve()
    )
    archives.mkdir(parents=True, exist_ok=True)
    used: dict[str, int] = {}
    pending: list[
        tuple[RegistrySpec, DownloadSpec, str | None, str | None]
    ] = []
    for registry_spec in specs:
        if archive_exists(
            archive=archives / f"{registry_spec.name}-qemu.tar.xz",
        ):
            stdout.write(f"reusing {registry_spec.name}-qemu.tar.xz\n")
            continue
        spec, checksum, checksum_type = resolve_registry(spec=registry_spec)
        pending.append((registry_spec, spec, checksum, checksum_type))
    fetched: dict[str, Path] = _download_all(
        specs=tuple(item[1] for item in pending),
        directory=downloads,
    )
    for port, (registry_spec, spec, checksum, checksum_type) in enumerate(
        iterable=pending,
        start=1,
    ):
        downloaded: Path = fetched[spec.name]
        verify_checksum(path=downloaded, expected=checksum, kind=checksum_type)
        extracted: Path = work / f"{spec.name}-source"
        bundle: Path = extract_artifact(path=downloaded, destination=extracted)
        guest, detected_arch = detect_identity(
            bundle=bundle,
            fallback=spec.name,
        )
        expected: str = {
            "amd64": "amd64",
            "x86_64": "amd64",
            "arm64": "arm64",
            "aarch64": "arm64",
        }.get(registry_spec.architecture, registry_spec.architecture)
        if detected_arch not in ("unknown", expected):
            msg: str = (
                f"Architecture mismatch for "
                f"{spec.name}: registry={expected}, UTM={detected_arch}"
            )
            raise ExportError(msg)
        base: str = registry_spec.name or f"{guest}-{expected}"
        used[base] = used.get(base, 0) + 1
        label: str = base if used[base] == 1 else f"{base}-{used[base]}"
        out: Path = work / f"{label}-qemu"
        archive: Path = archives / f"{label}-qemu.tar.xz"
        export(
            job=ExportJob(
                bundle=bundle,
                output=out,
                archive=archive,
                qemu_img=qemu_img,
                compression="zstd",
                keep=False,
                ssh_port=2221 + port,
                ssh_key=options.ssh_key,
            ),
        )
        if not keep_work:
            rmtree(path=extracted, ignore_errors=True)
    if not keep_work:
        rmtree(path=downloads, ignore_errors=True)
        rmtree(path=work, ignore_errors=True)


def api_json(url: str) -> dict[str, Json]:
    """Read one public HCP Vagrant API JSON object.

    Args:
        url: Fully qualified API URL.

    Returns:
        Decoded JSON object.

    Raises:
        ExportError: When the request fails or returns a non-object.

    """
    value: Json = http_json(url=url, agent="utm-qemu-export/4")
    if not isinstance(value, dict):
        msg: str = f"HCP Vagrant API returned a non-object: {url}"
        raise ExportError(msg)
    return value


def discover_windows(architecture: str) -> RegistrySpec:
    """Discover a current public Windows UTM artifact.

    Args:
        architecture: Registry architecture name (``amd64``/``arm64``).

    Returns:
        Stable registry coordinates for a Windows UTM box.

    Raises:
        ExportError: When no suitable artifact exists.

    """
    wanted: set[str] = {
        "amd64": {"amd64", "x86_64", "x64"},
        "arm64": {"arm64", "aarch64"},
    }[architecture]
    data: dict[str, Json] = api_json(
        url=f"{Constants.hcp_vagrant_api}/search?{
            urlencode(
                query={
                    'q': 'windows',
                    'providers': 'utm',
                    ('pagination.page_size'): '100',
                }
            )
        }",
    )
    boxes: Json = data.get("boxes")
    if not isinstance(boxes, list):
        msg: str = "HCP Vagrant search returned no boxes list."
        raise ExportError(msg)
    candidates: list[tuple[int, str, str, str]] = []
    for raw in boxes:
        if not isinstance(raw, dict):
            continue
        providers: Json = raw.get("provider_names")
        architectures: Json = raw.get("architecture_types")
        if (
            not isinstance(providers, list)
            or "utm" not in providers
            or (not isinstance(architectures, list))
            or (
                not wanted.intersection(
                    str(object=x).lower() for x in architectures
                )
            )
        ):
            continue
        registry: Json = raw.get("registry_name")
        box: Json = raw.get("box_name")
        version: Json = raw.get("current_version_name")
        if not (
            isinstance(registry, str)
            and registry
            and isinstance(box, str)
            and box
            and isinstance(version, str)
            and version
        ):
            continue
        score: int = (
            50
            if "windows-11" in box.lower()
            else 40
            if "windows-2022" in box.lower()
            else 0
        ) + (10 if "windows" in box.lower() else 0)
        candidates.append((score, registry, box, version))
    for _, registry, box, version in sorted(candidates, reverse=True):
        provider: Json = api_json(
            url=f"{Constants.hcp_vagrant_api}/registry/{registry}/box/{box}/version/{version}/provider/utm?expanded=true",
        ).get("provider")
        if not isinstance(provider, dict):
            continue
        entries: Json = provider.get("architectures")
        if not isinstance(entries, list):
            continue
        available: set[str] = {
            str(object=item.get("architecture_type")).lower()
            for item in entries
            if isinstance(item, dict)
        }
        selected: str | None = next(
            (x for x in wanted if x in available),
            None,
        )
        if selected:
            return RegistrySpec(
                registry=registry,
                box=box,
                version=version,
                provider="utm",
                architecture=selected,
                name=f"windows-{architecture}",
            )
    msg = (
        f"No public Windows UTM "
        f"{architecture} artifact was found in HCP Vagrant."
    )
    raise ExportError(msg)


def build_all(
    destination: Path,
    qemu_img: str | None,
    *,
    keep_work: bool,
    ssh_key: Path | None = None,
) -> None:
    """Build Linux and Windows standalone QEMU archives.

    Args:
        destination: Workspace and archive output root.
        qemu_img: ``qemu-img`` executable override.
        keep_work: Keep downloads and extracted files afterwards.
        ssh_key: Public key injected into every guest; ``None`` to
            generate a fresh keypair per export.

    Raises:
        ExportError: When an expected archive is not produced.

    """
    specs: tuple[RegistrySpec, RegistrySpec, RegistrySpec, RegistrySpec] = (
        RegistrySpec(
            registry="bento",
            box="ubuntu-26.04",
            version="202606.01.0",
            provider="utm",
            architecture="amd64",
            name="linux-amd64",
        ),
        RegistrySpec(
            registry="bento",
            box="ubuntu-26.04",
            version="202606.01.0",
            provider="utm",
            architecture="arm64",
            name="linux-arm64",
        ),
        discover_windows(architecture="amd64"),
        discover_windows(architecture="arm64"),
    )
    registry_batch(
        specs=specs,
        destination=destination,
        qemu_img=qemu_img,
        keep_work=keep_work,
        archive_options=BatchArchiveOptions(ssh_key=ssh_key),
    )
    expected: tuple[Path, ...] = tuple(
        destination.expanduser().resolve() / "archives" / f"{name}-qemu.tar.xz"
        for name in (
            "linux-amd64",
            "linux-arm64",
            "windows-amd64",
            "windows-arm64",
        )
    )
    missing: tuple[Path, ...] = tuple(
        path for path in expected if not path.is_file()
    )
    if missing:
        raise ExportError(
            "Build completed without expected archives: "
            + ", ".join(str(object=path) for path in missing),
        )


def _js_text(value: Json | None) -> str | None:
    """Narrow one JSON value to ``str``.

    Args:
        value: JSON scalar candidate.

    Returns:
        The string value or ``None``.

    """
    return value if isinstance(value, str) else None


def _js_int(value: Json | None) -> int | None:
    """Narrow one JSON value to ``int`` excluding ``bool``.

    Args:
        value: JSON scalar candidate.

    Returns:
        The integer value or ``None``.

    """
    if isinstance(value, bool):
        return None
    return value if isinstance(value, int) else None


def refresh(
    *,
    directory: Path,
    ssh_port: int,
    ssh_key: Path | None = None,
    qemu_img: str | None = None,
) -> None:
    """Upgrade an exported standalone-QEMU directory in place.

    Regenerates the launcher, manifest, cloud-init seed and bundled
    firmware so an archive produced by an older run becomes boot-ready.

    Args:
        directory: Exported bundle directory (holding ``manifest.json``).
        ssh_port: Host TCP port forwarded to guest SSH.
        ssh_key: Public key injected via cloud-init; ``None`` generates
            a fresh keypair inside the export.
        qemu_img: ``qemu-img`` executable hint for firmware lookup.

    Raises:
        ExportError: When the directory is not an export bundle.

    """
    manifest: Path = directory / "manifest.json"
    if not manifest.is_file():
        msg: str = f"Not an export bundle: {directory}"
        raise ExportError(msg)
    old: Json = jsonify(v=loads(s=manifest.read_text(encoding="utf-8")))
    if not isinstance(old, dict):
        msg = f"Invalid manifest: {manifest}"
        raise ExportError(msg)
    raw_list: Json | None = old.get("assets")
    raw_assets: list[dict[str, Json]] = (
        [a for a in raw_list if isinstance(a, dict)]
        if isinstance(raw_list, list)
        else []
    )
    assets: tuple[Asset, ...] = tuple(
        Asset(
            source=_js_text(value=a.get("source")) or "",
            output=_js_text(value=a.get("output")) or "",
            kind=_js_text(value=a.get("kind")) or "resource",
            source_bytes=_js_int(value=a.get("source_bytes")) or 0,
            output_bytes=_js_int(value=a.get("output_bytes")) or 0,
            sha256=_js_text(value=a.get("sha256")) or "",
            converted=a.get("converted") is True,
        )
        for a in raw_assets
    )
    vm: Vm = Vm(
        name=_js_text(value=old.get("name"))
        or directory.name.removesuffix("-qemu"),
        architecture=_js_text(value=old.get("architecture")) or "",
        machine=_js_text(value=old.get("machine")),
        memory_mib=_js_int(value=old.get("memory_mib")),
        cpu_cores=_js_int(value=old.get("cpu_cores")),
        qemu_binary=_js_text(value=old.get("qemu_binary"))
        or "qemu-system-x86_64",
        assets=assets,
        ssh_port=_js_int(value=old.get("ssh_port")) or ssh_port,
    )
    vm = _bundle_firmware(
        vm=vm,
        out=directory,
        arch=Constants.arch.get(
            vm.architecture.lower(),
            vm.architecture.lower(),
        ),
        qemu_img=qemu_img,
    )
    vm = _bundle_secrets(
        vm=vm,
        out=directory,
        job=ExportJob(
            bundle=directory,
            output=directory,
            archive=None,
            qemu_img=qemu_img,
            compression="zstd",
            keep=True,
            ssh_port=ssh_port,
            ssh_key=ssh_key,
        ),
    )
    _write_bundle(vm=vm, out=directory)
    stdout.write(f"refreshed {directory.name}\n")


@dataclass(frozen=True, slots=True)
class DockerJob:
    """Configure portable Linux Docker worker image generation.

    Attributes:
        destination: Directory containing image archives and launch scripts.
        sources: Directory receiving the generated Docker build context,
            or ``destination/docker-context`` when omitted.
        python_version: Python minor version installed in the image.
        image_name: Local image repository name.
        architectures: Target Docker platform architectures.
        ssh_port: Default host SSH port for the launch helper.
        overwrite: Permit replacing existing exported image archives.
        dry_run: Generate build context and scripts without invoking Docker.

    """

    destination: Path
    sources: Path | None = None
    python_version: str = "3.13"
    image_name: str = "exactus-python-ssh"
    architectures: tuple[Literal["amd64", "arm64"], ...] = ("amd64", "arm64")
    ssh_port: int = 2222
    overwrite: bool = False
    dry_run: bool = False


def docker_bundle(job: DockerJob) -> tuple[Path, ...]:
    """Build and export reusable Linux SSH workers for both CPU families.

    The SSH public key is mounted at runtime, never baked into the image.
    Docker Buildx must be configured with builders supporting the requested
    architectures. The generated archives can be loaded without a registry.

    Args:
        job: Docker build and output configuration.

    Returns:
        Paths to the generated image archives (or planned paths in dry run).

    Raises:
        ExportError: If options are invalid or Docker cannot build an image.
        OSError: If writing the output files fails.

    """
    if not job.architectures or any(
        arch not in ("amd64", "arm64") for arch in job.architectures
    ):
        msg: str = "Specify at least one supported Docker architecture"
        raise ExportError(msg)
    if not job.python_version or any(
        char not in "0123456789." for char in job.python_version
    ):
        msg = "Invalid Python version for Docker base image"
        raise ExportError(msg)
    if (
        not job.image_name
        or any(
            char not in "abcdefghijklmnopqrstuvwxyz0123456789-_. /"
            for char in job.image_name.lower()
        )
        or " " in job.image_name
    ):
        msg = "Invalid Docker image repository name"
        raise ExportError(msg)
    max_port: int = 65535
    if not 1 <= job.ssh_port <= max_port:
        msg = f"SSH port must be between 1 and {max_port}"
        raise ExportError(msg)
    destination: Path = job.destination.expanduser().resolve()
    context: Path = (
        destination / "docker-context"
        if job.sources is None
        else job.sources.expanduser().resolve()
    )
    destination.mkdir(parents=True, exist_ok=True)
    context.mkdir(parents=True, exist_ok=True)
    (context / "Dockerfile").write_text(
        data=(
            f"FROM python:{job.python_version}-slim-bookworm\n"
            "ENV PYTHONDONTWRITEBYTECODE=1\n"
            "ENV PYTHONUNBUFFERED=1\n"
            "ENV PIP_DISABLE_PIP_VERSION_CHECK=1\n"
            "RUN apt-get update && apt-get install -y "
            "--no-install-recommends openssh-server ca-certificates "
            "&& useradd --create-home --shell /bin/sh worker "
            "&& mkdir -p /run/sshd /workspace /home/worker/.ssh "
            "&& chmod 700 /home/worker/.ssh "
            "&& chown -R worker:worker /workspace /home/worker/.ssh "
            "&& rm -rf /var/lib/apt/lists/*\n"
            "RUN printf '%s\\n' 'PasswordAuthentication no' "
            "'KbdInteractiveAuthentication no' 'PermitRootLogin no' "
            "'PubkeyAuthentication yes' 'AllowUsers worker' "
            "'AuthorizedKeysFile .ssh/authorized_keys' "
            "> /etc/ssh/sshd_config.d/worker.conf\n"
            "COPY --chmod=755 entrypoint.sh /entrypoint.sh\n"
            "WORKDIR /workspace\n"
            "EXPOSE 22\n"
            "HEALTHCHECK --interval=5s --timeout=2s --retries=6 "
            "CMD /usr/sbin/sshd -t || exit 1\n"
            'ENTRYPOINT ["/entrypoint.sh"]\n'
        ),
        encoding="utf-8",
    )
    (context / "entrypoint.sh").write_text(
        data=(
            "#!/bin/sh\nset -eu\n"
            "test -s /home/worker/.ssh/authorized_keys || "
            "{ echo 'Missing authorized_keys mount' >&2; exit 1; }\n"
            "ssh-keygen -A\n"
            "exec /usr/sbin/sshd -D -e\n"
        ),
        encoding="utf-8",
    )
    (context / ".dockerignore").write_text(
        data="**\n!Dockerfile\n!entrypoint.sh\n",
        encoding="utf-8",
    )
    (destination / "run-worker.sh").write_text(
        data=(
            "#!/bin/sh\nset -eu\n"
            'BASE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)\n'
            "ARCH=${1:-$(uname -m)}\n"
            'case "$ARCH" in x86_64) ARCH=amd64 ;; '
            "aarch64) ARCH=arm64 ;; amd64|arm64) ;; "
            "*) echo 'Unsupported architecture' >&2; exit 2 ;; esac\n"
            "KEY=${2:?Usage: run-worker.sh ARCH PUBLIC_KEY [PORT] [NAME]}\n"
            f"PORT=${{3:-{job.ssh_port}}}\n"
            "NAME=${4:-exactus-worker-$ARCH}\n"
            'test -s "$KEY" || '
            "{ echo 'Public key missing or empty' >&2; exit 2; }\n"
            'KEY=$(cd -- "$(dirname -- "$KEY")" && '
            'pwd)/$(basename -- "$KEY")\n'
            'docker load -i "$BASE/linux-$ARCH-docker.tar"\n'
            f'docker run -d --name "$NAME" -p "127.0.0.1:$PORT:22" '
            '--mount "type=bind,src=$KEY,'
            'dst=/home/worker/.ssh/authorized_keys,readonly" '
            "--tmpfs /run/sshd:rw,nosuid,nodev "
            f'--platform "linux/$ARCH" {job.image_name}:$ARCH\n'
        ),
        encoding="utf-8",
    )
    (destination / "run-worker.sh").chmod(mode=0o755)
    (destination / "README.md").write_text(
        data=(
            "# Offline Linux Docker workers\n\n"
            "Build once with Docker Buildx, then transfer the archives to "
            "a host with Docker installed. No registry is needed.\n\n"
            "`./run-worker.sh arm64 ~/.ssh/id_ed25519.pub 2222`\n\n"
            "`ssh -i ~/.ssh/id_ed25519 -p 2222 worker@127.0.0.1`\n\n"
            "Use `docker exec` for jobs on the same host. "
            "Only public keys are mounted; never bundle private keys. "
            "The host needs Docker, compatible CPU or binfmt emulation, "
            "and sufficient disk space. Host SSH keys are generated at "
            "first container startup. For persistent host identity, "
            "mount `/etc/ssh` from a dedicated volume.\n"
        ),
        encoding="utf-8",
    )
    outputs: tuple[Path, ...] = tuple(
        destination / f"linux-{arch}-docker.tar" for arch in job.architectures
    )
    if job.dry_run:
        return outputs
    if which(cmd="docker") is None:
        msg = "Docker executable is required to build images"
        raise ExportError(msg)
    for arch, output in zip(job.architectures, outputs, strict=True):
        if archive_exists(archive=output) and not job.overwrite:
            msg = f"Docker archive already exists: {output}"
            raise ExportError(msg)
        temporary: Path = output.with_suffix(suffix=".tar.partial")
        try:
            result: CompletedProcess[str] = run(
                args=[
                    "docker",
                    "buildx",
                    "build",
                    "--platform",
                    f"linux/{arch}",
                    "--tag",
                    f"{job.image_name}:{arch}",
                    "--output",
                    f"type=docker,dest={temporary}",
                    str(object=context),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode:
                msg = (
                    f"Docker build failed for {arch} "
                    f"(exit {result.returncode}): "
                    f"{result.stderr[-2500:]}"
                )
                raise ExportError(msg)
            temporary.replace(target=output)
            stdout.write(f"built {output}\n")
        finally:
            temporary.unlink(missing_ok=True)
    return outputs
