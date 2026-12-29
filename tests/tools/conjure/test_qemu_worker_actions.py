"""Regression tests for native Conjure worker actions."""

from __future__ import annotations

from json import dumps
from pathlib import Path
from subprocess import CompletedProcess
from tarfile import TarFile
from typing import final

import pytest

from tools.conjure import qemu_cli as cli
from tools.conjure import qemu_workers as workers
from tools.conjure.qemu_images import ExportError, Json
from tools.conjure.qemu_snapshot import OperationResult, SnapshotAction
from tools.conjure.qemu_workers import CommandResult

from .helpers import check, expect


def _base(*, images: Path) -> Path:
    """Create one minimal prepared QEMU image.

    Args:
        images: Managed images root.

    Returns:
        Prepared base directory.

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
        ("disk/base.qcow2", b"base"),
        ("cloud-init/seed.iso", b"seed"),
        ("ssh/id_ed25519", b"private"),
        ("ssh/id_ed25519.pub", b"public"),
    ):
        target: Path = base / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data=content)
    runtime: dict[str, Json] = {
        "schema_version": 1,
        "architecture": "arm64",
        "qemu_binary": "qemu-system-aarch64",
        "memory_mib": 512,
        "cpu_cores": 1,
        "acceleration": "tcg",
        "disks": [
            {
                "path": "disk/base.qcow2",
                "format": "qcow2",
                "interface": "virtio",
            },
        ],
        "firmware": {},
        "cloud_init": {"seed": "cloud-init/seed.iso"},
        "network": {"device": "virtio-net-pci", "ssh_guest_port": 22},
        "ssh": {
            "user": "worker",
            "identity": "ssh/id_ed25519",
            "readiness_command": "true",
            "readiness_timeout_seconds": 5,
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
                "assets": [
                    {
                        "output": "disk/base.qcow2",
                        "output_bytes": 0,
                        "sha256": "",
                        "converted": False,
                    },
                ],
            },
        ),
        encoding="utf-8",
    )
    return base


def _state(
    *,
    images: Path,
    name: str,
    backend: str,
    running: bool = True,
) -> Path:
    """Create one managed worker state fixture.

    Args:
        images: Managed images root.
        name: Worker name.
        backend: Worker backend.
        running: Whether state advertises a running worker.

    Returns:
        Managed image directory.

    """
    base: Path = _base(images=images)
    image_dir: Path = base.parent
    instances: Path = image_dir / "instances"
    instances.mkdir(parents=True, exist_ok=True)
    overlay: Path = instances / f"{name}.qcow2"
    overlay.write_bytes(data=b"overlay")
    state: dict[str, Json] = {
        "backend": backend,
        "image": "linux-arm64",
        "container": name if backend == "docker" else "",
        "pid": 4242 if running else 0,
        "port": 2200,
        "user": "worker",
        "key": str(object=base / "ssh" / "id_ed25519"),
        "overlay": str(object=overlay),
        "overlays": [str(object=overlay)],
        "log": str(object=instances / f"{name}.log"),
        "pidfile": str(object=instances / f"{name}.pid"),
        "guest_os": "linux",
        "status": "running" if running else "stopped",
    }
    (instances / f"{name}.json").write_text(
        data=dumps(obj=state),
        encoding="utf-8",
    )
    return image_dir


def _process(
    *,
    args: list[str],
    returncode: int = 0,
    stdout: str = "",
    stderr: str = "",
) -> CompletedProcess[str]:
    """Return a typed subprocess result fixture.

    Args:
        args: Recorded argument vector.
        returncode: Process status.
        stdout: Captured standard output.
        stderr: Captured standard error.

    Returns:
        Completed process fixture.

    """
    return CompletedProcess(
        args=args,
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
    )


def _alive(*, state: dict[str, Json]) -> bool:
    """Return whether fixture state is populated.

    Args:
        state: Worker state fixture.

    Returns:
        Whether state is populated.

    """
    return bool(state)


def _stopped(*, state: dict[str, Json]) -> bool:
    """Return deterministic stopped liveness.

    Args:
        state: Worker state fixture.

    Returns:
        Always ``False``.

    """
    return not bool(state) and bool(state)


def _resolved_tool(*, cmd: str) -> str:
    """Resolve a fake executable path.

    Args:
        cmd: Executable name.

    Returns:
        Fake absolute executable path.

    """
    return f"/usr/bin/{cmd}"


def _no_operation(**_kwargs: object) -> None:
    """Accept and ignore keyword arguments.

    Args:
        **_kwargs: Ignored call arguments.

    """


def _command_success(**_kwargs: object) -> CommandResult:
    """Return a successful command fixture.

    Args:
        **_kwargs: Ignored call arguments.

    Returns:
        Successful command result.

    """
    return CommandResult(
        command=("install-key",),
        return_code=0,
        stdout="",
        stderr="",
    )


def _ready(*, port: int, deadline: float) -> bool:
    """Report deterministic SSH banner readiness.

    Args:
        port: Forwarded SSH port.
        deadline: Readiness deadline.

    Returns:
        Whether both operands are populated.

    """
    return bool(port and deadline)


def _not_ready(*, port: int, deadline: float) -> bool:
    """Report deterministic SSH readiness failure.

    Args:
        port: Forwarded SSH port.
        deadline: Readiness deadline.

    Returns:
        Always ``False``.

    """
    return not bool(port) and bool(deadline)


def _authenticated(
    *,
    state: dict[str, Json],
    command: str,
    deadline: float,
) -> bool:
    """Report deterministic authenticated readiness.

    Args:
        state: Worker state.
        command: Readiness command.
        deadline: Readiness deadline.

    Returns:
        Whether all operands are populated.

    """
    return bool(state and command and deadline)


def _docker_start_success(**_kwargs: object) -> CompletedProcess[str]:
    """Return a successful Docker start result.

    Args:
        **_kwargs: Ignored subprocess options.

    Returns:
        Successful process result.

    """
    return _process(args=["docker", "start"])


def _ssh_failure(**_kwargs: object) -> CompletedProcess[str]:
    """Return a rejected SSH result.

    Args:
        **_kwargs: Ignored subprocess options.

    Returns:
        Failed process result.

    """
    return _process(args=["ssh"], returncode=1, stderr="rejected")


def _conversion_failure(**_kwargs: object) -> CompletedProcess[str]:
    """Return a failed qcow2 conversion result.

    Args:
        **_kwargs: Ignored subprocess options.

    Returns:
        Failed process result.

    """
    return _process(
        args=["qemu-img", "convert"],
        returncode=1,
        stderr="conversion",
    )


def _ignore_kill(pid: int, signal: int) -> None:
    """Accept a simulated process termination.

    Args:
        pid: Process identifier.
        signal: Signal number.

    """
    _ = (pid, signal)


@pytest.mark.parametrize(
    argnames="backend",
    argvalues=[("qemu",), ("docker",)],
)
def test_command_and_transfer_actions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    backend: str,
) -> None:
    """Execute commands and transfer files through both backends.

    Args:
        tmp_path: Temporary workspace.
        monkeypatch: Pytest monkeypatch fixture.
        backend: Backend under test.

    """
    images: Path = tmp_path / "images"
    _ = _state(images=images, name="actions", backend=backend)
    calls: list[list[str]] = []

    def fake_run(
        *,
        args: list[str],
        **_kwargs: object,
    ) -> CompletedProcess[str]:
        """Capture one successful worker operation.

        Args:
            args: Process argument vector.
            **_kwargs: Ignored subprocess options.

        Returns:
            Successful process result.

        """
        calls.append(args)
        return _process(args=args, stdout="result\n")

    monkeypatch.setattr(target=workers, name="run", value=fake_run)
    monkeypatch.setattr(target=workers, name="worker_alive", value=_alive)
    result: CommandResult = workers.worker_command(
        images=images,
        name="actions",
        command="python3 --version",
        check=True,
    )
    expect(actual=result.stdout, expected="result\n")
    source: Path = tmp_path / "upload.txt"
    source.write_text(data="payload", encoding="utf-8")
    workers.worker_upload(
        images=images,
        name="actions",
        source=source,
        destination="worker/upload.txt",
    )
    workers.worker_download(
        images=images,
        name="actions",
        source="worker/result.txt",
        destination=tmp_path / "downloads" / "result.txt",
        recursive=True,
    )
    command_text: str = " ".join(item for call in calls for item in call)
    expected_tool: str = "docker" if backend == "docker" else "scp"
    check(
        condition=expected_tool in command_text,
        reason="missing backend tool",
    )


def test_action_failures_are_explicit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject missing files and failed remote operations.

    Args:
        tmp_path: Temporary workspace.
        monkeypatch: Pytest monkeypatch fixture.

    """
    images: Path = tmp_path / "images"
    _ = _state(images=images, name="failures", backend="qemu")
    with pytest.raises(expected_exception=FileNotFoundError):
        workers.worker_upload(
            images=images,
            name="failures",
            source=tmp_path / "missing",
            destination="worker/missing",
        )

    def failed_run(
        *,
        args: list[str],
        **_kwargs: object,
    ) -> CompletedProcess[str]:
        """Return one failed subprocess result.

        Args:
            args: Process argument vector.
            **_kwargs: Ignored subprocess options.

        Returns:
            Failed process result.

        """
        return _process(args=args, returncode=7, stderr="denied")

    monkeypatch.setattr(target=workers, name="worker_alive", value=_alive)
    monkeypatch.setattr(target=workers, name="run", value=failed_run)
    with pytest.raises(expected_exception=ExportError, match="exit status 7"):
        _ = workers.worker_command(
            images=images,
            name="failures",
            command="false",
            check=True,
        )
    source: Path = tmp_path / "source"
    source.write_text(data="x", encoding="utf-8")
    with pytest.raises(expected_exception=ExportError, match="upload failed"):
        workers.worker_upload(
            images=images,
            name="failures",
            source=source,
            destination="worker/source",
        )
    with pytest.raises(
        expected_exception=ExportError,
        match="download failed",
    ):
        workers.worker_download(
            images=images,
            name="failures",
            source="worker/source",
            destination=tmp_path / "download",
        )


def test_qemu_restart_and_use(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Restart a stopped QEMU overlay and exercise stable worker use.

    Args:
        tmp_path: Temporary workspace.
        monkeypatch: Pytest monkeypatch fixture.

    """
    images: Path = tmp_path / "images"
    image_dir: Path = _state(
        images=images,
        name="restart",
        backend="qemu",
        running=False,
    )

    def fake_run(
        *,
        args: list[str],
        **_kwargs: object,
    ) -> CompletedProcess[str]:
        """Create a requested pidfile and report success.

        Args:
            args: Process argument vector.
            **_kwargs: Ignored subprocess options.

        Returns:
            Successful process result.

        """
        if "-pidfile" in args:
            Path(args[args.index("-pidfile") + 1]).write_text(
                data="5150",
                encoding="utf-8",
            )
        return _process(args=args)

    def ready(*, port: int, deadline: float) -> bool:
        """Report deterministic readiness.

        Args:
            port: Forwarded SSH port.
            deadline: Readiness deadline.

        Returns:
            Whether both operands are populated.

        """
        return bool(port and deadline)

    def authenticated(
        *,
        state: dict[str, Json],
        command: str,
        deadline: float,
    ) -> bool:
        """Report deterministic authenticated readiness.

        Args:
            state: Worker state.
            command: Readiness command.
            deadline: Readiness deadline.

        Returns:
            Whether all operands are populated.

        """
        return bool(state and command and deadline)

    def running(*, state: dict[str, Json]) -> bool:
        """Read liveness from fixture status.

        Args:
            state: Worker state.

        Returns:
            Whether the worker is marked running.

        """
        return state.get("status") == "running"

    monkeypatch.setattr(target=workers, name="run", value=fake_run)
    monkeypatch.setattr(target=workers, name="which", value=_resolved_tool)
    monkeypatch.setattr(target=workers, name="_free_port", value=lambda: 2299)
    monkeypatch.setattr(target=workers, name="ssh_ready", value=ready)
    monkeypatch.setattr(
        target=workers,
        name="_wait_authenticated",
        value=authenticated,
    )
    monkeypatch.setattr(target=workers, name="worker_alive", value=running)
    started: dict[str, Json] = workers.worker_start(
        images=images,
        name="restart",
    )
    expect(actual=started["pid"], expected=5150)
    reused: dict[str, Json] = workers.worker_use(
        images=images,
        image="linux-arm64",
        name="restart",
        backend="qemu",
    )
    expect(actual=reused["status"], expected="running")
    with pytest.raises(expected_exception=ExportError, match="does not match"):
        _ = workers.worker_use(
            images=images,
            image="linux-amd64",
            name="restart",
            backend="qemu",
        )
    check(
        condition=(image_dir / "instances" / "restart.json").is_file(),
        reason="restart did not preserve state",
    )


@final
class SnapshotManagerDouble:
    """Return deterministic successful QEMU snapshot operations."""

    def __init__(self, *, image: Path) -> None:
        """Store the managed image.

        Args:
            image: Overlay under test.

        """
        self._image: Path = image

    def create(self, *, name: str, replace: bool) -> OperationResult:
        """Return one successful create result.

        Args:
            name: Snapshot label.
            replace: Replacement policy.

        Returns:
            Successful operation result.

        """
        _ = replace
        return OperationResult(
            action=SnapshotAction.create,
            snapshot=name,
            image=self._image,
            command=("qemu-img", "snapshot", "-c", name),
            changed=True,
            dry_run=False,
        )

    def revert(self, *, name: str) -> OperationResult:
        """Return one successful revert result.

        Args:
            name: Snapshot label.

        Returns:
            Successful operation result.

        """
        return OperationResult(
            action=SnapshotAction.revert,
            snapshot=name,
            image=self._image,
            command=("qemu-img", "snapshot", "-a", name),
            changed=True,
            dry_run=False,
        )


def test_snapshot_and_restore_backends(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Create and restore native QEMU and Docker snapshots.

    Args:
        tmp_path: Temporary workspace.
        monkeypatch: Pytest monkeypatch fixture.

    """
    qemu_images: Path = tmp_path / "qemu" / "images"
    _ = _state(
        images=qemu_images,
        name="qemu-snapshot",
        backend="qemu",
        running=False,
    )
    monkeypatch.setattr(
        target=workers,
        name="QemuSnapshotManager",
        value=SnapshotManagerDouble,
    )
    monkeypatch.setattr(target=workers, name="worker_alive", value=_stopped)
    qemu_snapshot: dict[str, Json] = workers.worker_snapshot(
        images=qemu_images,
        name="qemu-snapshot",
        snapshot="baseline",
    )
    expect(actual=qemu_snapshot["backend"], expected="qemu")
    restored_qemu: dict[str, Json] = workers.worker_restore(
        images=qemu_images,
        name="qemu-snapshot",
        snapshot="baseline",
    )
    expect(actual=restored_qemu["status"], expected="stopped")
    docker_images: Path = tmp_path / "docker" / "images"
    _ = _state(images=docker_images, name="docker-snapshot", backend="docker")

    def docker_run(
        *,
        args: list[str],
        **_kwargs: object,
    ) -> CompletedProcess[str]:
        """Simulate Docker snapshot and restoration commands.

        Args:
            args: Docker argument vector.
            **_kwargs: Ignored subprocess options.

        Returns:
            Successful process result.

        """
        if args[:2] == ["docker", "save"]:
            Path(args[args.index("-o") + 1]).write_bytes(data=b"archive")
        return _process(args=args)

    def ready(*, port: int, deadline: float) -> bool:
        """Report Docker readiness.

        Args:
            port: Forwarded SSH port.
            deadline: Readiness deadline.

        Returns:
            Whether both operands are populated.

        """
        return bool(port and deadline)

    def authenticated(
        *,
        state: dict[str, Json],
        command: str,
        deadline: float,
    ) -> bool:
        """Report authenticated Docker readiness.

        Args:
            state: Worker state.
            command: Readiness command.
            deadline: Readiness deadline.

        Returns:
            Whether every operand is populated.

        """
        return bool(state and command and deadline)

    monkeypatch.setattr(target=workers, name="run", value=docker_run)
    monkeypatch.setattr(target=workers, name="worker_alive", value=_alive)
    monkeypatch.setattr(target=workers, name="_free_port", value=lambda: 2300)
    monkeypatch.setattr(target=workers, name="ssh_ready", value=ready)
    monkeypatch.setattr(
        target=workers,
        name="_wait_authenticated",
        value=authenticated,
    )
    docker_snapshot: dict[str, Json] = workers.worker_snapshot(
        images=docker_images,
        name="docker-snapshot",
        snapshot="baseline",
    )
    expect(actual=docker_snapshot["backend"], expected="docker")
    restored_docker: dict[str, Json] = workers.worker_restore(
        images=docker_images,
        name="docker-snapshot",
        snapshot="baseline",
    )
    expect(actual=restored_docker["status"], expected="running")


def test_rekey_and_seal_qemu_worker(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rotate a guest identity and seal its overlay into an archive.

    Args:
        tmp_path: Temporary workspace.
        monkeypatch: Pytest monkeypatch fixture.

    """
    images: Path = tmp_path / "images"
    image_dir: Path = _state(
        images=images,
        name="seal",
        backend="qemu",
        running=False,
    )
    public_key: Path = tmp_path / "replacement.pub"
    private_key: Path = tmp_path / "replacement"
    public_key.write_text(data="ssh-ed25519 replacement", encoding="utf-8")
    private_key.write_text(data="private", encoding="utf-8")
    monkeypatch.setattr(
        target=workers,
        name="worker_upload",
        value=_no_operation,
    )
    monkeypatch.setattr(
        target=workers,
        name="worker_command",
        value=_command_success,
    )

    def fake_run(
        *,
        args: list[str],
        **_kwargs: object,
    ) -> CompletedProcess[str]:
        """Verify identities and materialize converted qcow2 disks.

        Args:
            args: Process argument vector.
            **_kwargs: Ignored subprocess options.

        Returns:
            Successful process result.

        """
        if len(args) > 1 and args[1] == "convert":
            Path(args[-1]).write_bytes(data=b"committed")
        return _process(args=args)

    monkeypatch.setattr(target=workers, name="run", value=fake_run)
    workers.worker_rekey(
        images=images,
        name="seal",
        public_key=public_key,
        private_key=private_key,
    )
    monkeypatch.setattr(target=workers, name="worker_alive", value=_stopped)
    monkeypatch.setattr(target=workers, name="which", value=_resolved_tool)
    monkeypatch.setattr(target=workers, name="refresh", value=_no_operation)
    archive: Path = workers.worker_seal(images=images, name="seal")
    check(condition=archive.is_file(), reason="sealed archive missing")
    check(
        condition=(image_dir / "base" / "disk" / "base.qcow2").read_bytes()
        == b"committed",
        reason="base disk was not committed",
    )
    check(
        condition=not (image_dir / "instances" / "seal.json").exists(),
        reason="sealed worker state was retained",
    )


@pytest.mark.parametrize("legacy", [False, True])
def test_seal_upgrades_only_legacy_bundles(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    legacy: bool,
) -> None:
    """Natively built bundles seal without the UTM-era metadata upgrade.

    Args:
        tmp_path: Temporary workspace.
        monkeypatch: Pytest monkeypatch fixture.
        legacy: Whether the bundle came from a UTM export.

    """
    images: Path = tmp_path / "images"
    image_dir: Path = _state(
        images=images,
        name="seal",
        backend="qemu",
        running=False,
    )
    if legacy:
        (image_dir / "base" / "original-config.json").write_text(
            data="{}",
            encoding="utf-8",
        )
    refreshed: list[Path] = []

    def fake_refresh(*, directory: Path, **_kwargs: object) -> None:
        """Record upgraded bundle directories.

        Args:
            directory: Bundle being upgraded.
            **_kwargs: Ignored upgrade options.

        """
        refreshed.append(directory)

    def fake_run(
        *,
        args: list[str],
        **_kwargs: object,
    ) -> CompletedProcess[str]:
        """Materialize converted qcow2 disks.

        Args:
            args: Process argument vector.
            **_kwargs: Ignored subprocess options.

        Returns:
            Successful process result.

        """
        if len(args) > 1 and args[1] == "convert":
            Path(args[-1]).write_bytes(data=b"committed")
        return _process(args=args)

    monkeypatch.setattr(target=workers, name="run", value=fake_run)
    monkeypatch.setattr(target=workers, name="worker_alive", value=_stopped)
    monkeypatch.setattr(target=workers, name="which", value=_resolved_tool)
    monkeypatch.setattr(target=workers, name="refresh", value=fake_refresh)
    archive: Path = workers.worker_seal(images=images, name="seal")
    check(condition=archive.is_file(), reason="sealed archive missing")
    expect(actual=refreshed, expected=[image_dir / "base"] if legacy else [])


def test_overlay_validation_rejects_unsafe_state(tmp_path: Path) -> None:
    """Reject absent, escaped, and missing QEMU overlays.

    Args:
        tmp_path: Temporary workspace.

    """
    images: Path = tmp_path / "images"
    image_dir: Path = _state(
        images=images,
        name="overlay-errors",
        backend="qemu",
        running=False,
    )
    state_path: Path = image_dir / "instances" / "overlay-errors.json"
    state: dict[str, Json] = workers.state_load(
        root=image_dir,
        name="overlay-errors",
    )
    state.pop("overlay")
    state.pop("overlays")
    state_path.write_text(data=dumps(obj=state), encoding="utf-8")
    with pytest.raises(expected_exception=ExportError, match="no QEMU"):
        _ = workers.worker_restore(
            images=images,
            name="overlay-errors",
            snapshot="baseline",
        )
    escaped: Path = tmp_path / "escaped.qcow2"
    escaped.write_bytes(data=b"disk")
    state["overlays"] = [str(object=escaped)]
    state_path.write_text(data=dumps(obj=state), encoding="utf-8")
    with pytest.raises(expected_exception=ExportError, match="Unsafe"):
        _ = workers.worker_restore(
            images=images,
            name="overlay-errors",
            snapshot="baseline",
        )
    state["overlays"] = [str(object=image_dir / "instances" / "missing.qcow2")]
    state_path.write_text(data=dumps(obj=state), encoding="utf-8")
    with pytest.raises(expected_exception=ExportError, match="missing"):
        _ = workers.worker_restore(
            images=images,
            name="overlay-errors",
            snapshot="baseline",
        )


def test_docker_start_and_use_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Restart Docker workers and create missing stable workers.

    Args:
        tmp_path: Temporary workspace.
        monkeypatch: Pytest monkeypatch fixture.

    """
    images: Path = tmp_path / "images"
    _ = _state(
        images=images,
        name="docker-start",
        backend="docker",
        running=False,
    )
    monkeypatch.setattr(target=workers, name="worker_alive", value=_stopped)
    monkeypatch.setattr(
        target=workers,
        name="run",
        value=_docker_start_success,
    )
    monkeypatch.setattr(target=workers, name="ssh_ready", value=_ready)
    monkeypatch.setattr(
        target=workers,
        name="_wait_authenticated",
        value=_authenticated,
    )
    started: dict[str, Json] = workers.worker_start(
        images=images,
        name="docker-start",
    )
    expect(actual=started["status"], expected="running")

    def created(**_kwargs: object) -> dict[str, Json]:
        """Return one newly created worker state.

        Args:
            **_kwargs: Ignored worker arguments.

        Returns:
            New worker fixture.

        """
        return {"backend": "docker", "status": "running"}

    monkeypatch.setattr(target=workers, name="worker_run", value=created)
    result: dict[str, Json] = workers.worker_use(
        images=images,
        image="linux-arm64",
        name="new-worker",
        backend="docker",
    )
    expect(actual=result["status"], expected="running")


def test_docker_snapshot_and_restore_failures(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Report failed Docker snapshot and restore stages precisely.

    Args:
        tmp_path: Temporary workspace.
        monkeypatch: Pytest monkeypatch fixture.

    """
    images: Path = tmp_path / "images"
    image_dir: Path = _state(
        images=images,
        name="docker-errors",
        backend="docker",
    )
    state: dict[str, Json] = workers.state_load(
        root=image_dir,
        name="docker-errors",
    )
    monkeypatch.setattr(target=workers, name="worker_alive", value=_alive)

    def commit_failure(
        *,
        args: list[str],
        **_kwargs: object,
    ) -> CompletedProcess[str]:
        """Fail Docker commit.

        Args:
            args: Docker arguments.
            **_kwargs: Ignored subprocess options.

        Returns:
            Failed process result.

        """
        return _process(args=args, returncode=1, stderr="commit")

    monkeypatch.setattr(target=workers, name="run", value=commit_failure)
    with pytest.raises(
        expected_exception=ExportError,
        match="snapshot failed",
    ):
        _ = workers.worker_snapshot(
            images=images,
            name="docker-errors",
            snapshot="broken",
        )
    with pytest.raises(expected_exception=ExportError, match="Unknown Docker"):
        _ = workers.worker_restore(
            images=images,
            name="docker-errors",
            snapshot="missing",
        )
    state["snapshots"] = {"invalid": {}}
    state_path: Path = image_dir / "instances" / "docker-errors.json"
    state_path.write_text(data=dumps(obj=state), encoding="utf-8")
    with pytest.raises(expected_exception=ExportError, match="Invalid Docker"):
        _ = workers.worker_restore(
            images=images,
            name="docker-errors",
            snapshot="invalid",
        )
    state["snapshots"] = {
        "absent": {"tag": "snapshot:absent", "archive": "not-present.tar"},
    }
    state_path.write_text(data=dumps(obj=state), encoding="utf-8")
    with pytest.raises(
        expected_exception=ExportError,
        match="archive is missing",
    ):
        _ = workers.worker_restore(
            images=images,
            name="docker-errors",
            snapshot="absent",
        )
    archive: Path = tmp_path / "snapshot.tar"
    archive.write_bytes(data=b"archive")
    state["snapshots"] = {
        "load": {"tag": "snapshot:load", "archive": str(object=archive)},
    }
    state_path.write_text(data=dumps(obj=state), encoding="utf-8")

    def load_failure(
        *,
        args: list[str],
        **_kwargs: object,
    ) -> CompletedProcess[str]:
        """Fail image inspection and loading.

        Args:
            args: Docker arguments.
            **_kwargs: Ignored subprocess options.

        Returns:
            Failed process result.

        """
        code: int = 1 if "inspect" in args or "load" in args else 0
        return _process(args=args, returncode=code, stderr="load")

    monkeypatch.setattr(target=workers, name="run", value=load_failure)
    with pytest.raises(expected_exception=ExportError, match="load failed"):
        _ = workers.worker_restore(
            images=images,
            name="docker-errors",
            snapshot="load",
        )


def test_rekey_and_seal_failures(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject invalid rekey inputs and failed image sealing.

    Args:
        tmp_path: Temporary workspace.
        monkeypatch: Pytest monkeypatch fixture.

    """
    images: Path = tmp_path / "images"
    image_dir: Path = _state(
        images=images,
        name="qemu-errors",
        backend="qemu",
        running=False,
    )
    with pytest.raises(expected_exception=ExportError, match="Both public"):
        workers.worker_rekey(
            images=images,
            name="qemu-errors",
            public_key=tmp_path / "missing.pub",
            private_key=tmp_path / "missing",
        )
    public_key: Path = tmp_path / "new.pub"
    private_key: Path = tmp_path / "new"
    public_key.write_text(data="public", encoding="utf-8")
    private_key.write_text(data="private", encoding="utf-8")
    state: dict[str, Json] = workers.state_load(
        root=image_dir,
        name="qemu-errors",
    )
    state["guest_os"] = "windows"
    state_path: Path = image_dir / "instances" / "qemu-errors.json"
    state_path.write_text(data=dumps(obj=state), encoding="utf-8")
    with pytest.raises(expected_exception=ExportError, match="supports Linux"):
        workers.worker_rekey(
            images=images,
            name="qemu-errors",
            public_key=public_key,
            private_key=private_key,
        )
    state["guest_os"] = "linux"
    state_path.write_text(data=dumps(obj=state), encoding="utf-8")
    monkeypatch.setattr(
        target=workers,
        name="worker_upload",
        value=_no_operation,
    )
    monkeypatch.setattr(
        target=workers,
        name="worker_command",
        value=_command_success,
    )
    monkeypatch.setattr(target=workers, name="run", value=_ssh_failure)
    with pytest.raises(
        expected_exception=ExportError,
        match="verification failed",
    ):
        workers.worker_rekey(
            images=images,
            name="qemu-errors",
            public_key=public_key,
            private_key=private_key,
        )
    monkeypatch.setattr(target=workers, name="worker_alive", value=_stopped)
    monkeypatch.setattr(target=workers, name="which", value=_resolved_tool)
    monkeypatch.setattr(target=workers, name="run", value=_conversion_failure)
    with pytest.raises(
        expected_exception=ExportError,
        match="conversion failed",
    ):
        _ = workers.worker_seal(images=images, name="qemu-errors")


def test_qemu_restart_failure_stages(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Report invalid overlays, identities, binaries, and readiness.

    Args:
        tmp_path: Temporary workspace.
        monkeypatch: Pytest monkeypatch fixture.

    """
    images: Path = tmp_path / "images"
    image_dir: Path = _state(
        images=images,
        name="restart-errors",
        backend="qemu",
        running=False,
    )
    state_path: Path = image_dir / "instances" / "restart-errors.json"
    state: dict[str, Json] = workers.state_load(
        root=image_dir,
        name="restart-errors",
    )
    original_overlays: Json | None = state.get("overlays")
    overlay_values: list[Json] = (
        original_overlays if isinstance(original_overlays, list) else []
    )
    second: Path = image_dir / "instances" / "second.qcow2"
    second.write_bytes(data=b"overlay")
    state["overlays"] = [*overlay_values, str(object=second)]
    state_path.write_text(data=dumps(obj=state), encoding="utf-8")
    monkeypatch.setattr(target=workers, name="worker_alive", value=_stopped)
    with pytest.raises(expected_exception=ExportError, match="count"):
        _ = workers.worker_start(images=images, name="restart-errors")
    state["overlays"] = original_overlays
    state["key"] = str(object=tmp_path / "missing-key")
    state_path.write_text(data=dumps(obj=state), encoding="utf-8")
    with pytest.raises(
        expected_exception=ExportError,
        match="identity is missing",
    ):
        _ = workers.worker_start(images=images, name="restart-errors")
    state["key"] = str(object=image_dir / "base" / "ssh" / "id_ed25519")
    state_path.write_text(data=dumps(obj=state), encoding="utf-8")

    def missing_tool(*, cmd: str) -> None:
        """Report a missing executable.

        Args:
            cmd: Requested executable.

        """
        _ = cmd

    monkeypatch.setattr(target=workers, name="which", value=missing_tool)
    monkeypatch.setattr(target=workers, name="_free_port", value=lambda: 2310)
    with pytest.raises(
        expected_exception=ExportError,
        match="binary not found",
    ):
        _ = workers.worker_start(images=images, name="restart-errors")

    def launch_failure(
        *,
        args: list[str],
        **_kwargs: object,
    ) -> CompletedProcess[str]:
        """Return a failed QEMU launch.

        Args:
            args: QEMU arguments.
            **_kwargs: Ignored subprocess options.

        Returns:
            Failed process result.

        """
        return _process(args=args, returncode=1, stderr="launch")

    monkeypatch.setattr(target=workers, name="which", value=_resolved_tool)
    monkeypatch.setattr(target=workers, name="run", value=launch_failure)
    with pytest.raises(expected_exception=ExportError, match="restart failed"):
        _ = workers.worker_start(images=images, name="restart-errors")

    def launch_without_readiness(
        *,
        args: list[str],
        **_kwargs: object,
    ) -> CompletedProcess[str]:
        """Create a pidfile for a guest that never becomes ready.

        Args:
            args: QEMU arguments.
            **_kwargs: Ignored subprocess options.

        Returns:
            Successful launch result.

        """
        if "-pidfile" in args:
            Path(args[args.index("-pidfile") + 1]).write_text(
                data="6161",
                encoding="utf-8",
            )
        return _process(args=args)

    def never_ready(*, port: int, deadline: float) -> bool:
        """Reject SSH readiness.

        Args:
            port: Forwarded SSH port.
            deadline: Readiness deadline.

        Returns:
            Always ``False``.

        """
        return not bool(port) and bool(deadline)

    monkeypatch.setattr(
        target=workers,
        name="run",
        value=launch_without_readiness,
    )
    monkeypatch.setattr(target=workers, name="ssh_ready", value=never_ready)
    monkeypatch.setattr(target=workers, name="kill", value=_ignore_kill)
    with pytest.raises(expected_exception=ExportError, match="banner"):
        _ = workers.worker_start(images=images, name="restart-errors")


def test_worker_logs_backends_and_path_safety(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Render Docker and QEMU logs while rejecting escaped log paths.

    Args:
        tmp_path: Temporary workspace.
        monkeypatch: Pytest monkeypatch fixture.

    """
    images: Path = tmp_path / "images"
    image_dir: Path = _state(
        images=images,
        name="logs",
        backend="qemu",
        running=False,
    )
    state_path: Path = image_dir / "instances" / "logs.json"
    state: dict[str, Json] = workers.state_load(root=image_dir, name="logs")
    log: Path = image_dir / "instances" / "logs.log"
    log.write_text(data="serial output\n", encoding="utf-8")
    state["log"] = str(object=log)
    state_path.write_text(data=dumps(obj=state), encoding="utf-8")
    workers.worker_logs(images=images, name="logs")
    state["log"] = str(object=tmp_path / "escaped.log")
    state_path.write_text(data=dumps(obj=state), encoding="utf-8")
    with pytest.raises(expected_exception=ExportError, match="Unsafe"):
        workers.worker_logs(images=images, name="logs")
    state["backend"] = "docker"
    state_path.write_text(data=dumps(obj=state), encoding="utf-8")
    calls: list[list[str]] = []

    def docker_logs(
        *,
        args: list[str],
        **_kwargs: object,
    ) -> CompletedProcess[str]:
        """Capture a Docker logs invocation.

        Args:
            args: Docker arguments.
            **_kwargs: Ignored subprocess options.

        Returns:
            Successful process result.

        """
        calls.append(args)
        return _process(args=args)

    monkeypatch.setattr(target=workers, name="run", value=docker_logs)
    workers.worker_logs(images=images, name="logs")
    check(condition=["docker", "logs", "logs"] in calls, reason="Docker logs")


def test_docker_worker_generates_default_identity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Generate the shared key before starting a Docker worker.

    Args:
        tmp_path: Temporary workspace.
        monkeypatch: Pytest monkeypatch fixture.

    """
    images: Path = tmp_path / "images"
    archives: Path = images / "docker" / "linux"
    archives.mkdir(parents=True)
    (archives / "linux-arm64-docker.tar").write_bytes(data=b"archive")

    def docker_run(
        *,
        args: list[str],
        **_kwargs: object,
    ) -> CompletedProcess[str]:
        """Generate key files and simulate Docker commands.

        Args:
            args: Process argument vector.
            **_kwargs: Ignored subprocess options.

        Returns:
            Successful process result.

        """
        if args[0] == "ssh-keygen":
            identity: Path = Path(args[args.index("-f") + 1])
            identity.write_text(data="private", encoding="utf-8")
            identity.with_suffix(suffix=".pub").write_text(
                data="public",
                encoding="utf-8",
            )
        return _process(args=args, stdout="container-id\n")

    monkeypatch.setattr(target=workers, name="run", value=docker_run)
    monkeypatch.setattr(target=workers, name="_free_port", value=lambda: 2320)
    monkeypatch.setattr(target=workers, name="ssh_ready", value=_ready)
    monkeypatch.setattr(
        target=workers,
        name="_wait_authenticated",
        value=_authenticated,
    )
    state: dict[str, Json] = workers.worker_run(
        images=images,
        image="linux-arm64",
        name="docker-key",
        backend="docker",
    )
    expect(actual=state["status"], expected="running")
    check(
        condition=(images.parent / "keys" / "id_ed25519.pub").is_file(),
        reason="default public key missing",
    )


def test_stopped_actions_and_docker_restart_failures(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject stopped actions and failed Docker restart stages.

    Args:
        tmp_path: Temporary workspace.
        monkeypatch: Pytest monkeypatch fixture.

    """
    images: Path = tmp_path / "images"
    _ = _state(images=images, name="stopped", backend="docker", running=False)
    monkeypatch.setattr(target=workers, name="worker_alive", value=_stopped)
    with pytest.raises(expected_exception=ExportError, match="not running"):
        _ = workers.worker_command(
            images=images,
            name="stopped",
            command="true",
        )
    source: Path = tmp_path / "source"
    source.write_text(data="x", encoding="utf-8")
    with pytest.raises(expected_exception=ExportError, match="not running"):
        workers.worker_upload(
            images=images,
            name="stopped",
            source=source,
            destination="worker/source",
        )
    with pytest.raises(expected_exception=ExportError, match="not running"):
        workers.worker_download(
            images=images,
            name="stopped",
            source="worker/source",
            destination=tmp_path / "download",
        )

    def start_failure(
        *,
        args: list[str],
        **_kwargs: object,
    ) -> CompletedProcess[str]:
        """Return a failed Docker start.

        Args:
            args: Docker arguments.
            **_kwargs: Ignored subprocess options.

        Returns:
            Failed process result.

        """
        return _process(args=args, returncode=1, stderr="start")

    monkeypatch.setattr(target=workers, name="run", value=start_failure)
    with pytest.raises(
        expected_exception=ExportError,
        match="failed to start",
    ):
        _ = workers.worker_start(images=images, name="stopped")
    monkeypatch.setattr(
        target=workers,
        name="run",
        value=_docker_start_success,
    )
    monkeypatch.setattr(target=workers, name="ssh_ready", value=_not_ready)
    with pytest.raises(
        expected_exception=ExportError,
        match="did not become ready",
    ):
        _ = workers.worker_start(images=images, name="stopped")


def test_cli_dispatches_native_worker_actions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Dispatch every new worker action through the public CLI.

    Args:
        tmp_path: Temporary workspace.
        monkeypatch: Pytest monkeypatch fixture.

    """
    calls: list[str] = []

    def state_result(**kwargs: object) -> dict[str, Json]:
        """Record one state-returning action.

        Args:
            **kwargs: Dispatched action arguments.

        Returns:
            Minimal worker state.

        """
        calls.append(str(object=kwargs.get("name")))
        return {"status": "running"}

    def command_result(**kwargs: object) -> CommandResult:
        """Record one captured command action.

        Args:
            **kwargs: Dispatched command arguments.

        Returns:
            Successful command result.

        """
        calls.append(str(object=kwargs.get("name")))
        return CommandResult(
            command=(str(object=kwargs.get("command")),),
            return_code=0,
            stdout="ok\n",
            stderr="",
        )

    def snapshot_result(**kwargs: object) -> dict[str, Json]:
        """Record one snapshot action.

        Args:
            **kwargs: Dispatched snapshot arguments.

        Returns:
            Minimal snapshot metadata.

        """
        calls.append(str(object=kwargs.get("name")))
        return {"backend": "qemu", "name": "baseline"}

    def no_result(**kwargs: object) -> None:
        """Record one action without a return value.

        Args:
            **kwargs: Dispatched action arguments.

        """
        calls.append(str(object=kwargs.get("name")))

    def archive_result(**kwargs: object) -> Path:
        """Record sealing and return an archive path.

        Args:
            **kwargs: Dispatched seal arguments.

        Returns:
            Fake archive path.

        """
        calls.append(str(object=kwargs.get("name")))
        return tmp_path / "sealed.tar.xz"

    for name, value in (
        ("worker_start", state_result),
        ("worker_use", state_result),
        ("worker_command", command_result),
        ("worker_upload", no_result),
        ("worker_download", no_result),
        ("worker_snapshot", snapshot_result),
        ("worker_restore", state_result),
        ("worker_rekey", no_result),
        ("worker_seal", archive_result),
    ):
        monkeypatch.setattr(target=cli, name=name, value=value)
    output: str = str(object=tmp_path / "images")
    public_key: str = str(object=tmp_path / "id.pub")
    private_key: str = str(object=tmp_path / "id")
    invocations: list[list[str]] = [
        ["start", "worker", "-o", output],
        ["use", "linux-arm64", "--name", "worker", "-o", output],
        ["exec", "worker", "echo ok", "--json", "-o", output],
        ["upload", "worker", "source", "guest/source", "-o", output],
        ["download", "worker", "guest/result", "result", "-o", output],
        ["snapshot", "worker", "baseline", "--replace", "-o", output],
        ["restore", "worker", "baseline", "-o", output],
        [
            "rekey",
            "worker",
            "--public-key",
            public_key,
            "--private-key",
            private_key,
            "-o",
            output,
        ],
        ["seal", "worker", "-o", output],
    ]
    for arguments in invocations:
        with pytest.raises(expected_exception=SystemExit) as raised:
            cli.main(arguments=arguments, default_images=tmp_path)
        expect(actual=raised.value.code, expected=0)
    expect(actual=len(calls), expected=len(invocations))


def test_cli_refreshes_directories_and_archives(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Dispatch refresh over an export directory and compressed archive.

    Args:
        tmp_path: Temporary workspace.
        monkeypatch: Pytest monkeypatch fixture.

    """
    refreshed: list[Path] = []

    def record_refresh(**kwargs: object) -> None:
        """Record one refresh target.

        Args:
            **kwargs: Refresh arguments.

        """
        directory: object | None = kwargs.get("directory")
        if isinstance(directory, Path):
            refreshed.append(directory)

    monkeypatch.setattr(target=cli, name="refresh", value=record_refresh)
    bundle: Path = tmp_path / "direct-qemu"
    bundle.mkdir()
    (bundle / "manifest.json").write_text(data="{}", encoding="utf-8")
    cli.main(
        arguments=["refresh", str(object=bundle), "--qemu-img", "qemu-img"],
        default_images=tmp_path,
    )
    source: Path = tmp_path / "archive-source" / "archived-qemu"
    source.mkdir(parents=True)
    (source / "manifest.json").write_text(data="{}", encoding="utf-8")
    archive: Path = tmp_path / "archived-qemu.tar.xz"
    with TarFile.open(name=archive, mode="w:xz") as tar:
        tar.add(name=source, arcname=source.name)
    cli.main(
        arguments=["refresh", str(object=archive)],
        default_images=tmp_path,
    )
    expect(actual=len(refreshed), expected=2)
    check(condition=archive.is_file(), reason="refreshed archive missing")
    with pytest.raises(expected_exception=SystemExit) as raised:
        cli.main(
            arguments=["refresh", "-o", str(object=tmp_path / "empty")],
            default_images=tmp_path,
        )
    expect(actual=raised.value.code, expected=2)
