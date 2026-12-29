"""Windows ISO image-builder contract tests."""

from __future__ import annotations

from pathlib import Path
from subprocess import CompletedProcess
from typing import TYPE_CHECKING, Final, Self, final

import pytest

from tools.conjure import windows_images as windows
from tools.conjure.qemu_images import ExportError
from tools.conjure.windows_images import (
    BundleInputs,
    InstallLaunch,
    WindowsBuildOptions,
    WindowsIsoSource,
    unattend,
)

from .helpers import check, expect

if TYPE_CHECKING:
    from collections.abc import Callable


def _source(*, root: Path) -> WindowsIsoSource:
    """Return a deterministic Windows source fixture.

    Args:
        root: Isolated source directory.

    Returns:
        Windows source declaration.

    """
    return WindowsIsoSource(
        iso=root / "windows.iso",
        architecture="arm64",
        image_index=3,
        sha256="0" * 64,
        python_installer_url="https://example.invalid/python.exe",
        language="en-GB",
        product_key="VK7JG-NPHTM-C97JM-9MPGT-3V66T",
    )


def test_source_name_is_architecture_specific(tmp_path: Path) -> None:
    """ISO sources expose stable worker image names.

    Args:
        tmp_path: Isolated source directory.

    """
    expect(actual=_source(root=tmp_path).name, expected="windows-arm64")


def test_unattend_is_rendered_from_external_template(tmp_path: Path) -> None:
    """External XML tokens receive source-specific setup values.

    Args:
        tmp_path: Isolated source directory.

    """
    template: Path = (
        Path(__file__).parents[3]
        / "tools/conjure/templates/images/windows/setup/Autounattend.xml"
    )
    credential: str = tmp_path.name
    rendered: str = unattend(
        source=_source(root=tmp_path),
        password=credential,
        template=template,
    )
    check(
        condition=rendered.startswith('<?xml version="1.0"'),
        reason="template must remain an XML document",
    )
    check(condition="{{" not in rendered, reason="all tokens must render")
    check(condition="arm64" in rendered, reason="architecture must render")
    check(condition="en-GB" in rendered, reason="locale must render")
    check(condition="<Value>3</Value>" in rendered, reason="index must render")
    check(
        condition="VK7JG-NPHTM-C97JM-9MPGT-3V66T" in rendered,
        reason="edition-selecting key must render",
    )


def test_source_validation_rejects_invalid_coordinates(tmp_path: Path) -> None:
    """Reject invalid WIM indices, checksums, and languages.

    Args:
        tmp_path: Isolated source directory.

    """
    values: tuple[tuple[int, str, str, str], ...] = (
        (0, "0" * 64, "en-US", "index must be positive"),
        (1, "short", "en-US", "64 hexadecimal digits"),
        (1, "0" * 64, "", "language must not be empty"),
    )
    for index, digest, language, pattern in values:
        with pytest.raises(expected_exception=ValueError, match=pattern):
            WindowsIsoSource(
                iso=tmp_path / "windows.iso",
                architecture="amd64",
                image_index=index,
                sha256=digest,
                python_installer_url="https://example.invalid/python.exe",
                language=language,
            )


def test_file_helpers_and_identity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Hash files and create or reject SSH identities deterministically.

    Args:
        tmp_path: Isolated source directory.
        monkeypatch: Pytest monkeypatch fixture.

    """
    payload: Path = tmp_path / "payload"
    payload.write_bytes(data=b"abc")
    expect(
        actual=windows.digest(path=payload),
        expected="ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
    )

    def keygen(
        *,
        args: list[str],
        **_options: object,
    ) -> CompletedProcess[bytes]:
        """Create the requested fake keypair.

        Args:
            args: SSH keygen arguments.
            **_options: Ignored process options.

        Returns:
            Successful process result.

        """
        private: Path = Path(args[-1])
        private.write_text(data="private", encoding="utf-8")
        private.with_suffix(suffix=".pub").write_text(
            data="public",
            encoding="utf-8",
        )
        return CompletedProcess(args=args, returncode=0)

    monkeypatch.setattr(target=windows, name="run", value=keygen)
    private, public = windows.ensure_identity(directory=tmp_path / "ssh")
    check(condition=private.is_file(), reason="private key must exist")
    check(condition=public.is_file(), reason="public key must exist")
    expect(
        actual=windows.ensure_identity(directory=tmp_path / "ssh"),
        expected=(private, public),
    )
    private.unlink()

    def failed_keygen(**_options: object) -> CompletedProcess[bytes]:
        """Fail the fake keypair generation.

        Args:
            **_options: Ignored process options.

        Returns:
            Failed process result.

        """
        return CompletedProcess(args=[], returncode=1)

    monkeypatch.setattr(target=windows, name="run", value=failed_keygen)
    with pytest.raises(expected_exception=ExportError, match="ssh-keygen"):
        windows.ensure_identity(directory=tmp_path / "broken")


def test_download_and_answer_media(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Build external-template answer media and expose download failures.

    Args:
        tmp_path: Isolated source directory.
        monkeypatch: Pytest monkeypatch fixture.

    """
    template_root: Path = Path(__file__).parents[3] / "tools/conjure/templates"
    source: WindowsIsoSource = _source(root=tmp_path)
    installer: Path = tmp_path / "python.exe"
    installer.write_bytes(data=b"python")
    source = WindowsIsoSource(
        iso=source.iso,
        architecture=source.architecture,
        image_index=source.image_index,
        sha256=source.sha256,
        python_installer_url=source.python_installer_url,
        language=source.language,
        python_installer=installer,
    )
    public: Path = tmp_path / "id.pub"
    public.write_text(data="ssh-ed25519 test", encoding="utf-8")

    def media(*, args: list[str], **_options: object) -> CompletedProcess[str]:
        """Create the requested answer media.

        Args:
            args: Media tool arguments.
            **_options: Ignored process options.

        Returns:
            Successful process result.

        """
        Path(args[-1]).write_bytes(data=b"media")
        return CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(target=windows, name="run", value=media)
    credential: str = tmp_path.name
    result: Path = windows.answer_media(
        directory=tmp_path / "work",
        source=source,
        public_key=public,
        password=credential,
        options=WindowsBuildOptions(
            answer_template=template_root
            / "images/windows/setup/Autounattend.xml",
            provision_template=template_root
            / "images/windows/provision/provision.ps1",
        ),
    )
    check(condition=result.is_file(), reason="answer media must exist")
    existing: Path = tmp_path / "existing"
    existing.write_bytes(data=b"cached")
    windows.download(url="https://example.invalid", destination=existing)

    def failed_download(**_options: object) -> CompletedProcess[str]:
        """Fail the fake download.

        Args:
            **_options: Ignored process options.

        Returns:
            Failed process result.

        """
        return CompletedProcess(
            args=[],
            returncode=1,
            stdout="",
            stderr="network",
        )

    monkeypatch.setattr(target=windows, name="run", value=failed_download)
    with pytest.raises(expected_exception=ExportError, match="network"):
        windows.download(
            url="https://example.invalid",
            destination=tmp_path / "missing",
        )


def test_runtime_arguments_and_bundle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Render architecture-aware QEMU arguments and portable metadata.

    Args:
        tmp_path: Isolated source directory.
        monkeypatch: Pytest monkeypatch fixture.

    """
    source: WindowsIsoSource = _source(root=tmp_path)
    driver: Path = tmp_path / "driver.iso"
    driver.write_bytes(data=b"driver")
    source = WindowsIsoSource(
        iso=source.iso,
        architecture="arm64",
        image_index=source.image_index,
        sha256=source.sha256,
        python_installer_url=source.python_installer_url,
        language=source.language,
        driver_iso=driver,
    )
    files: dict[str, Path] = {
        name: tmp_path / name
        for name in ("disk", "answer", "code", "vars", "pid", "log", "monitor")
    }
    launch: InstallLaunch = InstallLaunch(
        disk=files["disk"],
        answer_media=files["answer"],
        firmware_code=files["code"],
        firmware_vars=files["vars"],
        port=2222,
        pid_file=files["pid"],
        log_file=files["log"],
        monitor_file=files["monitor"],
    )

    def locate_qemu(*, cmd: str, **_values: object) -> str:
        """Locate the QEMU executables deterministically.

        Args:
            cmd: Executable name being resolved.
            **_values: Ignored lookup options.

        Returns:
            The canned executable path.

        """
        _ = cmd
        return "/qemu"

    monkeypatch.setattr(target=windows, name="which", value=locate_qemu)
    arguments: list[str] = windows.install_arguments(
        source=source,
        options=WindowsBuildOptions(),
        launch=launch,
    )
    check(condition="ramfb" in arguments, reason="ARM uses ramfb")
    check(
        condition=str(object=driver) in " ".join(arguments),
        reason="driver attached",
    )
    disk_file: Path = files["disk"]
    code_file: Path = files["code"]
    vars_file: Path = files["vars"]
    disk_file.write_bytes(data=b"data")
    code_file.write_bytes(data=b"data")
    vars_file.write_bytes(data=b"data")
    identity: Path = tmp_path / "identity"
    public: Path = tmp_path / "identity.pub"
    identity.write_text(data="private", encoding="utf-8")
    public.write_text(data="public", encoding="utf-8")
    bundle: Path = tmp_path / "bundle"
    windows.write_bundle(
        bundle=bundle,
        source=source,
        inputs=BundleInputs(
            disk=files["disk"],
            firmware_code=files["code"],
            firmware_vars=files["vars"],
            identity=identity,
            public_key=public,
        ),
        options=WindowsBuildOptions(),
    )
    check(
        condition=(bundle / "manifest.json").is_file(),
        reason="manifest written",
    )
    archive: Path = tmp_path / "bundle.tar.xz"
    windows.archive(bundle=bundle, destination=archive)
    check(condition=archive.is_file(), reason="bundle archived")


@final
class FakeSocket:
    """Answer every socket probe the installer readiness loops make."""

    def __init__(self, **_options: object) -> None:
        """Accept the family and type arguments the real class takes.

        Args:
            **_options: Ignored socket options.

        """
        _ = _options

    @staticmethod
    def bind(address: object) -> None:
        """Pretend to bind an ephemeral port.

        Args:
            address: Ignored bind address.

        """
        _ = address

    @staticmethod
    def getsockname() -> tuple[str, int]:
        """Report a canned ephemeral port.

        Returns:
            Loopback address and port.

        """
        return ("127.0.0.1", 44122)

    @staticmethod
    def settimeout(seconds: float) -> None:
        """Accept a timeout without applying it.

        Args:
            seconds: Ignored timeout.

        """
        _ = seconds

    @staticmethod
    def connect(address: object) -> None:
        """Pretend to connect anywhere.

        Args:
            address: Ignored remote address.

        """
        _ = address

    @staticmethod
    def recv(size: int) -> bytes:
        """Return an SSH banner.

        Args:
            size: Ignored byte count.

        Returns:
            The banner bytes.

        """
        _ = size
        return b"SSH-2.0-OpenSSH_for_Windows_9.5"

    @staticmethod
    def sendall(data: bytes) -> None:
        """Accept monitor keys without sending them.

        Args:
            data: Ignored payload.

        """
        _ = data

    def __enter__(self) -> Self:
        """Return the probe for ``with`` blocks.

        Returns:
            This socket.

        """
        return self

    def __exit__(self, *ignored: object) -> None:
        """Close the probe.

        Args:
            *ignored: Exception details.

        """
        _ = ignored


@final
class FakeGuest:
    """Keep the fake QEMU process alive until shutdown lands.

    Attributes:
        pids: Process identifiers observed by kill probes.

    """

    def __init__(self) -> None:
        """Start with no process probes seen."""
        self.pids: list[int] = []

    def kill(self, pid: int, sig: int) -> None:
        """Keep the guest alive for two probes then report it exited.

        Args:
            pid: Process identifier.
            sig: Ignored signal number.

        Raises:
            OSError: Once the guest has shut down.

        """
        _ = sig
        self.pids.append(pid)
        if len(self.pids) > Constants.alive_probes:
            msg: str = "guest exited"
            raise OSError(msg)


def _qemu_process(
    *,
    args: list[str],
    **_options: object,
) -> CompletedProcess[str]:
    """Simulate every host process the Windows build invokes.

    Args:
        args: Process argument vector.
        **_options: Ignored process options.

    Returns:
        Successful process result.

    """
    if "-srcfolder" in args:
        Path(args[-1]).write_bytes(data=b"media")
    if "-pidfile" in args:
        Path(args[args.index("-pidfile") + 1]).write_text(
            data="424242",
            encoding="utf-8",
        )
    if "ssh-keygen" in args:
        key: Path = Path(args[-1])
        key.write_text(data="private", encoding="utf-8")
        key.with_suffix(suffix=".pub").write_text(
            data="public",
            encoding="utf-8",
        )
    for candidate in args:
        if candidate.endswith(".qcow2"):
            Path(candidate).write_bytes(data=b"disk")
    return CompletedProcess(args=args, returncode=0, stdout="", stderr="")


def _no_sleep(seconds: float) -> None:
    """Skip readiness polling delays.

    Args:
        seconds: Ignored delay.

    """
    _ = seconds


def _locate_tool(*, cmd: str, **_options: object) -> str:
    """Locate host tools deterministically.

    Args:
        cmd: Executable name being resolved.
        **_options: Ignored lookup options.

    Returns:
        The canned executable path.

    """
    _ = cmd
    return "/qemu"


def _installer_download(*, url: str, destination: Path) -> None:
    """Write the installer the build would fetch.

    Args:
        url: Ignored download URL.
        destination: Destination file.

    """
    _ = url
    destination.write_bytes(data=b"installer")


def _placeholder_copy2(*, src: Path, dst: Path) -> str:
    """Skip copying firmware placeholders that do not exist.

    Args:
        src: Ignored source.
        dst: Destination path.

    Returns:
        The destination, like ``copy2``.

    """
    _ = src
    return str(object=dst)


def _install_build_fakes(*, monkeypatch: pytest.MonkeyPatch) -> None:
    """Install every host fake the build orchestration needs.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """
    real_is_file: Callable[[Path], bool] = Path.is_file

    def is_file(self: Path) -> bool:
        """Report bundled firmware templates as present.

        Args:
            self: Path being tested.

        Returns:
            Whether the path exists or names a firmware file.

        """
        return self.name.endswith(".fd") or real_is_file(self)

    guest: FakeGuest = FakeGuest()
    monkeypatch.setattr(target=windows, name="run", value=_qemu_process)
    monkeypatch.setattr(target=windows, name="socket", value=FakeSocket)
    monkeypatch.setattr(target=windows, name="sleep", value=_no_sleep)
    monkeypatch.setattr(target=windows, name="kill", value=guest.kill)
    monkeypatch.setattr(target=windows, name="which", value=_locate_tool)
    monkeypatch.setattr(
        target=windows,
        name="download",
        value=_installer_download,
    )
    monkeypatch.setattr(target=windows, name="copy2", value=_placeholder_copy2)
    monkeypatch.setattr(target=Path, name="is_file", value=is_file)


@final
class Constants:
    """Group module-level constants.

    Attributes:
        alive_probes: Grouped module constant.

    """

    alive_probes: Final[int] = 2


def test_build_produces_a_windows_archive(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Run the full build orchestration against host-tool fakes.

    Args:
        tmp_path: Isolated source directory.
        monkeypatch: Pytest monkeypatch fixture.

    """
    iso: Path = tmp_path / "windows.iso"
    iso.write_bytes(data=b"iso")
    fixture: WindowsIsoSource = _source(root=tmp_path)
    source: WindowsIsoSource = WindowsIsoSource(
        iso=iso,
        architecture="arm64",
        image_index=fixture.image_index,
        sha256=windows.digest(path=iso),
        python_installer_url=fixture.python_installer_url,
        language=fixture.language,
    )
    _install_build_fakes(monkeypatch=monkeypatch)
    result: Path = windows.build_windows_iso_image(
        source=source,
        destination=tmp_path / "images",
    )
    check(condition=result.is_file(), reason="archive must be produced")


def test_build_rejects_bad_media_and_tools(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fail builds on missing media, checksums, drivers and tools.

    Args:
        tmp_path: Isolated source directory.
        monkeypatch: Pytest monkeypatch fixture.

    """
    iso: Path = tmp_path / "windows.iso"
    source: WindowsIsoSource = _source(root=tmp_path)
    with pytest.raises(expected_exception=ExportError, match="does not exist"):
        windows.build_windows_iso_image(
            source=source,
            destination=tmp_path / "out",
        )
    iso.write_bytes(data=b"iso")
    bad: WindowsIsoSource = WindowsIsoSource(
        iso=iso,
        architecture="amd64",
        image_index=1,
        sha256="0" * 64,
        python_installer_url=source.python_installer_url,
        language="en-US",
    )
    with pytest.raises(expected_exception=ExportError, match="checksum"):
        windows.build_windows_iso_image(
            source=bad,
            destination=tmp_path / "out",
        )
    driverless: WindowsIsoSource = WindowsIsoSource(
        iso=iso,
        architecture="arm64",
        image_index=3,
        sha256=windows.digest(path=iso),
        python_installer_url=source.python_installer_url,
        language="en-GB",
        driver_iso=tmp_path / "missing.iso",
    )
    with pytest.raises(expected_exception=ExportError, match="driver ISO"):
        windows.build_windows_iso_image(
            source=driverless,
            destination=tmp_path / "out",
        )

    def missing(*, cmd: str, **_options: object) -> None:
        """Report every host tool as absent.

        Args:
            cmd: Executable name being resolved.
            **_options: Ignored lookup options.

        """
        _ = (cmd, _options)

    monkeypatch.setattr(target=windows, name="which", value=missing)
    ready: WindowsIsoSource = WindowsIsoSource(
        iso=iso,
        architecture="arm64",
        image_index=3,
        sha256=windows.digest(path=iso),
        python_installer_url=source.python_installer_url,
        language="en-GB",
    )
    with pytest.raises(expected_exception=ExportError, match="qemu-img"):
        windows.build_windows_iso_image(
            source=ready,
            destination=tmp_path / "out",
        )
