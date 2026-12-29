"""Assemble the OpenCore EFI that boots Intel macOS under QEMU.

OpenCore is taken from the official OpenCorePkg release, pinned by SHA-256.
Its ``config.plist`` is derived from the release's own ``Sample.plist``, so no
third-party bootloader image is involved.
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from plistlib import dumps, loads
from secrets import token_bytes
from shutil import move, which
from subprocess import CompletedProcess, run
from tempfile import TemporaryDirectory
from typing import Final, Protocol, cast, final
from uuid import UUID
from zipfile import BadZipFile, ZipFile

from tools.arach import Download
from tools.conjure.macos_recovery import Downloader, arach_downloader
from tools.conjure.qemu_images import ExportError

type Plist = dict[str, object]


class RandomBytes(Protocol):
    """Produce random bytes."""

    def __call__(self, nbytes: int) -> bytes:
        """Return random bytes.

        Args:
            nbytes: Number of bytes wanted.

        Returns:
            That many random bytes.

        """
        ...


@final
class Constants:
    """Pinned OpenCore release and the EFI layout built from it.

    Attributes:
        version: OpenCorePkg release that is pinned.
        url: Official release archive.
        sha256: Digest GitHub publishes for that archive.
        archive_name: Name the archive is stored under.
        sample_member: Archive member that supplies the base configuration.
        efi_members: Archive members copied into the EFI, by target path.
        nvram_guid: NVRAM namespace that holds ``boot-args``.
        boot_args: Kernel arguments that make the boot visible.
        language: Recovery language and keyboard written to NVRAM.
        product: Model the guest presents. It must not be one of
            ``mce_models``.
        mce_models: Models whose board IDs make macOS load
            ``AppleIntelMCEReporter``, a driver that cannot initialise on an
            emulated CPU and then panics the kernel.
        sample_comment_prefix: Prefix of the sample's warning keys.
        serial_prefix: Fixed start of generated serial numbers and MLBs.
        hex_digits: Digits available to generated identifiers.

    """

    version: Final[str] = "1.0.8"
    url: Final[str] = (
        "https://github.com/acidanthera/OpenCorePkg/releases/download/"
        "1.0.8/OpenCore-1.0.8-RELEASE.zip"
    )
    sha256: Final[str] = (
        "2011e8b7216ecb2645d97ea710df965947edd406846e92050b9bc4190be6d27b"
    )
    archive_name: Final[str] = "macos-amd64-qemu-opencore.zip"
    sample_member: Final[str] = "Docs/Sample.plist"
    efi_members: Final[dict[str, str]] = {
        "EFI/BOOT/BOOTx64.efi": "X64/EFI/BOOT/BOOTx64.efi",
        "EFI/OC/OpenCore.efi": "X64/EFI/OC/OpenCore.efi",
        "EFI/OC/Drivers/OpenRuntime.efi": "X64/EFI/OC/Drivers/OpenRuntime.efi",
        "EFI/OC/Drivers/OpenHfsPlus.efi": "X64/EFI/OC/Drivers/OpenHfsPlus.efi",
    }
    nvram_guid: Final[str] = "7C436110-AB2A-4BBB-A880-FE41995C9F82"
    boot_args: Final[str] = "-v keepsyms=1 debug=0x100"
    language: Final[bytes] = b"en-US:0"
    product: Final[str] = "iMac20,1"
    mce_models: Final[tuple[str, ...]] = (
        "iMacPro1,1",
        "MacPro6,1",
        "MacPro7,1",
    )
    sample_comment_prefix: Final[str] = "#"
    serial_prefix: Final[str] = "C02"
    hex_digits: Final[str] = "0123456789ABCDEF"


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class SmbiosIdentity:
    """Describe the Mac the guest believes it is.

    Attributes:
        product: Apple model identifier that macOS supports.
        serial: System serial number.
        mlb: Main logic board serial.
        rom: Six-byte ROM address.
        uuid: System UUID.

    """

    product: str
    serial: str
    mlb: str
    rom: bytes
    uuid: str


def generate_identity(
    *,
    product: str = Constants.product,
    randomness: RandomBytes = token_bytes,
) -> SmbiosIdentity:
    """Create a fresh, well-shaped Mac identity.

    The values only need the right shape for the installer, so they come
    from the supplied randomness and are never looked up anywhere.

    Args:
        product: Model identifier to present.
        randomness: Source of random bytes; cryptographic by default.

    Returns:
        A new identity.

    Raises:
        ExportError: When the model is one macOS pairs with a driver that
            crashes on an emulated CPU.

    """
    if product in Constants.mce_models:
        msg: str = (
            f"{product} makes macOS load AppleIntelMCEReporter, which "
            "panics on an emulated CPU; choose another model"
        )
        raise ExportError(msg)
    digits: str = Constants.hex_digits
    serial_tail: str = "".join(
        digits[byte % len(digits)] for byte in randomness(nbytes=9)
    )
    mlb_tail: str = "".join(
        digits[byte % len(digits)] for byte in randomness(nbytes=14)
    )
    return SmbiosIdentity(
        product=product,
        serial=Constants.serial_prefix + serial_tail,
        mlb=Constants.serial_prefix + mlb_tail,
        rom=randomness(nbytes=6),
        uuid=str(object=UUID(bytes=randomness(nbytes=16), version=4)).upper(),
    )


def _verify_digest(*, path: Path) -> None:
    """Require a file to match the pinned release digest.

    Args:
        path: File to check.

    Raises:
        ExportError: When the digest differs.

    """
    digest: str = sha256(data=path.read_bytes()).hexdigest()
    if digest != Constants.sha256:
        msg: str = f"OpenCore archive digest {digest} is not the pinned one"
        raise ExportError(msg)


def fetch_opencore(
    *,
    directory: Path,
    download: Downloader | None = None,
) -> Path:
    """Fetch the pinned OpenCore release, or verify the stored copy.

    A stored archive is only checked, never replaced; a damaged one is
    reported so nothing is overwritten silently.

    Args:
        directory: Directory that keeps the archive.
        download: Replacement for the Arach download, for tests.

    Returns:
        Path of the verified archive.

    """
    stored: Path = directory / Constants.archive_name
    if stored.is_file():
        _verify_digest(path=stored)
        return stored
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".opencore-", dir=directory) as staging:
        fetch: Downloader = download or arach_downloader
        (fetched,) = fetch(
            links=(Download(url=Constants.url, filename="opencore.zip"),),
            directory=Path(staging),
        )
        _verify_digest(path=fetched)
        _ = move(src=fetched, dst=stored)
    return stored


def build_config(
    *,
    sample: bytes,
    identity: SmbiosIdentity,
    boot_args: str = Constants.boot_args,
) -> bytes:
    """Derive the guest's ``config.plist`` from OpenCore's sample.

    Args:
        sample: Bytes of the release's ``Sample.plist``.
        identity: Mac identity to present.
        boot_args: Kernel arguments to set.

    Returns:
        Serialised ``config.plist``.

    """
    config: Plist = loads(value=sample)
    for key in [
        key
        for key in config
        if key.startswith(Constants.sample_comment_prefix)
    ]:
        del config[key]
    _configure_firmware(config=config)
    _configure_platform(config=config, identity=identity, boot_args=boot_args)
    return dumps(value=config, sort_keys=False)


def _section(*, config: Plist, name: str) -> Plist:
    """Return one top-level configuration section.

    Args:
        config: Parsed ``config.plist``.
        name: Section name.

    Returns:
        The section dictionary.

    Raises:
        ExportError: When the sample lacks the section.

    """
    section: object = config.get(name)
    if not isinstance(section, dict):
        msg: str = f"OpenCore sample has no {name} section"
        raise ExportError(msg)
    return cast(typ="Plist", val=section)


def _configure_firmware(*, config: Plist) -> None:
    """Keep only what a QEMU guest needs and let the picker show recovery.

    Args:
        config: Parsed ``config.plist``, changed in place.

    """
    kernel: Plist = _section(config=config, name="Kernel")
    kernel["Add"] = []
    kernel["Block"] = []
    kernel["Force"] = []
    kernel["Patch"] = []
    _section(config=kernel, name="Quirks").update(
        PanicNoKextDump=True,
        PowerTimeoutKernelPanic=True,
        ProvideCurrentCpuInfo=True,
        DisableIoMapper=True,
    )
    uefi: Plist = _section(config=config, name="UEFI")
    uefi["Drivers"] = [
        {
            "Arguments": "",
            "Comment": comment,
            "Enabled": True,
            "LoadEarly": False,
            "Path": path,
        }
        for path, comment in (
            ("OpenRuntime.efi", "OpenCore runtime services"),
            ("OpenHfsPlus.efi", "HFS+ recovery volume"),
        )
    ]
    _section(config=uefi, name="Output").update(
        Resolution="1280x800@32",
        ProvideConsoleGop=True,
    )
    acpi: Plist = _section(config=config, name="ACPI")
    for key in ("Add", "Delete", "Patch"):
        acpi[key] = []
    booter: Plist = _section(config=config, name="Booter")
    booter["Patch"] = []
    misc: Plist = _section(config=config, name="Misc")
    misc["Tools"] = []
    misc["Entries"] = []
    _section(config=misc, name="Boot").update(
        HideAuxiliary=False,
        ShowPicker=True,
        Timeout=0,
    )
    _section(config=misc, name="Security").update(
        ScanPolicy=0,
        SecureBootModel="Disabled",
        Vault="Optional",
        DmgLoading="Any",
    )


def _configure_platform(
    *,
    config: Plist,
    identity: SmbiosIdentity,
    boot_args: str,
) -> None:
    """Present the Mac identity and the kernel boot arguments.

    Args:
        config: Parsed ``config.plist``, changed in place.
        identity: Mac identity to present.
        boot_args: Kernel arguments to set.

    """
    platform: Plist = _section(config=config, name="PlatformInfo")
    platform["UpdateSMBIOSMode"] = "Create"
    _section(config=platform, name="Generic").update(
        SystemProductName=identity.product,
        SystemSerialNumber=identity.serial,
        MLB=identity.mlb,
        ROM=identity.rom,
        SystemUUID=identity.uuid,
    )
    nvram: Plist = _section(config=config, name="NVRAM")
    namespace: Plist = _section(
        config=_section(config=nvram, name="Add"),
        name=Constants.nvram_guid,
    )
    namespace["boot-args"] = boot_args
    namespace["prev-lang:kbd"] = Constants.language


def assemble_efi(
    *,
    archive: Path,
    directory: Path,
    identity: SmbiosIdentity,
    boot_args: str = Constants.boot_args,
) -> Path:
    """Write the OpenCore EFI tree for one guest.

    Args:
        archive: Verified OpenCore release archive.
        directory: Directory that receives the ``EFI`` tree.
        identity: Mac identity to present.
        boot_args: Kernel arguments to set.

    Returns:
        The directory holding the ``EFI`` tree.

    Raises:
        ExportError: When the archive is damaged or lacks a needed file.

    """
    try:
        with ZipFile(file=archive) as release:
            sample: bytes = release.read(name=Constants.sample_member)
            files: dict[str, bytes] = {
                target: release.read(name=member)
                for target, member in Constants.efi_members.items()
            }
    except (BadZipFile, KeyError) as error:
        msg: str = f"OpenCore archive cannot supply the EFI: {error}"
        raise ExportError(msg) from error
    files["EFI/OC/config.plist"] = build_config(
        sample=sample,
        identity=identity,
        boot_args=boot_args,
    )
    for target, data in files.items():
        destination: Path = directory / target
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data=data)
    return directory


def convert_recovery_image(
    *,
    image: Path,
    destination: Path,
    qemu_img: str | None = None,
) -> Path:
    """Convert a recovery ``.dmg`` into a raw GPT disk on any host.

    Args:
        image: Verified ``BaseSystem.dmg``.
        destination: Raw disk to create.
        qemu_img: ``qemu-img`` executable; found on ``PATH`` when omitted.

    Returns:
        The created raw disk.

    Raises:
        ExportError: When ``qemu-img`` is missing or the conversion fails.

    """
    executable: str | None = qemu_img or which(cmd="qemu-img")
    if executable is None:
        msg: str = "qemu-img is required to convert the recovery image"
        raise ExportError(msg)
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial: Path = destination.with_name(name=f".{destination.name}.part")
    converted: CompletedProcess[str] = run(
        args=[
            executable,
            "convert",
            "-f",
            "dmg",
            "-O",
            "raw",
            str(object=image),
            str(object=partial),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if converted.returncode:
        partial.unlink(missing_ok=True)
        detail: str = converted.stderr[-300:]
        msg = f"qemu-img could not convert the recovery image: {detail}"
        raise ExportError(msg)
    _ = partial.replace(target=destination)
    return destination
