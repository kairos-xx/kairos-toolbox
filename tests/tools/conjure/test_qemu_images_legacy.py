"""Regression tests for Conjure QEMU image-building mechanics."""

from __future__ import annotations

from importlib import import_module
from io import BytesIO, StringIO
from pathlib import Path
from plistlib import dump
from subprocess import CompletedProcess
from typing import TYPE_CHECKING, Final, final
from zipfile import ZipFile

import pytest

from tools.conjure.qemu_cli import export_main
from tools.conjure.qemu_images import (
    Asset,
    BatchArchiveOptions,
    DockerJob,
    DownloadSpec,
    ExportError,
    ExportJob,
    Json,
    RegistrySpec,
    Vm,
    api_json,
    batch,
    build_all,
    config_for_batch,
    detect_identity,
    discover_windows,
    docker_bundle,
    export,
    extract_artifact,
    jsonify,
    launcher,
    qformat,
    refresh,
    registry_batch,
    resolve_registry,
    scalar,
    sha,
    verify_checksum,
)
from tools.conjure.qemu_images import download as download_artifact

from .helpers import check, expect

if TYPE_CHECKING:
    from types import ModuleType
utm: ModuleType = import_module(name="tools_pipelines.conjure.utm_qemu_export")
qi: ModuleType = import_module(name="tools.conjure.qemu_images")
cli: ModuleType = import_module(name="tools.conjure.qemu_cli")


@final
class Constants:
    """Group recovered image-test constants.

    Attributes:
        expected_scalar: Expected scalar conversion value.
        sha256_hex_length: Expected hexadecimal SHA-256 length.
        expected_archives: Number of QEMU architectures in a full build.

    """

    expected_scalar: Final[int] = 3
    sha256_hex_length: Final[int] = 64
    expected_archives: Final[int] = 4


def test_batch_flows(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Exercise direct and registry batch orchestration without downloads.

    Args:
        monkeypatch: Monkeypatch fixture supplied by pytest.
        tmp_path: Temporary directory supplied by pytest.

    """
    source: Path = tmp_path / "source"
    source.mkdir()
    bundle: Path = source / "vm.utm"
    bundle.mkdir()

    def fake_download(**_kwargs: object) -> Path:
        """Return a fixed download path.

        Args:
            **_kwargs: Ignored download arguments.

        Returns:
            The canned artifact path.

        """
        return tmp_path / "download"

    def fake_extract(**_kwargs: object) -> Path:
        """Return the prepared bundle.

        Args:
            **_kwargs: Ignored extraction arguments.

        Returns:
            The canned bundle path.

        """
        return bundle

    def fake_identity(**_kwargs: object) -> tuple[str, str]:
        """Return a fixed guest identity.

        Args:
            **_kwargs: Ignored detection arguments.

        Returns:
            The canned ``(os, arch)`` pair.

        """
        return ("linux", "amd64")

    def fake_export(**_kwargs: object) -> Vm:
        """Return a minimal exported VM description.

        Args:
            **_kwargs: Ignored export arguments.

        Returns:
            The canned VM description.

        """
        return Vm(
            name="x",
            architecture="x86_64",
            machine=None,
            memory_mib=None,
            cpu_cores=None,
            qemu_binary="qemu",
            assets=(),
        )

    def fetch_all(
        *,
        specs: tuple[DownloadSpec, ...],
        directory: Path,
    ) -> dict[str, Path]:
        """Delegate every spec to the canned download double.

        Args:
            specs: Requested artifacts.
            directory: Download cache directory.

        Returns:
            Downloaded artifact path per spec name.

        """
        return {
            x.name: fake_download(spec=x, directory=directory) for x in specs
        }

    monkeypatch.setattr(target=qi, name="_download_all", value=fetch_all)
    monkeypatch.setattr(target=qi, name="download", value=fake_download)
    monkeypatch.setattr(target=qi, name="extract_artifact", value=fake_extract)
    monkeypatch.setattr(target=qi, name="detect_identity", value=fake_identity)
    monkeypatch.setattr(target=qi, name="export", value=fake_export)
    batch(
        specs=(DownloadSpec(name="linux-amd64", url="https://x"),),
        destination=tmp_path / "direct",
        qemu_img=None,
        keep_work=True,
    )

    def fake_resolve(**_kwargs: object) -> tuple[object, None, None]:
        """Return a fixed resolved registry artifact.

        Args:
            **_kwargs: Ignored resolution arguments.

        Returns:
            The canned download spec and empty checksum fields.

        """
        return (
            DownloadSpec(name="windows-amd64", url="https://x"),
            None,
            None,
        )

    monkeypatch.setattr(target=qi, name="resolve_registry", value=fake_resolve)
    registry_batch(
        specs=(
            RegistrySpec(
                registry="r",
                box="b",
                version="1",
                provider="utm",
                architecture="amd64",
                name="windows-amd64",
            ),
        ),
        destination=tmp_path / "registry",
        qemu_img=None,
        keep_work=True,
    )


def test_discover_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise Windows registry discovery.

    Args:
        monkeypatch: Monkeypatch fixture supplied by pytest.

    """
    search: dict[str, Json] = {
        "boxes": [
            {
                "provider_names": ["utm"],
                "architecture_types": ["amd64"],
                "registry_name": "r",
                "box_name": "windows-11",
                "current_version_name": "1",
            },
        ],
    }
    provider: dict[str, Json] = {
        "provider": {"architectures": [{"architecture_type": "amd64"}]},
    }

    def fake_api(url: str) -> dict[str, Json]:
        """Return canned search or provider payloads.

        Args:
            url: Requested endpoint URL.

        Returns:
            The canned response matching the endpoint.

        """
        return search if "/search?" in url else provider

    monkeypatch.setattr(target=qi, name="api_json", value=fake_api)
    spec: RegistrySpec = discover_windows(architecture="amd64")
    expect(actual=spec.box, expected="windows-11")
    expect(actual=spec.architecture, expected="amd64")


def test_network_helpers(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Exercise registry resolution, API JSON, and streaming download.

    Args:
        monkeypatch: Monkeypatch fixture supplied by pytest.
        tmp_path: Temporary directory supplied by pytest.

    """

    class Connection:
        """Minimal HTTPS connection double."""

        def close(self) -> None:
            """Close the fake connection."""

    class Response:
        """Minimal HTTPS response double.

        Attributes:
            status: HTTP status code.
            stream: Body byte stream.

        """

        status: int = 200
        stream: BytesIO

        def __init__(self, data: bytes) -> None:
            self.stream = BytesIO(initial_bytes=data)

        def read(self, amt: int = -1) -> bytes:
            """Read response body bytes.

            Args:
                amt: Maximum number of bytes to return.

            Returns:
                The requested chunk of body bytes.

            """
            return self.stream.read(amt)

    payload: bytes = (
        b'{"url":"https://example.com/a","checksum":"aa","checksum_type":"sha2'
        b'56"}'
    )

    def opener(
        url: str,
        *,
        timeout: int,
        headers: dict[str, str],
    ) -> tuple[Connection, Response]:
        """Return a fake connection and response pair.

        Args:
            url: Requested URL.
            timeout: Request timeout in seconds.
            headers: Request headers.

        Returns:
            The fake connection and its response.

        """
        _ = (url, timeout, headers)
        return Connection(), Response(data=payload)

    monkeypatch.setattr(target=qi, name="http_get", value=opener)
    resolved_download, checksum, kind = resolve_registry(
        spec=RegistrySpec(
            registry="r",
            box="b",
            version="1",
            provider="utm",
            architecture="amd64",
            name="x",
        ),
    )
    check(
        condition=resolved_download.url.startswith("https://"),
        reason="expected truthy",
    )
    expect(actual=checksum, expected="aa")
    expect(actual=kind, expected="sha256")
    api_url: Json = api_json(url="https://example.com")["url"]
    expect(actual=api_url, expected="https://example.com/a")
    short_payload: bytes = b"abc"

    def short_opener(
        url: str,
        *,
        timeout: int,
        headers: dict[str, str],
    ) -> tuple[Connection, Response]:
        """Return a fake pair carrying a short payload.

        Args:
            url: Requested URL.
            timeout: Request timeout in seconds.
            headers: Request headers.

        Returns:
            The fake connection and its response.

        """
        _ = (url, timeout, headers)
        return Connection(), Response(data=short_payload)

    monkeypatch.setattr(target=qi, name="http_get", value=short_opener)
    downloaded: Path = download_artifact(
        spec=DownloadSpec(name="x", url="https://example.com/x"),
        directory=tmp_path,
    )
    expect(actual=downloaded.read_bytes(), expected=b"abc")


def test_export_archive_and_errors(tmp_path: Path) -> None:
    """Exercise archive creation and principal exporter validation errors.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    bundle: Path = tmp_path / "vm.utm"
    bundle.mkdir()
    with (bundle / "config.plist").open(mode="wb") as stream:
        dump(value={"Architecture": "aarch64"}, fp=stream)
    (bundle / "disk.txt").write_text(data="x")
    archive: Path = tmp_path / "vm.tar.xz"
    export(
        job=ExportJob(
            bundle=bundle,
            output=tmp_path / "out",
            archive=archive,
            qemu_img=None,
            compression="zstd",
            keep=False,
        ),
    )
    check(condition=archive.is_file(), reason="expected truthy")
    check(condition=not (tmp_path / "out").exists(), reason="expected false")
    with pytest.raises(expected_exception=ExportError):
        export(
            job=ExportJob(
                bundle=tmp_path / "missing.utm",
                output=tmp_path / "o",
                archive=None,
                qemu_img=None,
                compression="zstd",
                keep=True,
            ),
        )
    bad: Path = tmp_path / "bad.utm"
    bad.mkdir()
    with pytest.raises(expected_exception=ExportError):
        export(
            job=ExportJob(
                bundle=bad,
                output=tmp_path / "o2",
                archive=None,
                qemu_img=None,
                compression="zstd",
                keep=True,
            ),
        )
    unknown: Path = tmp_path / "unknown.bin"
    unknown.write_bytes(data=b"not an archive")
    with pytest.raises(expected_exception=ExportError):
        extract_artifact(path=unknown, destination=tmp_path / "badextract")


def test_build_all(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Exercise the four-platform build matrix and output verification.

    Args:
        monkeypatch: Monkeypatch fixture supplied by pytest.
        tmp_path: Temporary directory supplied by pytest.

    """

    def fake_discover(architecture: str) -> RegistrySpec:
        """Return a canned Windows registry spec.

        Args:
            architecture: Requested architecture name.

        Returns:
            The canned registry spec.

        """
        return RegistrySpec(
            registry="r",
            box=f"w-{architecture}",
            version="1",
            provider="utm",
            architecture=architecture,
            name=f"windows-{architecture}",
        )

    monkeypatch.setattr(
        target=qi,
        name="discover_windows",
        value=fake_discover,
    )

    def fake_registry_batch(
        specs: tuple[RegistrySpec, ...],
        destination: Path,
        qemu_img: str | None,
        *,
        keep_work: bool,
        archive_options: BatchArchiveOptions | None = None,
    ) -> None:
        """Write placeholder archives for every registry spec.

        Args:
            specs: Registry specs being faked.
            destination: Output root receiving fake archives.
            qemu_img: Unused ``qemu-img`` override.
            keep_work: Unused keep flag.
            archive_options: Unused archive and SSH options.

        """
        _ = (qemu_img, keep_work, archive_options)
        archive: Path = destination / "archives"
        archive.mkdir(parents=True, exist_ok=True)
        for spec in specs:
            (archive / f"{spec.name}-qemu.tar.xz").write_bytes(data=b"x")

    monkeypatch.setattr(
        target=qi,
        name="registry_batch",
        value=fake_registry_batch,
    )
    build_all(destination=tmp_path, qemu_img=None, keep_work=False)
    archives: tuple[Path, ...] = tuple(
        (tmp_path / "archives").glob(pattern="*.tar.xz"),
    )
    expect(actual=len(archives), expected=Constants.expected_archives)


def test_identity_and_config_errors(tmp_path: Path) -> None:
    """Exercise identity fallback and duplicate-config validation.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    bundle: Path = tmp_path / "x.utm"
    bundle.mkdir()
    with (bundle / "config.plist").open(mode="wb") as stream:
        dump(value={"Architecture": "mips", "Name": "Linux"}, fp=stream)
    expect(
        actual=detect_identity(bundle=bundle, fallback="ubuntu"),
        expected=("linux", "mips"),
    )
    (bundle / "nested").mkdir()
    (bundle / "nested" / "config.plist").write_bytes(
        data=(bundle / "config.plist").read_bytes(),
    )
    expect(
        actual=config_for_batch(bundle=bundle).name,
        expected="config.plist",
    )


def test_small_exporter_branches(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Exercise scalar, JSON, hashing, launcher, and probe edge branches.

    Args:
        monkeypatch: Monkeypatch fixture supplied by pytest.
        tmp_path: Temporary directory supplied by pytest.

    """
    expect(
        actual=scalar(value=[{"X": 3}], names=frozenset({"x"}), kind=int),
        expected=Constants.expected_scalar,
    )
    expect(
        actual=scalar(value=True, names=frozenset({"x"}), kind=int),
        expected=None,
    )
    expect(
        actual=jsonify(v=[b"a", {"x": 1}]),
        expected=[{"__bytes_hex__": "61"}, {"x": 1}],
    )
    path: Path = tmp_path / "x"
    path.write_bytes(data=b"abc")
    expect(actual=len(sha(path=path)), expected=Constants.sha256_hex_length)
    asset: Asset = Asset(
        source="a",
        output="a.qcow2",
        kind="disk",
        source_bytes=1,
        output_bytes=1,
        sha256="x",
        converted=True,
    )
    check(
        condition="format=qcow2"
        in launcher(
            vm=Vm(
                name="x",
                architecture="x86_64",
                machine="q35",
                memory_mib=512,
                cpu_cores=1,
                qemu_binary="qemu-system-x86_64",
                assets=(asset,),
            ),
        ),
        reason="expected truthy",
    )

    def fail_run(**_kwargs: object) -> CompletedProcess[str]:
        """Simulate a failing ``qemu-img`` invocation.

        Args:
            **_kwargs: Ignored subprocess arguments.

        Returns:
            A completed process with a nonzero exit status.

        """
        return CompletedProcess(args=[], returncode=1, stdout="", stderr="")

    def junk_run(**_kwargs: object) -> CompletedProcess[str]:
        """Simulate a ``qemu-img`` probe returning invalid JSON.

        Args:
            **_kwargs: Ignored subprocess arguments.

        Returns:
            A completed process with malformed output.

        """
        return CompletedProcess(args=[], returncode=0, stdout="bad", stderr="")

    monkeypatch.setattr(target=qi, name="run", value=fail_run)
    expect(actual=qformat(exe="q", path=path), expected=None)
    monkeypatch.setattr(target=qi, name="run", value=junk_run)
    expect(actual=qformat(exe="q", path=path), expected=None)
    verify_checksum(path=path, expected=None, kind=None)
    with pytest.raises(expected_exception=ExportError):
        verify_checksum(path=path, expected="x", kind="not-a-hash")


def test_export_main_local_bundle(tmp_path: Path) -> None:
    """Exercise the local export CLI parser and its validation error path.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    bundle: Path = tmp_path / "local.utm"
    bundle.mkdir()
    with (bundle / "config.plist").open(mode="wb") as stream:
        dump(value={"Architecture": "aarch64"}, fp=stream)
    (bundle / "note.txt").write_text(data="x")
    output: Path = tmp_path / "local-qemu"
    export_main(
        _argv=[
            str(object=bundle),
            "--output",
            str(object=output),
            "--no-archive",
        ],
    )
    check(
        condition=(output / "manifest.json").is_file(),
        reason="expected truthy",
    )
    with pytest.raises(expected_exception=SystemExit):
        export_main(
            _argv=[str(object=tmp_path / "missing.utm"), "--no-archive"],
        )


def test_extract_artifact_rejects_invalid_or_empty(tmp_path: Path) -> None:
    """Exercise unsupported and empty artifact rejection.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    invalid: Path = tmp_path / "invalid.bin"
    invalid.write_bytes(data=b"not an archive")
    with pytest.raises(expected_exception=ExportError, match="Unsupported"):
        extract_artifact(path=invalid, destination=tmp_path / "invalid-out")
    empty: Path = tmp_path / "empty.zip"
    with ZipFile(file=empty, mode="w"):
        pass
    with pytest.raises(
        expected_exception=ExportError,
        match="Expected exactly one",
    ):
        extract_artifact(path=empty, destination=tmp_path / "empty-out")


def test_refresh_upgrade_and_validation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Upgrade legacy metadata and reject invalid export directories.

    Args:
        tmp_path: Temporary workspace.
        monkeypatch: Pytest monkeypatch fixture.

    """
    with pytest.raises(expected_exception=ExportError, match="Not an export"):
        refresh(directory=tmp_path / "missing", ssh_port=2200)
    invalid: Path = tmp_path / "invalid"
    invalid.mkdir()
    (invalid / "manifest.json").write_text(data="[]", encoding="utf-8")
    with pytest.raises(
        expected_exception=ExportError,
        match="Invalid manifest",
    ):
        refresh(directory=invalid, ssh_port=2200)
    bundle: Path = tmp_path / "linux-arm64-qemu"
    bundle.mkdir()
    (bundle / "manifest.json").write_text(
        data=(
            '{"name":"linux-arm64","architecture":"aarch64",'
            '"machine":"virt","memory_mib":true,"cpu_cores":2,'
            '"qemu_binary":"qemu-system-aarch64","ssh_port":2222,'
            '"assets":[null,{"source":"disk.raw",'
            '"output":"disk/base.qcow2","kind":"disk",'
            '"source_bytes":4,"output_bytes":4,"sha256":"abc",'
            '"converted":true}]}'
        ),
        encoding="utf-8",
    )
    observed: list[Vm] = []

    def pass_firmware(
        *,
        vm: Vm,
        out: Path,
        arch: str,
        qemu_img: str | None,
    ) -> Vm:
        """Return the VM without host firmware discovery.

        Args:
            vm: Parsed VM metadata.
            out: Export directory.
            arch: Normalized architecture.
            qemu_img: Optional executable hint.

        Returns:
            Unchanged VM metadata.

        """
        _ = (out, arch, qemu_img)
        return vm

    def pass_secrets(*, vm: Vm, out: Path, job: ExportJob) -> Vm:
        """Return the VM without key or seed generation.

        Args:
            vm: Parsed VM metadata.
            out: Export directory.
            job: Refresh export job.

        Returns:
            Unchanged VM metadata.

        """
        _ = (out, job)
        return vm

    def record_bundle(*, vm: Vm, out: Path) -> None:
        """Record regenerated VM metadata.

        Args:
            vm: Parsed VM metadata.
            out: Export directory.

        """
        _ = out
        observed.append(vm)

    monkeypatch.setattr(
        target=qi,
        name="_bundle_firmware",
        value=pass_firmware,
    )
    monkeypatch.setattr(target=qi, name="_bundle_secrets", value=pass_secrets)
    monkeypatch.setattr(target=qi, name="_write_bundle", value=record_bundle)
    output: StringIO = StringIO()
    monkeypatch.setattr(target=qi, name="stdout", value=output)
    refresh(directory=bundle, ssh_port=2299)
    expect(actual=len(observed), expected=1)
    expect(actual=observed[0].architecture, expected="aarch64")
    expect(actual=observed[0].memory_mib, expected=None)
    expect(actual=observed[0].ssh_port, expected=2222)
    expect(actual=observed[0].assets[0].kind, expected="disk")
    check(condition="refreshed" in output.getvalue(), reason="refresh output")


@pytest.mark.parametrize(
    argnames=("job", "message"),
    argvalues=[
        (
            DockerJob(destination=Path("invalid-arch"), architectures=()),
            "architecture",
        ),
        (
            DockerJob(
                destination=Path("invalid-python"),
                python_version="3.x",
            ),
            "Python version",
        ),
        (
            DockerJob(
                destination=Path("invalid-image"),
                image_name="bad name",
            ),
            "repository name",
        ),
        (DockerJob(destination=Path("invalid-port"), ssh_port=0), "SSH port"),
    ],
)
def test_docker_bundle_validation(job: DockerJob, message: str) -> None:
    """Reject invalid Docker worker build options.

    Args:
        job: Invalid Docker build job.
        message: Expected error fragment.

    """
    with pytest.raises(expected_exception=ExportError, match=message):
        _ = docker_bundle(job=job)


def test_docker_build_context_goes_to_the_sources_directory(
    tmp_path: Path,
) -> None:
    """A configured sources directory receives only the build context.

    Args:
        tmp_path: Temporary workspace.

    """
    destination: Path = tmp_path / "images" / "docker" / "linux"
    sources: Path = tmp_path / "sources" / "docker" / "linux"
    _ = docker_bundle(
        job=DockerJob(destination=destination, sources=sources, dry_run=True),
    )
    for name in ("Dockerfile", "entrypoint.sh", ".dockerignore"):
        check(condition=(sources / name).is_file(), reason=f"{name} missing")
    check(
        condition=not (destination / "docker-context").exists(),
        reason="context must not be written beside the archives",
    )
    check(
        condition=(destination / "run-worker.sh").is_file(),
        reason="launcher stays beside the archives",
    )


def test_docker_bundle_dry_run_and_build(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Generate Docker context and export both architectures.

    Args:
        tmp_path: Temporary workspace.
        monkeypatch: Pytest monkeypatch fixture.

    """
    destination: Path = tmp_path / "dry"
    planned: tuple[Path, ...] = docker_bundle(
        job=DockerJob(destination=destination, dry_run=True),
    )
    expect(
        actual=tuple(path.name for path in planned),
        expected=("linux-amd64-docker.tar", "linux-arm64-docker.tar"),
    )
    check(
        condition=(destination / "docker-context" / "Dockerfile").is_file(),
        reason="Dockerfile missing",
    )
    check(
        condition=bool((destination / "run-worker.sh").stat().st_mode & 0o100),
        reason="launcher is not executable",
    )

    def tool(*, cmd: str) -> str:
        """Resolve the fake Docker executable.

        Args:
            cmd: Executable name.

        Returns:
            Fake executable path.

        """
        return f"/usr/bin/{cmd}"

    def build(*, args: list[str], **_kwargs: object) -> CompletedProcess[str]:
        """Materialize the Buildx output target.

        Args:
            args: Docker argument vector.
            **_kwargs: Ignored subprocess options.

        Returns:
            Successful process result.

        """
        target_text: str = next(
            item.removeprefix("type=docker,dest=")
            for item in args
            if item.startswith("type=docker,dest=")
        )
        Path(target_text).write_bytes(data=b"docker archive")
        return CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(target=qi, name="which", value=tool)
    monkeypatch.setattr(target=qi, name="run", value=build)
    built: tuple[Path, ...] = docker_bundle(
        job=DockerJob(destination=tmp_path / "built"),
    )
    check(
        condition=all(path.is_file() for path in built),
        reason="build output",
    )
    check(
        condition=not tuple((tmp_path / "built").glob(pattern="*.partial")),
        reason="partial archive retained",
    )


def test_docker_bundle_host_and_build_failures(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Report missing Docker, existing archives, and Buildx failure.

    Args:
        tmp_path: Temporary workspace.
        monkeypatch: Pytest monkeypatch fixture.

    """

    def missing_tool(*, cmd: str) -> None:
        """Report the Docker executable as unavailable.

        Args:
            cmd: Requested executable.

        """
        _ = cmd

    monkeypatch.setattr(target=qi, name="which", value=missing_tool)
    with pytest.raises(expected_exception=ExportError, match="required"):
        _ = docker_bundle(
            job=DockerJob(
                destination=tmp_path / "missing-docker",
                architectures=("arm64",),
            ),
        )

    def tool(*, cmd: str) -> str:
        """Resolve the fake Docker executable.

        Args:
            cmd: Executable name.

        Returns:
            Fake executable path.

        """
        return f"/usr/bin/{cmd}"

    destination: Path = tmp_path / "existing"
    destination.mkdir()
    (destination / "linux-arm64-docker.tar").write_bytes(data=b"existing")
    monkeypatch.setattr(target=qi, name="which", value=tool)
    with pytest.raises(expected_exception=ExportError, match="already exists"):
        _ = docker_bundle(
            job=DockerJob(destination=destination, architectures=("arm64",)),
        )

    def failed_build(
        *,
        args: list[str],
        **_kwargs: object,
    ) -> CompletedProcess[str]:
        """Return a failed Buildx result.

        Args:
            args: Docker argument vector.
            **_kwargs: Ignored subprocess options.

        Returns:
            Failed process result.

        """
        return CompletedProcess(
            args=args,
            returncode=9,
            stdout="",
            stderr="build failed",
        )

    monkeypatch.setattr(target=qi, name="run", value=failed_build)
    failed: Path = tmp_path / "failed"
    with pytest.raises(expected_exception=ExportError, match="exit 9"):
        _ = docker_bundle(
            job=DockerJob(destination=failed, architectures=("arm64",)),
        )
    check(
        condition=not (failed / "linux-arm64-docker.tar.partial").exists(),
        reason="failed partial archive retained",
    )


def test_http_redirects_and_request_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Follow HTTPS redirects and reject malformed redirect chains.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """

    @final
    class ResponseDouble:
        """Represent one HTTP response fixture."""

        def __init__(
            self,
            *,
            status: int,
            location: str | None = None,
        ) -> None:
            """Store response status and redirect location.

            Args:
                status: HTTP status code.
                location: Optional redirect target.

            """
            self.status: int = status
            self._location: str | None = location

        def getheader(self, *, name: str) -> str | None:
            """Return the redirect header.

            Args:
                name: Header name.

            Returns:
                Redirect location when requested.

            """
            return self._location if name == "Location" else None

        @staticmethod
        def read(amt: int = -1) -> bytes:
            """Return an empty response body.

            Args:
                amt: Maximum bytes requested.

            Returns:
                Empty bytes.

            """
            _ = amt
            return b""

    responses: list[ResponseDouble] = [
        ResponseDouble(status=302, location="/next"),
        ResponseDouble(status=200),
    ]

    class ConnectionDouble:
        """Provide queued HTTP responses."""

        def __init__(
            self,
            *,
            host: str,
            port: int | None,
            timeout: int,
        ) -> None:
            """Accept connection coordinates.

            Args:
                host: HTTPS host.
                port: Optional HTTPS port.
                timeout: Request timeout.

            """
            _ = (host, port, timeout)

        @staticmethod
        def request(*, method: str, url: str, headers: dict[str, str]) -> None:
            """Accept a request invocation.

            Args:
                method: HTTP method.
                url: Request target.
                headers: Request headers.

            """
            _ = (method, url, headers)

        @staticmethod
        def getresponse() -> ResponseDouble:
            """Return the next response.

            Returns:
                Queued response fixture.

            """
            return responses.pop(0)

        def close(self) -> None:
            """Close the fake connection."""

    monkeypatch.setattr(
        target=qi,
        name="HTTPSConnection",
        value=ConnectionDouble,
    )
    connection, response = qi.http_get(
        url="https://example.com/start",
        timeout=5,
        headers={"Accept": "application/json"},
    )
    expect(actual=response.status, expected=200)
    connection.close()
    with pytest.raises(expected_exception=ExportError, match="non-HTTPS"):
        _ = qi.http_get(url="http://example.com", timeout=5, headers={})
    responses.append(ResponseDouble(status=302))
    with pytest.raises(
        expected_exception=ExportError,
        match="without Location",
    ):
        _ = qi.http_get(url="https://example.com", timeout=5, headers={})
    responses.extend(
        ResponseDouble(status=302, location="/again") for _ in range(8)
    )
    with pytest.raises(expected_exception=ExportError, match="Too many"):
        _ = qi.http_get(url="https://example.com", timeout=5, headers={})

    @final
    class FailedConnection(ConnectionDouble):
        """Raise while issuing an HTTPS request."""

        @staticmethod
        def request(*, method: str, url: str, headers: dict[str, str]) -> None:
            """Raise a network failure.

            Args:
                method: HTTP method.
                url: Request target.
                headers: Request headers.

            Raises:
                OSError: Always.

            """
            _ = (method, url, headers)
            msg: str = "offline"
            raise OSError(msg)

    monkeypatch.setattr(
        target=qi,
        name="HTTPSConnection",
        value=FailedConnection,
    )
    with pytest.raises(expected_exception=ExportError, match="request failed"):
        _ = qi.http_get(url="https://example.com", timeout=5, headers={})


def test_http_json_and_resumed_download_failures(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Validate JSON responses and resumable download status handling.

    Args:
        tmp_path: Temporary workspace.
        monkeypatch: Pytest monkeypatch fixture.

    """

    @final
    class ConnectionDouble:
        """Track connection closure."""

        def close(self) -> None:
            """Close the fake connection."""

    @final
    class ResponseDouble:
        """Stream one canned HTTP body."""

        def __init__(self, *, status: int, data: bytes) -> None:
            """Store response status and payload.

            Args:
                status: HTTP status code.
                data: Response payload.

            """
            self.status: int = status
            self._stream: BytesIO = BytesIO(initial_bytes=data)

        def read(self, amt: int = -1) -> bytes:
            """Read response bytes.

            Args:
                amt: Maximum bytes requested.

            Returns:
                Requested response bytes.

            """
            return self._stream.read(amt)

    response: ResponseDouble = ResponseDouble(status=500, data=b"failure")

    def opener(
        url: str,
        *,
        timeout: int,
        headers: dict[str, str],
    ) -> tuple[ConnectionDouble, ResponseDouble]:
        """Return the current response fixture.

        Args:
            url: Request URL.
            timeout: Request timeout.
            headers: Request headers.

        Returns:
            Fake connection and response.

        """
        _ = (url, timeout, headers)
        return (ConnectionDouble(), response)

    monkeypatch.setattr(target=qi, name="http_get", value=opener)
    with pytest.raises(expected_exception=ExportError, match="HTTP 500"):
        _ = qi.http_json(url="https://example.com", agent="test")
    response = ResponseDouble(status=200, data=b"not-json")
    with pytest.raises(expected_exception=ExportError, match="Request failed"):
        _ = qi.http_json(url="https://example.com", agent="test")
    cache: Path = tmp_path / "cache"
    cache.mkdir()
    partial: Path = cache / "resume.part"
    partial.write_bytes(data=b"first-")
    response = ResponseDouble(status=206, data=b"second")
    downloaded: Path = download_artifact(
        spec=DownloadSpec(name="resume", url="https://example.com/file"),
        directory=cache,
    )
    expect(actual=downloaded.read_bytes(), expected=b"first-second")
    missing_cache: Path = tmp_path / "missing-cache"
    response = ResponseDouble(status=416, data=b"")
    with pytest.raises(expected_exception=ExportError, match="HTTP 416"):
        _ = download_artifact(
            spec=DownloadSpec(name="missing", url="https://example.com/file"),
            directory=missing_cache,
        )
    existing_cache: Path = tmp_path / "existing-cache"
    existing_cache.mkdir()
    (existing_cache / "complete.part").write_bytes(data=b"complete")
    completed: Path = download_artifact(
        spec=DownloadSpec(name="complete", url="https://example.com/file"),
        directory=existing_cache,
    )
    expect(actual=completed.read_bytes(), expected=b"complete")
    response = ResponseDouble(status=403, data=b"")
    with pytest.raises(expected_exception=ExportError, match="HTTP 403"):
        _ = download_artifact(
            spec=DownloadSpec(name="denied", url="https://example.com/file"),
            directory=tmp_path / "denied",
        )
