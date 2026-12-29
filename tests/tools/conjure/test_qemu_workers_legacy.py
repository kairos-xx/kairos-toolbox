"""Regression tests for Conjure QEMU and Docker worker mechanics."""

from __future__ import annotations

from io import StringIO
from json import dumps, loads
from pathlib import Path
from subprocess import CompletedProcess
from tarfile import TarFile
from time import monotonic
from typing import TYPE_CHECKING, Final, Self, cast

import pytest

from tools.conjure import qemu_cli as cli
from tools.conjure import qemu_workers as qw
from tools.conjure.qemu_images import ExportError, Json
from tools.conjure.qemu_workers import (
    find_worker,
    spawn_docker,
    spawn_qemu,
    ssh_argv,
    state_load,
    worker_alive,
    worker_exec,
    worker_images,
    worker_inspect,
    worker_logs,
    worker_ps,
    worker_run,
    worker_stop,
)

from .helpers import check, expect

if TYPE_CHECKING:
    from collections.abc import Callable


def _worker_is_alive(*, state: dict[str, Json]) -> bool:
    """Return deterministic liveness for worker doubles.

    Args:
        state: Worker state under test.

    Returns:
        Always ``True`` for non-empty state.

    """
    return bool(state)


def _worker_stopped(*, state: dict[str, Json], deadline: float) -> bool:
    """Report a deterministic completed shutdown.

    Args:
        state: Worker state under test.
        deadline: Ignored monotonic deadline.

    Returns:
        Always ``True`` for populated operands.

    """
    return bool(state) or bool(deadline)


def _fake_worker(
    root: Path,
    *,
    name: str = "w1",
    backend: str = "qemu",
) -> Path:
    """Write one fake worker state tree.

    Args:
        root: Worker state root for the image.
        name: Worker name.
        backend: Backend label stored in the state.

    Returns:
        The state file path.

    """
    instances: Path = root / "instances"
    instances.mkdir(parents=True)
    state: Path = instances / f"{name}.json"
    state.write_text(
        data=dumps(
            obj={
                "backend": backend,
                "image": "linux-arm64",
                "container": name if backend == "docker" else "",
                "pid": 0,
                "port": 2222,
                "user": "vagrant" if backend == "qemu" else "worker",
                "key": str(object=root / "key"),
                "overlay": "",
                "log": "",
                "pidfile": "",
            },
        ),
        encoding="utf-8",
    )
    return state


def test_worker_lifecycle_helpers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise worker state helpers and read-only commands.

    Args:
        tmp_path: Per-test workspace.
        monkeypatch: Pytest monkeypatch fixture.

    Raises:
        AssertionError: If any expectation fails.

    """
    images: Path = tmp_path / "images"
    root: Path = qw.worker_dir(
        images=images,
        image="linux-arm64",
        backend="docker",
    )
    state_path: Path = _fake_worker(root=root, backend="docker")

    def fake_run(*_args: object, **_kwargs: object) -> CompletedProcess[str]:
        """Return a successful process listing a fake container.

        Args:
            _args: Ignored positional arguments.
            _kwargs: Ignored keyword arguments.

        Returns:
            A successful completed process.

        """
        return CompletedProcess(
            args=[],
            returncode=0,
            stdout="w1\n",
            stderr="",
        )

    monkeypatch.setattr(target=qw, name="run", value=fake_run)
    state: dict[str, Json] = state_load(root=root, name="w1")
    expect(actual=state.get("backend"), expected="docker")
    check(condition=worker_alive(state=state), reason="expected alive")
    buffer: StringIO = StringIO()
    monkeypatch.setattr(target=qw, name="stdout", value=buffer)
    worker_ps(images=images)
    worker_inspect(images=images, name="w1")
    out: str = buffer.getvalue()
    check(condition="w1" in out, reason="expected worker row")
    check(condition='"alive": true' in out, reason="expected alive")
    argv: list[str] = ssh_argv(state=state, command="id")
    check(
        condition="vagrant@127.0.0.1" not in argv
        and "worker@127.0.0.1" in argv,
        reason="expected worker user",
    )
    worker_stop(images=images, name="w1", remove=True)
    check(condition=not state_path.exists(), reason="expected state removal")
    with pytest.raises(expected_exception=ExportError, match="Unknown"):
        worker_inspect(images=images, name="gone")


def test_worker_images_and_spawn(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """List images and exercise the qemu spawn path with doubles.

    Args:
        tmp_path: Per-test workspace.
        monkeypatch: Pytest monkeypatch fixture.

    Raises:
        AssertionError: If any expectation fails.

    """
    images: Path = tmp_path / "images"
    qemu_archives: Path = images / "qemu" / "linux"
    docker_archives: Path = images / "docker" / "linux"
    qemu_archives.mkdir(parents=True)
    docker_archives.mkdir(parents=True)
    (qemu_archives / "linux-arm64-qemu.tar.xz").write_bytes(data=b"x")
    (docker_archives / "linux-arm64-docker.tar").write_bytes(data=b"x")
    buffer: StringIO = StringIO()
    monkeypatch.setattr(target=qw, name="stdout", value=buffer)
    worker_images(images=images)
    out: str = buffer.getvalue()
    check(condition="linux-arm64\tqemu" in out, reason="qemu row")
    check(condition="linux-arm64\tdocker" in out, reason="docker row")
    spawned: list[str] = []

    def fake_spawn(**_kwargs: object) -> dict[str, Json]:
        """Return a fake qemu worker state.

        Args:
            _kwargs: Ignored keyword arguments.

        Returns:
            A minimal qemu backend state.

        """
        spawned.append("qemu")
        return {"backend": "qemu", "port": 2200, "user": "vagrant", "key": "k"}

    monkeypatch.setattr(target=qw, name="spawn_qemu", value=fake_spawn)
    worker_run(images=images, image="linux-arm64", name="w2", backend="qemu")
    check(condition="w2" in buffer.getvalue(), reason="banner")
    check(condition=spawned == ["qemu"], reason="expected qemu spawn")
    missing: tuple[dict[str, Json] | None, Path | None] = find_worker(
        root=qw.worker_root(destination=images),
        name="nope",
    )
    check(condition=missing[0] is None, reason="expected missing worker")


def test_worker_spawn_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise the qemu/docker spawn and exec paths with doubles.

    Args:
        tmp_path: Per-test workspace.
        monkeypatch: Pytest monkeypatch fixture.

    Raises:
        AssertionError: If any expectation fails.

    """
    images: Path = tmp_path / "images"
    base: Path = (
        qw.worker_dir(images=images, image="linux-arm64", backend="qemu")
        / "base"
    )
    (base / "assets" / "Data").mkdir(parents=True)
    (base / "assets" / "Data" / "disk.qcow2").write_bytes(data=b"d")
    (base / "ssh").mkdir()
    (base / "ssh" / "id_ed25519").write_bytes(data=b"key")
    (base / "firmware.fd").write_bytes(data=b"firmware")
    (base / "seed.iso").write_bytes(data=b"seed")
    archives: Path = images / "docker" / "linux"
    archives.mkdir(parents=True)
    (archives / "linux-arm64-docker.tar").write_bytes(data=b"t")
    (base / "manifest.json").write_text(
        data=dumps(
            obj={
                "name": "linux-arm64",
                "architecture": "arm64",
                "machine": "virt",
                "memory_mib": 4096,
                "cpu_cores": 2,
                "qemu_binary": "qemu-system-aarch64",
                "assets": [
                    {
                        "source": "Data/disk.qcow2",
                        "output": "assets/Data/disk.qcow2",
                        "kind": "disk",
                        "source_bytes": 1,
                        "output_bytes": 1,
                        "sha256": "x",
                        "converted": True,
                    },
                ],
                "firmware": "firmware.fd",
                "seed": "seed.iso",
                "ssh_port": 2222,
            },
        ),
        encoding="utf-8",
    )
    calls: list[list[str]] = []

    def fake_run(args: list[str], **_kwargs: object) -> CompletedProcess[str]:
        """Return a successful process and fake PID file.

        Args:
            args: Command arguments.
            _kwargs: Ignored keyword arguments.

        Returns:
            A successful completed process.

        """
        calls.append(list(args))
        pidfile: str = (
            args[args.index("-pidfile") + 1] if "-pidfile" in args else ""
        )
        if pidfile:
            Path(pidfile).write_text(data="4242")
        if Path(args[0]).name == "qemu-img":
            Path(args[-1]).write_bytes(data=b"overlay")
        return CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(target=qw, name="run", value=fake_run)

    def fake_which(*, cmd: str) -> str:
        """Return a fake tool path.

        Args:
            cmd: Requested executable name.

        Returns:
            A deterministic ``/usr/bin`` path.

        """
        return f"/usr/bin/{cmd}"

    monkeypatch.setattr(target=qw, name="which", value=fake_which)

    def ready(*, port: int, deadline: float) -> bool:
        """Report every SSH probe as ready.

        Args:
            port: Probed port.
            deadline: Probe deadline.

        Returns:
            Always ``True``.

        """
        return bool(port or deadline)

    monkeypatch.setattr(target=qw, name="ssh_ready", value=ready)
    monkeypatch.setattr(target=qw, name="_free_port", value=lambda: 2200)
    state: dict[str, Json] = spawn_qemu(
        images=images,
        image="linux-arm64",
        name="w3",
    )
    expected_pid: int = 4242
    check(condition=state.get("pid") == expected_pid, reason="expected pid")
    check(
        condition=(
            qw.worker_dir(images=images, image="linux-arm64", backend="qemu")
            / "instances"
        )
        .joinpath("w3.qcow2")
        .is_file(),
        reason="expected overlay",
    )
    docker_state: dict[str, Json] = spawn_docker(
        images=images,
        image="linux-arm64",
        name="w4",
        key=archives / "linux-arm64-docker.tar",
    )
    check(condition=docker_state.get("backend") == "docker", reason="e")
    check(
        condition=docker_state.get("container") == "w4",
        reason="expected container",
    )
    calls.clear()
    monkeypatch.setattr(target=qw, name="worker_alive", value=_worker_is_alive)
    rc: int = worker_exec(images=images, name="w3", command="id")
    check(condition=rc == 0, reason="expected rc 0")
    rc = worker_exec(images=images, name="w4", command="id")
    check(condition=rc == 0, reason="expected docker rc 0")

    def failing(*, port: int, deadline: float) -> bool:
        """Report every SSH probe as timed out.

        Args:
            port: Probed port.
            deadline: Probe deadline.

        Returns:
            Always ``False``.

        """
        return not port and not deadline

    monkeypatch.setattr(target=qw, name="ssh_ready", value=failing)
    with pytest.raises(expected_exception=ExportError, match="SSH"):
        spawn_qemu(images=images, image="linux-arm64", name="w5")


def test_worker_runtime_edges(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise worker sockets, base extraction, stop, logs and inspect.

    Args:
        tmp_path: Temporary directory supplied by pytest.
        monkeypatch: Monkeypatch fixture supplied by pytest.

    """
    root: Path = qw.worker_root(destination=tmp_path / "images")
    image_dir: Path = root / "linux-arm64"
    image_dir.mkdir(parents=True)

    class Sock:
        """Fake socket returning an SSH banner then refusing connects."""

        calls: Final[list[bool]] = []

        def __init__(self, *_args: object, **_kwargs: object) -> None:
            """Record construction.

            Args:
                *_args: Ignored positional arguments.
                **_kwargs: Ignored keyword arguments.

            """

        def __enter__(self) -> Self:
            """Return the socket for the ``with`` block.

            Returns:
                This socket instance.

            """
            return self

        def __exit__(self, *_args: object) -> None:
            """Close the fake socket.

            Args:
                *_args: Ignored exception arguments.

            """

        def settimeout(self, _seconds: float) -> None:
            """Ignore timeout configuration.

            Args:
                _seconds: Ignored timeout.

            """

        def connect(self, _addr: object) -> None:
            """Simulate a successful connect.

            Args:
                _addr: Ignored address.

            """

        @staticmethod
        def recv(_size: int) -> bytes:
            """Return an SSH banner.

            Args:
                _size: Ignored receive size.

            Returns:
                A canned banner.

            """
            return b"SSH-2.0-OpenSSH"

    monkeypatch.setattr(target=qw, name="socket", value=Sock)
    check(
        condition=qw.ssh_ready(port=1, deadline=monotonic() + 0.5),
        reason="expected ssh banner readiness",
    )


def test_worker_base_and_state(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise base extraction, worker state and lifecycle commands.

    Args:
        tmp_path: Temporary directory supplied by pytest.
        monkeypatch: Monkeypatch fixture supplied by pytest.

    """
    image_dir: Path = qw.worker_dir(
        images=tmp_path / "images",
        image="linux-arm64",
        backend="qemu",
    )
    with pytest.raises(
        expected_exception=ExportError,
        match="Missing image archive",
    ):
        qw.worker_base(images=tmp_path / "images", image="linux-arm64")
    archives: Path = tmp_path / "images" / "qemu" / "linux"
    archives.mkdir(parents=True)
    bundle: Path = tmp_path / "src" / "linux-arm64-qemu"
    bundle.mkdir(parents=True)
    (bundle / "disk.qcow2").write_bytes(data=b"x")
    (bundle / "config.plist").write_bytes(data=b"x")
    (bundle / "manifest.json").write_text(data="{}", encoding="utf-8")
    archive: Path = archives / "linux-arm64-qemu.tar.xz"
    writer: TarFile
    with TarFile.open(name=archive, mode="w:xz") as writer:
        writer.add(name=bundle, arcname="linux-arm64-qemu")
    base: Path = qw.worker_base(
        images=tmp_path / "images",
        image="linux-arm64",
    )
    check(condition=base.is_dir(), reason="expected extracted base")
    check(
        condition=qw.worker_base(
            images=tmp_path / "images",
            image="linux-arm64",
        )
        == base,
        reason="expected base reuse",
    )
    _fake_worker(root=image_dir, name="w9")
    bad: Path = tmp_path / "images" / "qemu" / "bad" / "bad-qemu.tar.xz"
    bad.parent.mkdir(parents=True)
    bad_writer: TarFile
    with TarFile.open(name=bad, mode="w:xz") as bad_writer:
        bad_writer.add(name=bundle, arcname="a")
        bad_writer.add(name=bundle, arcname="b")
    with pytest.raises(expected_exception=ExportError):
        qw.worker_base(images=tmp_path / "images", image="bad")
    monkeypatch.setattr(target=qw, name="stdout", value=StringIO())

    def fake_kill(_pid: int, _sig: int) -> None:
        """Replace ``os.kill`` with a no-op.

        Args:
            _pid: Ignored process identifier.
            _sig: Ignored signal number.

        """

    monkeypatch.setattr(target=qw, name="kill", value=fake_kill)
    monkeypatch.setattr(target=qw, name="_wait_stopped", value=_worker_stopped)
    state_found: dict[str, Json] = state_load(root=image_dir, name="w9")
    argv: list[str] = ssh_argv(state=state_found, command="true")
    check(condition=bool(argv), reason="expected ssh argv")
    worker_logs(images=tmp_path / "images", name="w9")
    worker_inspect(images=tmp_path / "images", name="w9")
    with pytest.raises(expected_exception=ExportError, match="Unknown worker"):
        worker_stop(images=tmp_path / "images", name="ghost", remove=False)
    worker_stop(images=tmp_path / "images", name="w9", remove=True)

    def dead_sock(*_args: object, **_kwargs: object) -> object:
        """Return a socket whose connect always fails.

        Args:
            *_args: Ignored positional arguments.
            **_kwargs: Ignored keyword arguments.

        Returns:
            A failing socket double.

        """

        class Dead:
            """Fake socket that always refuses connects."""

            def __enter__(self) -> Self:
                """Return the socket for the ``with`` block.

                Returns:
                    This socket instance.

                """
                return self

            def __exit__(self, *_args: object) -> None:
                """Close the fake socket.

                Args:
                    *_args: Ignored exception arguments.

                """

            def settimeout(self, _seconds: float) -> None:
                """Ignore timeout configuration.

                Args:
                    _seconds: Ignored timeout.

                """

            @staticmethod
            def connect(_addr: object) -> None:
                """Simulate a refused connection.

                Args:
                    _addr: Ignored address.

                Raises:
                    OSError: Always.

                """
                msg: str = "refused"
                raise OSError(msg)

        return Dead()

    monkeypatch.setattr(target=qw, name="socket", value=dead_sock)

    def fake_sleep(_seconds: float) -> None:
        """Replace ``time.sleep`` with a no-op.

        Args:
            _seconds: Ignored duration.

        """

    monkeypatch.setattr(target=qw, name="sleep", value=fake_sleep)
    check(
        condition=not qw.ssh_ready(port=1, deadline=monotonic() + 0.2),
        reason="expected ssh probe failure",
    )
    with pytest.raises(expected_exception=ExportError, match="Unknown worker"):
        state_load(root=image_dir, name="w9")


def test_cli_worker_dispatch(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Exercise the CLI worker subcommand dispatch table.

    Args:
        monkeypatch: Monkeypatch fixture supplied by pytest.
        tmp_path: Temporary directory supplied by pytest.

    """
    calls: Final[list[str]] = []

    def record(name: str) -> Callable[..., int]:
        """Return a recorder replacing one worker function.

        Args:
            name: Recorded operation label.

        Returns:
            The recording test double.

        """

        def double(**_kwargs: object) -> int:
            """Record one dispatched worker call.

            Args:
                **_kwargs: Ignored worker arguments.

            Returns:
                Always ``0``.

            """
            calls.append(name)
            return 0

        return double

    for fname in (
        "worker_run",
        "worker_exec",
        "worker_stop",
        "worker_ps",
        "worker_images",
        "worker_logs",
        "worker_inspect",
    ):
        monkeypatch.setattr(target=cli, name=fname, value=record(name=fname))
    out: Path = tmp_path / "images"
    out.mkdir()
    for argv in (
        ["run", "linux-arm64", "--name", "w1", "-o", str(object=out)],
        ["exec", "w1", "id", "-o", str(object=out)],
        ["stop", "w1", "-o", str(object=out)],
        ["rm", "w1", "-o", str(object=out)],
        ["ps", "-o", str(object=out)],
        ["images", "-o", str(object=out)],
        ["logs", "w1", "-o", str(object=out)],
        ["inspect", "w1", "-o", str(object=out)],
    ):
        with pytest.raises(expected_exception=SystemExit):
            cli.main(arguments=argv)
    check(
        condition=calls
        == [
            "worker_run",
            "worker_exec",
            "worker_stop",
            "worker_stop",
            "worker_ps",
            "worker_images",
            "worker_logs",
            "worker_inspect",
        ],
        reason="expected dispatch order",
    )


def test_worker_spawn_docker_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise docker spawn archive, tool and image checks.

    Args:
        tmp_path: Temporary directory supplied by pytest.
        monkeypatch: Monkeypatch fixture supplied by pytest.

    """
    with pytest.raises(expected_exception=ExportError, match="Docker"):
        spawn_docker(
            images=tmp_path / "images",
            image="windows-arm64",
            name="w1",
            key=None,
        )
    with pytest.raises(expected_exception=ExportError, match="archive"):
        spawn_docker(
            images=tmp_path / "images",
            image="linux-arm64",
            name="w1",
            key=None,
        )
    archives: Path = tmp_path / "images" / "docker" / "linux"
    archives.mkdir(parents=True)
    (archives / "linux-arm64-docker.tar").write_bytes(data=b"x")

    def no_which(*, cmd: str) -> None:
        """Report no executable as found.

        Args:
            cmd: Ignored executable name.

        """

    monkeypatch.setattr(target=qw, name="which", value=no_which)
    with pytest.raises(expected_exception=ExportError, match="executable"):
        spawn_docker(
            images=tmp_path / "images",
            image="linux-arm64",
            name="w1",
            key=None,
        )


def test_worker_exec_and_stop_backends(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise exec and stop across docker and QEMU backends.

    Args:
        tmp_path: Temporary directory supplied by pytest.
        monkeypatch: Monkeypatch fixture supplied by pytest.

    """
    image_dir: Path = qw.worker_dir(
        images=tmp_path / "images",
        image="linux-arm64",
        backend="qemu",
    )
    docker_dir: Path = qw.worker_dir(
        images=tmp_path / "images",
        image="linux-amd64",
        backend="docker",
    )
    image_dir.mkdir(parents=True)
    docker_dir.mkdir(parents=True)
    _fake_worker(root=image_dir, name="w5")
    _fake_worker(root=docker_dir, name="d5", backend="docker")
    ran: Final[list[list[str]]] = []

    def fake_run(**kwargs: object) -> CompletedProcess[str]:
        """Capture docker/ssh invocations.

        Args:
            **kwargs: ``run`` keyword arguments.

        Returns:
            A canned successful process result.

        """
        argv: list[str] = cast(typ="list[str]", val=kwargs["args"])
        ran.append(argv)
        return CompletedProcess(args=argv, returncode=0, stdout="x", stderr="")

    monkeypatch.setattr(target=qw, name="run", value=fake_run)
    monkeypatch.setattr(target=qw, name="worker_alive", value=_worker_is_alive)
    monkeypatch.setattr(target=qw, name="_wait_stopped", value=_worker_stopped)
    monkeypatch.setattr(target=qw, name="stdout", value=StringIO())
    code: int = worker_exec(
        images=tmp_path / "images",
        name="d5",
        command="id",
    )
    check(condition=code == 0, reason="expected exec status")
    check(
        condition=ran[0][:2] == ["docker", "exec"],
        reason="expected docker exec argv",
    )
    worker_stop(images=tmp_path / "images", name="d5", remove=False)
    check(
        condition=ran[-1][:2] == ["docker", "stop"],
        reason="expected docker stop argv",
    )
    killed: Final[list[int]] = []

    def fake_kill(_pid: int, _sig: int) -> None:
        """Record kill signals without touching processes.

        Args:
            _pid: Process identifier.
            _sig: Signal number.

        """
        killed.append(_pid)

    monkeypatch.setattr(target=qw, name="kill", value=fake_kill)
    worker_stop(images=tmp_path / "images", name="w5", remove=False)
    worker_root: Path = qw.worker_root(destination=tmp_path / "images")
    found: dict[str, Json] | None
    found, _ = find_worker(root=worker_root, name="missing")
    check(condition=found is None, reason="expected no worker")
    found, _ = find_worker(root=worker_root, name="d5")
    check(
        condition=found is not None and found.get("status") == "stopped",
        reason="expected preserved stopped state",
    )


def test_state_roots_sit_beside_the_images_root(tmp_path: Path) -> None:
    """Worker state, snapshots, and keys sit beside the images root.

    Args:
        tmp_path: Per-test workspace.

    """
    images: Path = tmp_path / "images"
    expect(
        actual=qw.worker_root(destination=images),
        expected=images.parent / "sources" / "workers",
    )
    expect(
        actual=qw.snapshot_root(destination=images),
        expected=images.parent / "sources" / "snapshots",
    )
    expect(
        actual=qw.keys_root(destination=images),
        expected=images.parent / "keys",
    )


def test_docker_sources_sit_beside_the_images_root(tmp_path: Path) -> None:
    """The Docker build context lives in ``sources/docker/<os>``.

    Args:
        tmp_path: Per-test workspace.

    """
    images: Path = tmp_path / "images"
    expect(
        actual=qw.docker_sources(images=images, image="linux-arm64"),
        expected=tmp_path / "sources" / "docker" / "linux",
    )


def test_archives_and_workers_are_grouped_by_os(tmp_path: Path) -> None:
    """Archives and worker state sit under an operating-system folder.

    Args:
        tmp_path: Per-test workspace.

    """
    images: Path = tmp_path / "images"
    expect(actual=qw.os_family(image="windows-arm64"), expected="windows")
    expect(
        actual=qw.archive_directory(
            images=images,
            backend="qemu",
            image="windows-arm64",
        ),
        expected=images / "qemu" / "windows",
    )
    expect(
        actual=qw.archive_directory(
            images=images,
            backend="docker",
            image="linux-amd64",
        ),
        expected=images / "docker" / "linux",
    )
    expect(
        actual=qw.worker_dir(
            images=images,
            image="linux-amd64",
            backend="docker",
        ),
        expected=images.parent
        / "sources"
        / "workers"
        / "linux"
        / "linux-amd64-docker",
    )


def test_image_directories_list_every_os_group(tmp_path: Path) -> None:
    """Each ``<os>/<image>-<backend>`` directory is discovered.

    Args:
        tmp_path: Per-test workspace.

    """
    windows: Path = tmp_path / "windows" / "windows-arm64-qemu"
    linux: Path = tmp_path / "linux" / "linux-arm64-docker"
    windows.mkdir(parents=True)
    linux.mkdir(parents=True)
    (tmp_path / "macos").mkdir()
    (tmp_path / ".DS_Store").write_bytes(data=b"")
    expect(
        actual=qw.image_directories(root=tmp_path),
        expected=[linux, windows],
    )
    expect(actual=qw.image_directories(root=tmp_path / "gone"), expected=[])


def test_images_listing_sees_grouped_archives_and_workers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The images listing reports archives inside OS folders and workers.

    Args:
        tmp_path: Per-test workspace.
        monkeypatch: Pytest monkeypatch fixture.

    """
    images: Path = tmp_path / "images"
    grouped: Path = images / "qemu" / "windows"
    grouped.mkdir(parents=True)
    (grouped / "windows-arm64-qemu.tar.xz").write_bytes(data=b"x")
    base: Path = (
        images.parent
        / "sources"
        / "workers"
        / "windows"
        / "windows-amd64-qemu"
        / "base"
    )
    base.mkdir(parents=True)
    (base / "manifest.json").write_text(data="{}", encoding="utf-8")
    buffer: StringIO = StringIO()
    monkeypatch.setattr(target=qw, name="stdout", value=buffer)
    worker_images(images=images)
    out: str = buffer.getvalue()
    check(condition="windows-arm64\tqemu\tarchive" in out, reason="archive")
    check(condition="windows-amd64\tqemu\tprepared" in out, reason="worker")


def _run_cli(*, arguments: list[str], images: Path) -> None:
    """Run a worker subcommand and require a clean exit.

    Args:
        arguments: Command-line arguments.
        images: Default images root.

    """
    with pytest.raises(expected_exception=SystemExit) as raised:
        cli.main(arguments=arguments, default_images=images)
    expect(actual=raised.value.code, expected=0)


def test_prepare_refreshes_a_stale_archive_location(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``prepare`` keeps a valid base and re-records where its archive is.

    Args:
        tmp_path: Per-test workspace.
        monkeypatch: Pytest monkeypatch fixture.

    """
    images: Path = tmp_path / "images"
    archives: Path = images / "qemu" / "linux"
    archives.mkdir(parents=True)
    bundle: Path = tmp_path / "src" / "linux-arm64-qemu"
    bundle.mkdir(parents=True)
    (bundle / "manifest.json").write_text(data="{}", encoding="utf-8")
    archive: Path = archives / "linux-arm64-qemu.tar.xz"
    writer: TarFile
    with TarFile.open(name=archive, mode="w:xz") as writer:
        writer.add(name=bundle, arcname="linux-arm64-qemu")
    buffer: StringIO = StringIO()
    monkeypatch.setattr(target=cli, name="stdout", value=buffer)
    arguments: list[str] = ["prepare", "linux-arm64", "-o", str(object=images)]
    _run_cli(arguments=arguments, images=images)
    base: Path = qw.worker_dir(
        images=images,
        image="linux-arm64",
        backend="qemu",
    )
    expect(
        actual=buffer.getvalue().strip(),
        expected=str(object=base / "base"),
    )
    prepared: Path = base / "prepared.json"
    recorded: dict[str, Json] = loads(s=prepared.read_text(encoding="utf-8"))
    expect(actual=recorded["archive"], expected=str(object=archive.resolve()))
    recorded["archive"] = "/old/location/linux-arm64-qemu.tar.xz"
    prepared.write_text(data=dumps(obj=recorded), encoding="utf-8")
    marker: Path = base / "base" / "marker"
    marker.write_text(data="kept", encoding="utf-8")
    _run_cli(arguments=arguments, images=images)
    refreshed: dict[str, Json] = loads(s=prepared.read_text(encoding="utf-8"))
    expect(actual=refreshed["archive"], expected=str(object=archive.resolve()))
    check(condition=marker.is_file(), reason="valid base must not be rebuilt")


@pytest.mark.parametrize("adopt", [False, True])
def test_adopted_base_survives_a_resealed_archive(
    tmp_path: Path,
    *,
    adopt: bool,
) -> None:
    """Sealing rewrites the archive; only adoption keeps the cached base.

    Args:
        tmp_path: Per-test workspace.
        adopt: Whether the sealed base is adopted for the new archive.

    """
    images: Path = tmp_path / "images"
    archives: Path = images / "qemu" / "linux"
    archives.mkdir(parents=True)
    bundle: Path = tmp_path / "src" / "linux-arm64-qemu"
    bundle.mkdir(parents=True)
    (bundle / "manifest.json").write_text(data="{}", encoding="utf-8")
    archive: Path = archives / "linux-arm64-qemu.tar.xz"
    writer: TarFile
    with TarFile.open(name=archive, mode="w:xz") as writer:
        writer.add(name=bundle, arcname="linux-arm64-qemu")
    base: Path = qw.worker_base(images=images, image="linux-arm64")
    marker: Path = base / "marker"
    marker.write_text(data="sealed", encoding="utf-8")
    (bundle / "disk.qcow2").write_text(data="flattened", encoding="utf-8")
    with TarFile.open(name=archive, mode="w:xz") as writer:
        writer.add(name=bundle, arcname="linux-arm64-qemu")
    if adopt:
        expect(
            actual=qw.worker_adopt(images=images, image="linux-arm64"),
            expected=base,
        )
    qw.worker_base(images=images, image="linux-arm64")
    expect(actual=marker.is_file(), expected=adopt)


def test_adopt_requires_a_base_and_an_archive(tmp_path: Path) -> None:
    """Adoption never invents a base or points at a missing archive.

    Args:
        tmp_path: Per-test workspace.

    """
    images: Path = tmp_path / "images"
    with pytest.raises(expected_exception=ExportError, match="No prepared"):
        qw.worker_adopt(images=images, image="linux-arm64")
    base: Path = qw.worker_dir(
        images=images,
        image="linux-arm64",
        backend="qemu",
    )
    base.joinpath("base").mkdir(parents=True)
    base.joinpath("base", "manifest.json").write_text(
        data="{}",
        encoding="utf-8",
    )
    with pytest.raises(expected_exception=ExportError, match="Missing image"):
        qw.worker_adopt(images=images, image="linux-arm64")
