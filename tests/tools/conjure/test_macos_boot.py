"""Tests for the OpenCore EFI assembly used by the macOS image."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from plistlib import dumps, loads
from subprocess import CompletedProcess
from typing import TYPE_CHECKING, Final, cast
from zipfile import ZipFile

import pytest

from tools.conjure import macos_boot as boot
from tools.conjure.macos_boot import Constants, SmbiosIdentity
from tools.conjure.qemu_images import ExportError

from .helpers import check, expect

if TYPE_CHECKING:
    from tools.arach import Download
SAMPLE: Final[dict[str, object]] = {
    "#WARNING - 1": "Sample comment",
    "ACPI": {"Add": [{"Path": "x"}], "Delete": [{"x": 1}], "Patch": [{}]},
    "Booter": {"Patch": [{"x": 1}], "Quirks": {}},
    "Kernel": {
        "Add": [{"BundlePath": "Lilu.kext"}],
        "Block": [{"x": 1}],
        "Force": [{"x": 1}],
        "Patch": [{"x": 1}],
        "Quirks": {"ProvideCurrentCpuInfo": False},
    },
    "Misc": {
        "Boot": {"HideAuxiliary": True, "ShowPicker": False, "Timeout": 5},
        "Entries": [{"x": 1}],
        "Security": {"ScanPolicy": 17760515, "Vault": "Secure"},
        "Tools": [{"x": 1}],
    },
    "NVRAM": {"Add": {Constants.nvram_guid: {"boot-args": "-v"}}},
    "PlatformInfo": {"Generic": {}},
    "UEFI": {"Drivers": [{"Path": "other.efi"}], "Output": {}},
}


def _walk(*, config: bytes, path: str) -> object:
    """Read one value from a serialised ``config.plist``.

    Args:
        config: Serialised plist.
        path: Slash-separated keys and list indexes.

    Returns:
        The value found at ``path``.

    """
    node: object = loads(value=config)
    for part in path.split(sep="/"):
        node = (
            cast(typ="list[object]", val=node)[int(part)]
            if isinstance(node, list)
            else cast(typ="dict[str, object]", val=node)[part]
        )
    return node


def _randomness(nbytes: int) -> bytes:
    """Return a predictable byte string.

    Args:
        nbytes: Number of bytes requested.

    Returns:
        A repeating 0..255 pattern.

    """
    return bytes(index % 251 for index in range(nbytes))


def _identity() -> SmbiosIdentity:
    """Build the identity used by the tests.

    Returns:
        A deterministic identity.

    """
    return boot.generate_identity(randomness=_randomness)


def _archive(*, directory: Path, omit: str = "") -> Path:
    """Create a miniature OpenCore release archive.

    Args:
        directory: Directory that receives the archive.
        omit: Member to leave out, simulating an incomplete release.

    Returns:
        The archive path.

    """
    directory.mkdir(parents=True, exist_ok=True)
    path: Path = directory / "release.zip"
    release: ZipFile = ZipFile(file=path, mode="w")
    try:
        if omit != Constants.sample_member:
            release.writestr(
                zinfo_or_arcname=Constants.sample_member,
                data=dumps(value=SAMPLE),
            )
        for member in Constants.efi_members.values():
            if member != omit:
                release.writestr(zinfo_or_arcname=member, data=f"efi:{member}")
    finally:
        release.close()
    return path


class _FakeDownloader:
    """Provide a fixed archive instead of using the network."""

    def __init__(self, *, content: bytes) -> None:
        """Remember the archive bytes.

        Args:
            content: Bytes saved as the downloaded archive.

        """
        self.content: bytes = content
        self.calls: int = 0

    def __call__(
        self,
        *,
        links: tuple[Download, ...],
        directory: Path,
    ) -> tuple[Path, ...]:
        """Save the archive under the requested name.

        Args:
            links: Downloads requested.
            directory: Destination directory.

        Returns:
            The saved path.

        """
        self.calls += 1
        target: Path = directory / (links[0].filename or "download")
        target.write_bytes(data=self.content)
        return (target,)


def test_pinned_release_describes_the_official_archive() -> None:
    """The pin names the official release and a full-length digest."""
    check(
        condition=Constants.url.endswith(
            f"{Constants.version}/OpenCore-{Constants.version}-RELEASE.zip",
        ),
        reason="the URL must point at the pinned release",
    )
    expect(actual=len(Constants.sha256), expected=64)


def test_identity_has_the_shape_the_installer_expects() -> None:
    """Serial, MLB, ROM and UUID are well formed and deterministic."""
    identity: SmbiosIdentity = _identity()
    expect(actual=identity.product, expected=Constants.product)
    expect(actual=(len(identity.serial), len(identity.mlb)), expected=(12, 17))
    check(
        condition=identity.serial.startswith("C02"),
        reason="serial starts with the fixed prefix",
    )
    expect(actual=len(identity.rom), expected=6)
    expect(actual=identity.uuid, expected=identity.uuid.upper())
    expect(actual=identity.uuid[14], expected="4")
    expect(actual=_identity(), expected=identity)


def test_two_identities_differ_with_real_randomness() -> None:
    """Default randomness is not constant."""
    check(
        condition=boot.generate_identity() != boot.generate_identity(),
        reason="identities must be unique per guest",
    )


def test_config_is_derived_from_the_sample() -> None:
    """Sample comments and kexts go; identity and boot arguments arrive."""
    identity: SmbiosIdentity = _identity()
    config: bytes = boot.build_config(
        sample=dumps(value=SAMPLE),
        identity=identity,
    )
    check(
        condition=not any(key.startswith("#") for key in loads(value=config)),
        reason="sample warning keys must be removed",
    )
    expect(actual=_walk(config=config, path="Kernel/Add"), expected=[])
    expect(actual=_walk(config=config, path="Kernel/Block"), expected=[])
    expect(actual=_walk(config=config, path="Kernel/Patch"), expected=[])
    expect(
        actual=_walk(
            config=config,
            path=f"NVRAM/Add/{Constants.nvram_guid}/prev-lang:kbd",
        ),
        expected=b"en-US:0",
    )
    expect(
        actual=[
            _walk(config=config, path=f"UEFI/Drivers/{index}/Path")
            for index in range(2)
        ],
        expected=["OpenRuntime.efi", "OpenHfsPlus.efi"],
    )
    expect(
        actual=_walk(config=config, path="Misc/Boot/HideAuxiliary"),
        expected=False,
    )
    expect(
        actual=_walk(config=config, path="Misc/Boot/ShowPicker"),
        expected=True,
    )
    expect(
        actual=_walk(config=config, path="Misc/Security/ScanPolicy"),
        expected=0,
    )
    expect(
        actual=_walk(
            config=config,
            path="PlatformInfo/Generic/SystemSerialNumber",
        ),
        expected=identity.serial,
    )
    expect(
        actual=_walk(config=config, path="PlatformInfo/Generic/ROM"),
        expected=identity.rom,
    )
    expect(
        actual=_walk(
            config=config,
            path=f"NVRAM/Add/{Constants.nvram_guid}/boot-args",
        ),
        expected=Constants.boot_args,
    )
    expect(
        actual=_walk(
            config=config,
            path="Kernel/Quirks/ProvideCurrentCpuInfo",
        ),
        expected=True,
    )


def test_boot_arguments_can_be_replaced() -> None:
    """A caller can add kernel arguments such as a serial console."""
    config: bytes = boot.build_config(
        sample=dumps(value=SAMPLE),
        identity=_identity(),
        boot_args="-v serial=3",
    )
    expect(
        actual=_walk(
            config=config,
            path=f"NVRAM/Add/{Constants.nvram_guid}/boot-args",
        ),
        expected="-v serial=3",
    )


def test_sample_without_a_section_is_rejected() -> None:
    """A sample that lacks a section stops the build, naming it."""
    broken: dict[str, object] = {
        key: value for key, value in SAMPLE.items() if key != "UEFI"
    }
    with pytest.raises(expected_exception=ExportError, match="UEFI"):
        boot.build_config(sample=dumps(value=broken), identity=_identity())


def test_efi_tree_is_written_from_the_archive(tmp_path: Path) -> None:
    """Every EFI file lands where OpenCore expects it.

    Args:
        tmp_path: Test workspace.

    """
    root: Path = boot.assemble_efi(
        archive=_archive(directory=tmp_path / "src"),
        directory=tmp_path / "efi",
        identity=_identity(),
    )
    for target, member in Constants.efi_members.items():
        expect(
            actual=(root / target).read_text(encoding="utf-8"),
            expected=f"efi:{member}",
        )
    config: bytes = (root / "EFI/OC/config.plist").read_bytes()
    check(
        condition="Kernel" in loads(value=config),
        reason="config.plist must be valid",
    )


def test_incomplete_archive_is_reported(tmp_path: Path) -> None:
    """A release missing a needed file is an error, not a half EFI.

    Args:
        tmp_path: Test workspace.

    """
    member: str = Constants.efi_members["EFI/OC/OpenCore.efi"]
    with pytest.raises(expected_exception=ExportError, match="cannot supply"):
        boot.assemble_efi(
            archive=_archive(directory=tmp_path / "src", omit=member),
            directory=tmp_path / "efi",
            identity=_identity(),
        )


def test_damaged_archive_is_reported(tmp_path: Path) -> None:
    """A file that is not a zip archive is an error.

    Args:
        tmp_path: Test workspace.

    """
    archive: Path = tmp_path / "bad.zip"
    archive.write_bytes(data=b"not a zip file")
    with pytest.raises(expected_exception=ExportError, match="cannot supply"):
        boot.assemble_efi(
            archive=archive,
            directory=tmp_path / "efi",
            identity=_identity(),
        )


def test_fetch_downloads_verifies_and_then_reuses(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The archive is fetched once, verified, and kept.

    Args:
        tmp_path: Test workspace.
        monkeypatch: Pytest monkeypatch fixture.

    """
    content: bytes = _archive(directory=tmp_path / "src").read_bytes()
    monkeypatch.setattr(
        target=Constants,
        name="sha256",
        value=sha256(data=content).hexdigest(),
    )
    downloader: _FakeDownloader = _FakeDownloader(content=content)
    stored: Path = boot.fetch_opencore(
        directory=tmp_path / "iso",
        download=downloader,
    )
    expect(actual=stored.name, expected=Constants.archive_name)
    expect(actual=stored.read_bytes(), expected=content)
    expect(
        actual=sorted(path.name for path in (tmp_path / "iso").iterdir()),
        expected=[Constants.archive_name],
    )
    _ = boot.fetch_opencore(directory=tmp_path / "iso", download=downloader)
    expect(actual=downloader.calls, expected=1)


def test_wrong_digest_installs_nothing(tmp_path: Path) -> None:
    """A download that is not the pinned release is discarded.

    Args:
        tmp_path: Test workspace.

    """
    with pytest.raises(expected_exception=ExportError, match="not the pinned"):
        boot.fetch_opencore(
            directory=tmp_path / "iso",
            download=_FakeDownloader(content=b"tampered"),
        )
    expect(actual=list((tmp_path / "iso").iterdir()), expected=[])


def test_stored_archive_with_a_wrong_digest_is_not_overwritten(
    tmp_path: Path,
) -> None:
    """A damaged stored archive is reported and left untouched.

    Args:
        tmp_path: Test workspace.

    """
    directory: Path = tmp_path / "iso"
    directory.mkdir()
    stored: Path = directory / Constants.archive_name
    stored.write_bytes(data=b"damaged")
    downloader: _FakeDownloader = _FakeDownloader(content=b"other")
    with pytest.raises(expected_exception=ExportError, match="not the pinned"):
        boot.fetch_opencore(directory=directory, download=downloader)
    expect(actual=stored.read_bytes(), expected=b"damaged")
    expect(actual=downloader.calls, expected=0)


@pytest.mark.parametrize("product", Constants.mce_models)
def test_models_that_load_the_mce_reporter_are_refused(product: str) -> None:
    """A model whose board loads the crashing driver is never presented.

    Args:
        product: Model identifier the reporter's personality matches.

    """
    with pytest.raises(expected_exception=ExportError, match="MCEReporter"):
        _ = boot.generate_identity(product=product)


def test_the_default_model_is_not_one_the_reporter_matches() -> None:
    """The pinned default must stay clear of the driver's allow-list."""
    check(
        condition=Constants.product not in Constants.mce_models,
        reason="the default model would load AppleIntelMCEReporter",
    )


def test_other_supported_models_are_accepted() -> None:
    """A consumer model not on the allow-list produces an identity."""
    expect(
        actual=boot.generate_identity(product="Macmini8,1").product,
        expected="Macmini8,1",
    )


def test_conversion_writes_the_disk_atomically(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The raw disk appears only once qemu-img succeeded.

    Args:
        tmp_path: Test workspace.
        monkeypatch: Pytest monkeypatch fixture.

    """
    seen: list[list[str]] = []

    def fake_run(
        *,
        args: list[str],
        capture_output: bool,
        text: bool,
        check: bool,
    ) -> CompletedProcess[str]:
        """Pretend to run qemu-img.

        Args:
            args: Command line.
            capture_output: Ignored.
            text: Ignored.
            check: Ignored.

        Returns:
            A successful result after writing the output file.

        """
        _ = (capture_output, text, check)
        seen.append(args)
        _ = Path(args[-1]).write_bytes(data=b"raw")
        return CompletedProcess(args=args, returncode=0, stderr="")

    monkeypatch.setattr(target=boot, name="run", value=fake_run)
    destination: Path = tmp_path / "out" / "macos.raw"
    result: Path = boot.convert_recovery_image(
        image=tmp_path / "in.dmg",
        destination=destination,
        qemu_img="qemu-img",
    )
    expect(actual=result.read_bytes(), expected=b"raw")
    expect(actual=seen[0][1:6], expected=["convert", "-f", "dmg", "-O", "raw"])
    expect(
        actual=[path.name for path in destination.parent.iterdir()],
        expected=["macos.raw"],
    )


def test_failed_conversion_leaves_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failing qemu-img is reported and leaves no partial disk.

    Args:
        tmp_path: Test workspace.
        monkeypatch: Pytest monkeypatch fixture.

    """

    def fake_run(
        *,
        args: list[str],
        capture_output: bool,
        text: bool,
        check: bool,
    ) -> CompletedProcess[str]:
        """Fail after leaving a partial file behind.

        Args:
            args: Command line.
            capture_output: Ignored.
            text: Ignored.
            check: Ignored.

        Returns:
            A failed result.

        """
        _ = (capture_output, text, check)
        _ = Path(args[-1]).write_bytes(data=b"half")
        return CompletedProcess(args=args, returncode=1, stderr="boom")

    monkeypatch.setattr(target=boot, name="run", value=fake_run)
    with pytest.raises(expected_exception=ExportError, match="boom"):
        boot.convert_recovery_image(
            image=tmp_path / "in.dmg",
            destination=tmp_path / "out" / "macos.raw",
            qemu_img="qemu-img",
        )
    expect(actual=list((tmp_path / "out").iterdir()), expected=[])


def test_conversion_needs_qemu_img(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A missing qemu-img is a clear error.

    Args:
        tmp_path: Test workspace.
        monkeypatch: Pytest monkeypatch fixture.

    """

    def missing(*, cmd: str) -> None:
        """Pretend that qemu-img is not installed.

        Args:
            cmd: Executable that was looked up.

        """
        _ = cmd

    monkeypatch.setattr(target=boot, name="which", value=missing)
    with pytest.raises(expected_exception=ExportError, match="qemu-img"):
        boot.convert_recovery_image(
            image=tmp_path / "in.dmg",
            destination=tmp_path / "macos.raw",
        )
