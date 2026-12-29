"""Container-like QEMU worker runtime contract tests."""

from __future__ import annotations

from json import dumps, loads
from pathlib import Path
from plistlib import dump
from subprocess import CompletedProcess
from tarfile import TarFile
from typing import TYPE_CHECKING, cast
from unittest.mock import patch

import pytest

from tools.conjure import qemu_images, qemu_workers
from tools.conjure.qemu_images import ExportError, ExportJob, Json, export
from tools.conjure.qemu_workers import (
    spawn_qemu,
    state_load,
    worker_alive,
    worker_base,
    worker_stop,
)

from .helpers import check, expect

if TYPE_CHECKING:
    from collections.abc import Callable


def _tool_path(*, cmd: str) -> str:
    """Return a deterministic executable path.

    Args:
        cmd: Executable name.

    Returns:
        Fake absolute executable path.

    """
    return f"/usr/bin/{cmd}"


def _runtime_image(*, images: Path) -> Path:
    """Create one structured prepared image fixture.

    Args:
        images: Images workspace root.

    Returns:
        Prepared bundle root.

    """
    base: Path = (
        images.parent
        / "sources"
        / "workers"
        / "linux"
        / "linux-arm64-qemu"
        / "base"
    )
    for relative, content in (
        ("disk/base.qcow2", b"disk"),
        ("firmware/code.fd", b"code"),
        ("firmware/vars.fd", b"vars"),
        ("cloud-init/seed.iso", b"seed"),
        ("ssh/id_ed25519", b"key"),
    ):
        target: Path = base / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data=content)
    runtime: dict[str, Json] = {
        "schema_version": 1,
        "architecture": "arm64",
        "qemu_binary": "qemu-system-aarch64",
        "machine": None,
        "memory_mib": 4096,
        "cpu_cores": 2,
        "acceleration": "auto",
        "disks": [
            {
                "path": "disk/base.qcow2",
                "format": "qcow2",
                "interface": "virtio",
            },
        ],
        "firmware": {"code": "firmware/code.fd", "vars": "firmware/vars.fd"},
        "cloud_init": {"seed": "cloud-init/seed.iso"},
        "network": {"device": "virtio-net-pci", "ssh_guest_port": 22},
        "ssh": {
            "user": "worker",
            "identity": "ssh/id_ed25519",
            "readiness_command": "true",
            "readiness_timeout_seconds": 10,
        },
        "guest_os": "linux",
    }
    runtime_path: Path = base / "runtime" / "qemu.json"
    runtime_path.parent.mkdir(parents=True)
    runtime_path.write_text(data=dumps(obj=runtime), encoding="utf-8")
    (base / "manifest.json").write_text(
        data=dumps(
            obj={
                "schema_version": 2,
                "name": "linux-arm64",
                "runtime": "runtime/qemu.json",
            },
        ),
        encoding="utf-8",
    )
    return base


def _successful_run(
    calls: list[list[str]],
) -> Callable[..., CompletedProcess[str]]:
    """Build a deterministic subprocess replacement.

    Args:
        calls: Mutable command capture.

    Returns:
        Callable compatible with the subprocess wrapper used by workers.

    """

    def fake_run(
        args: list[str],
        **kwargs: bool | int | None,
    ) -> CompletedProcess[str]:
        """Capture a command and create declared QEMU artifacts.

        Args:
            args: Subprocess argument vector.
            **kwargs: Unused subprocess options.

        Returns:
            Successful completed process.

        """
        _ = kwargs
        calls.append(args)
        if Path(args[0]).name == "qemu-img":
            Path(args[-1]).write_bytes(data=b"overlay")
        if "-pidfile" in args:
            Path(args[args.index("-pidfile") + 1]).write_text(
                data="4242",
                encoding="utf-8",
            )
        return CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    return fake_run


def test_stopped_qemu_pid_is_never_alive() -> None:
    """PID zero must not probe and match the current process group."""
    state: dict[str, Json] = {"backend": "qemu", "pid": 0, "status": "stopped"}
    check(
        condition=not worker_alive(state=state),
        reason="stopped PID zero was treated as alive",
    )


def test_structured_image_spawns_overlay_and_returns_handle(
    tmp_path: Path,
) -> None:
    """A run uses versioned metadata and returns SSH connection state.

    Args:
        tmp_path: Isolated image workspace.

    """
    images: Path = tmp_path / "images"
    _ = _runtime_image(images=images)
    calls: list[list[str]] = []
    with (
        patch.object(
            target=qemu_workers,
            attribute="run",
            new=_successful_run(calls=calls),
        ),
        patch.object(
            target=qemu_workers,
            attribute="which",
            side_effect=_tool_path,
        ),
        patch.object(
            target=qemu_workers,
            attribute="_free_port",
            return_value=2200,
        ),
        patch.object(
            target=qemu_workers,
            attribute="ssh_ready",
            return_value=True,
        ),
        patch.object(
            target=qemu_workers,
            attribute="host_system",
            return_value="Darwin",
        ),
        patch.object(
            target=qemu_workers,
            attribute="host_machine",
            return_value="arm64",
        ),
    ):
        state: dict[str, Json] = spawn_qemu(
            images=images,
            image="linux-arm64",
            name="worker-001",
        )
    expect(actual=state["port"], expected=2200)
    expect(actual=state["user"], expected="worker")
    expect(actual=state["status"], expected="running")
    overlay: Path = Path(cast(typ="str", val=state["overlay"]))
    check(condition=overlay.is_file(), reason="overlay was not created")
    overlay_command: list[str] = calls[0]
    expect(actual=overlay_command[0], expected="/usr/bin/qemu-img")
    check(condition="-F" in overlay_command, reason="backing format missing")
    qemu_command: list[str] = next(
        command for command in calls if "-pidfile" in command
    )
    check(condition="hvf" in qemu_command, reason="expected host acceleration")
    machine_index: int = qemu_command.index("-machine")
    expect(actual=qemu_command[machine_index + 1], expected="virt")
    check(
        condition=str(object=overlay) in " ".join(qemu_command),
        reason="QEMU did not receive the disposable overlay",
    )


def test_stop_preserves_state_and_remove_deletes_runtime(
    tmp_path: Path,
) -> None:
    """Stop is reversible state; remove deletes only disposable files.

    Args:
        tmp_path: Isolated image workspace.

    """
    images: Path = tmp_path / "images"
    base: Path = _runtime_image(images=images)
    instances: Path = base.parent / "instances"
    instances.mkdir(parents=True)
    overlay: Path = instances / "worker-002.qcow2"
    log: Path = instances / "worker-002.log"
    pidfile: Path = instances / "worker-002.pid"
    variables: Path = instances / "worker-002.vars.fd"
    for path in (overlay, log, pidfile, variables):
        path.write_bytes(data=b"runtime")
    state: dict[str, Json] = {
        "backend": "qemu",
        "image": "linux-arm64",
        "container": "",
        "pid": 4242,
        "port": 2200,
        "user": "worker",
        "key": str(object=base / "ssh" / "id_ed25519"),
        "overlay": str(object=overlay),
        "overlays": [str(object=overlay)],
        "log": str(object=log),
        "pidfile": str(object=pidfile),
        "firmware_vars": str(object=variables),
        "guest_os": "linux",
        "status": "running",
    }
    state_path: Path = base.parent / "instances" / "worker-002.json"
    state_path.write_text(data=dumps(obj=state), encoding="utf-8")
    with (
        patch.object(
            target=qemu_workers,
            attribute="run",
            return_value=CompletedProcess(args=[], returncode=0),
        ),
        patch.object(
            target=qemu_workers,
            attribute="worker_alive",
            return_value=True,
        ),
        patch.object(
            target=qemu_workers,
            attribute="_wait_stopped",
            return_value=True,
        ),
    ):
        worker_stop(images=images, name="worker-002", remove=False)
    stopped: dict[str, Json] = state_load(root=base.parent, name="worker-002")
    expect(actual=stopped["status"], expected="stopped")
    check(condition=overlay.is_file(), reason="stop deleted the overlay")
    with patch.object(
        target=qemu_workers,
        attribute="worker_alive",
        return_value=False,
    ):
        worker_stop(images=images, name="worker-002", remove=True)
    check(condition=not overlay.exists(), reason="remove retained overlay")
    with pytest.raises(expected_exception=ExportError, match="Unknown worker"):
        state_load(root=base.parent, name="worker-002")


def test_failed_readiness_cleans_disposable_qemu_files(tmp_path: Path) -> None:
    """A QEMU process that never reaches SSH readiness leaves no worker.

    Args:
        tmp_path: Isolated image workspace.

    """
    images: Path = tmp_path / "images"
    base: Path = _runtime_image(images=images)
    calls: list[list[str]] = []
    with (
        patch.object(
            target=qemu_workers,
            attribute="run",
            new=_successful_run(calls=calls),
        ),
        patch.object(
            target=qemu_workers,
            attribute="which",
            side_effect=_tool_path,
        ),
        patch.object(
            target=qemu_workers,
            attribute="_free_port",
            return_value=2201,
        ),
        patch.object(
            target=qemu_workers,
            attribute="ssh_ready",
            return_value=False,
        ),
        patch.object(target=qemu_workers, attribute="kill"),
        pytest.raises(expected_exception=ExportError, match="SSH banner"),
    ):
        _ = spawn_qemu(images=images, image="linux-arm64", name="worker-003")
    instances: Path = base.parent / "instances"
    check(
        condition=not (instances / "worker-003.qcow2").exists(),
        reason="failed run retained overlay",
    )
    check(
        condition=not (instances / "worker-003.json").exists(),
        reason="failed run retained state",
    )


def test_base_archive_is_extracted_once(tmp_path: Path) -> None:
    """The first run prepares a base; later runs reuse that directory.

    Args:
        tmp_path: Isolated image workspace.

    """
    images: Path = tmp_path / "images"
    archive_directory: Path = images / "qemu" / "linux"
    archive_directory.mkdir(parents=True)
    source: Path = tmp_path / "source" / "linux-arm64-qemu"
    source.mkdir(parents=True)
    (source / "manifest.json").write_text(data="{}", encoding="utf-8")
    archive: Path = archive_directory / "linux-arm64-qemu.tar.xz"
    with TarFile.open(name=archive, mode="w:xz") as writer:
        writer.add(name=source, arcname=source.name)
    first: Path = worker_base(images=images, image="linux-arm64")
    archive.unlink()
    second: Path = worker_base(images=images, image="linux-arm64")
    expect(actual=second, expected=first)
    check(
        condition=(first.parent / "prepared.json").is_file(),
        reason="prepared cache metadata missing",
    )


def test_export_writes_container_image_layout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """New exports carry disk, firmware, cloud-init and runtime metadata.

    Args:
        tmp_path: Isolated export workspace.
        monkeypatch: Pytest fixture for replacing host-dependent operations.

    """
    bundle: Path = tmp_path / "linux-arm64.utm"
    bundle.mkdir()
    with (bundle / "config.plist").open(mode="wb") as stream:
        dump(value={"Architecture": "aarch64"}, fp=stream)
    (bundle / "disk.qcow2").write_bytes(data=b"disk")
    (bundle / "efi_vars.fd").write_bytes(data=b"vars")
    firmware: Path = tmp_path / "firmware.fd"
    firmware.write_bytes(data=b"code")
    public_key: Path = tmp_path / "id_ed25519.pub"
    public_key.write_text(data="ssh-ed25519 test", encoding="utf-8")

    def seed(*, directory: Path, output: Path) -> bool:
        """Create a deterministic seed image.

        Args:
            directory: Cloud-init source directory.
            output: Seed image destination.

        Returns:
            Always ``True``.

        """
        check(
            condition=(directory / "user-data").is_file(),
            reason="cloud-init user-data missing",
        )
        output.write_bytes(data=b"seed")
        return True

    def firmware_lookup(*, arch: str, qemu_img: str | None) -> Path:
        """Return the deterministic firmware fixture.

        Args:
            arch: Requested architecture.
            qemu_img: Optional QEMU executable hint.

        Returns:
            Firmware fixture path.

        """
        _ = (arch, qemu_img)
        return firmware

    monkeypatch.setattr(
        target=qemu_images,
        name="_firmware",
        value=firmware_lookup,
    )
    monkeypatch.setattr(target=qemu_images, name="_seed_iso", value=seed)
    output: Path = tmp_path / "linux-arm64-qemu"
    _ = export(
        job=ExportJob(
            bundle=bundle,
            output=output,
            archive=None,
            qemu_img=None,
            compression="zstd",
            keep=True,
            ssh_key=public_key,
        ),
    )
    for relative in (
        "manifest.json",
        "disk/base.qcow2",
        "firmware/code.fd",
        "firmware/vars.fd",
        "firmware/firmware-config.json",
        "cloud-init/user-data",
        "cloud-init/seed.iso",
        "runtime/qemu.json",
    ):
        check(
            condition=(output / relative).is_file(),
            reason=f"missing exported path: {relative}",
        )
    runtime_value: Json = qemu_images.jsonify(
        v=loads(
            s=(output / "runtime" / "qemu.json").read_text(encoding="utf-8"),
        ),
    )
    check(condition=isinstance(runtime_value, dict), reason="runtime object")
    if isinstance(runtime_value, dict):
        expect(actual=runtime_value["acceleration"], expected="auto")
        expect(
            actual=runtime_value["qemu_binary"],
            expected="qemu-system-aarch64",
        )


@pytest.mark.parametrize(
    argnames=("image", "name"),
    argvalues=[("../escape", "worker"), ("linux-arm64", "../escape")],
)
def test_worker_identifiers_cannot_escape_managed_roots(
    tmp_path: Path,
    image: str,
    name: str,
) -> None:
    """Reject path traversal in image and worker identifiers.

    Args:
        tmp_path: Temporary images workspace.
        image: Candidate image identifier.
        name: Candidate worker identifier.

    """
    with pytest.raises(expected_exception=ExportError, match="Invalid"):
        _ = spawn_qemu(images=tmp_path, image=image, name=name)


def _launched_command(*, images: Path, runtime: dict[str, Json]) -> list[str]:
    """Spawn the fixture image with extra runtime fields and capture QEMU.

    Args:
        images: Images workspace root.
        runtime: Runtime fields merged over the fixture's ``qemu.json``.

    Returns:
        The QEMU argument vector the launch produced.

    """
    base: Path = _runtime_image(images=images)
    runtime_path: Path = base / "runtime" / "qemu.json"
    stored: Json = qemu_images.jsonify(
        v=loads(s=runtime_path.read_text(encoding="utf-8")),
    )
    merged: dict[str, Json] = (
        {**stored, **runtime} if isinstance(stored, dict) else runtime
    )
    runtime_path.write_text(data=dumps(obj=merged), encoding="utf-8")
    calls: list[list[str]] = []
    with (
        patch.object(
            target=qemu_workers,
            attribute="run",
            new=_successful_run(calls=calls),
        ),
        patch.object(
            target=qemu_workers,
            attribute="which",
            side_effect=_tool_path,
        ),
        patch.object(
            target=qemu_workers,
            attribute="_free_port",
            return_value=2200,
        ),
        patch.object(
            target=qemu_workers,
            attribute="ssh_ready",
            return_value=True,
        ),
        patch.object(
            target=qemu_workers,
            attribute="host_system",
            return_value="Darwin",
        ),
        patch.object(
            target=qemu_workers,
            attribute="host_machine",
            return_value="arm64",
        ),
    ):
        _ = spawn_qemu(images=images, image="linux-arm64", name="worker-001")
    return next(command for command in calls if "-pidfile" in command)


def test_runtime_cpu_tcg_options_and_extra_arguments_reach_qemu(
    tmp_path: Path,
) -> None:
    """An image can pick its CPU, tune TCG and add devices of its own.

    Args:
        tmp_path: Isolated image workspace.

    """
    command: list[str] = _launched_command(
        images=tmp_path / "images",
        runtime={
            "acceleration": "tcg",
            "cpu": "Haswell-noTSX,stepping=4",
            "tcg_options": "thread=multi",
            "extra_args": ["-device", "usb-mouse", "-drive", "file={base}/e"],
        },
    )
    expect(
        actual=command[command.index("-accel") + 1],
        expected="tcg,thread=multi",
    )
    expect(
        actual=command[command.index("-cpu") + 1],
        expected="Haswell-noTSX,stepping=4",
    )
    check(condition="usb-mouse" in command, reason="extra device missing")
    check(
        condition=any(
            item.startswith("file=") and item.endswith("/base/e")
            for item in command
        ),
        reason="{base} was not expanded to the extracted image directory",
    )


def test_runtime_without_new_fields_keeps_the_host_defaults(
    tmp_path: Path,
) -> None:
    """Images that omit the optional fields launch exactly as before.

    Args:
        tmp_path: Isolated image workspace.

    """
    command: list[str] = _launched_command(
        images=tmp_path / "images",
        runtime={},
    )
    expect(actual=command[command.index("-accel") + 1], expected="hvf")
    expect(actual=command[command.index("-cpu") + 1], expected="host")


def test_malformed_optional_runtime_fields_are_ignored(tmp_path: Path) -> None:
    """Non-string items and non-list values never crash the launch.

    Args:
        tmp_path: Isolated image workspace.

    """
    command: list[str] = _launched_command(
        images=tmp_path / "images",
        runtime={
            "tcg_options": 7,
            "extra_args": ["-device", 5, None, "usb-kbd"],
        },
    )
    expect(actual=command[command.index("-accel") + 1], expected="hvf")
    check(condition="usb-kbd" in command, reason="valid item was dropped")
    check(condition="5" not in command, reason="non-string item was kept")
