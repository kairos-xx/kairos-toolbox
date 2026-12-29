# Copyright (c) 2026 Project contributors.
"""Edge-case tests for the partition launcher runtime."""

from __future__ import annotations

from importlib import import_module
from os import geteuid
from pathlib import Path
from re import fullmatch
from sys import executable as sys_executable
from sys import platform as sys_platform
from typing import TYPE_CHECKING, Final, Protocol, cast, final

import pytest
from stationer.partition import launcher as launcher_module
from stationer.partition.launcher import Runtime, cache_lock, main
from stationer.partition.store import FormatError, ObjectStore, Recipe

from tests.tools.stationer.helpers import check, expect
from tests.tools.stationer.partition.test_store import (
    component_tree,
    publish,
    scan_recipe,
)

if TYPE_CHECKING:
    from stationer.partition.store import Json


@final
class Constants:
    """Group immutable test catalog declarations.

    Attributes:
        tools: Component metadata used by launcher tests.

    """

    tools: Final[dict[str, dict[str, object]]] = {
        "py": {
            "tools": {
                "pymod": {"kind": "python-module", "target": "http.server"},
                "probe": {"kind": "probe", "target": "print(1)"},
                "binary": {"kind": "binary", "target": "bin/run"},
                "fallback": {
                    "kind": "binary",
                    "target": "bin/missing",
                    "module": "json.tool",
                },
                "ghost": {"kind": "binary", "target": "bin/missing"},
            },
        },
        "node": {"tools": {"node": {"kind": "binary", "target": "bin/run"}}},
        "web": {
            "tools": {"serve": {"kind": "js-entry", "target": "serve.js"}},
        },
    }


class _Flock(Protocol):
    """Describe the POSIX ``fcntl`` surface these tests use.

    Attributes:
        LOCK_EX: Exclusive lock flag.

    """

    LOCK_EX: int

    def flock(self, stream: object, operation: int, /) -> None:
        """Lock or unlock an open file.

        Args:
            stream: Open file object.
            operation: Lock operation flags.

        """
        ...


class FakeMsvcrt:
    """Stand in for the Windows ``msvcrt`` module.

    Attributes:
        LK_NBLCK: Non-blocking lock flag.
        LK_UNLCK: Unlock flag.
        failures: Locking attempts that still fail before one succeeds.
        modes: Modes received by ``locking``, in call order.

    """

    LK_NBLCK: int = 2
    LK_UNLCK: int = 0

    def __init__(self, *, failures: int) -> None:
        """Record how many attempts fail first.

        Args:
            failures: Locking attempts that fail before one succeeds.

        """
        self.failures: int = failures
        self.modes: list[int] = []

    def locking(self, descriptor: int, mode: int, count: int, /) -> None:
        """Record a locking call and fail it while failures remain.

        Args:
            descriptor: File descriptor being locked.
            mode: Requested ``msvcrt`` mode.
            count: Number of bytes to lock.

        Raises:
            OSError: While configured failures remain.

        """
        _ = (descriptor, count)
        self.modes.append(mode)
        if mode == self.LK_NBLCK and self.failures > 0:
            self.failures -= 1
            msg: str = "busy"
            raise OSError(msg)


def _private(owner: object, *, name: str, **arguments: object) -> object:
    """Call a private helper by name for boundary coverage.

    Args:
        owner: Module or instance holding the callable.
        name: Callable name, including its leading underscore.
        arguments: Keyword arguments forwarded to the callable.

    Returns:
        Callable result.

    """
    return getattr(owner, name)(**arguments)


def _catalog(
    *,
    tmp_path: Path,
    components: dict[str, dict[str, object]],
) -> Path:
    """Publish one component per entry and return the catalog path.

    Args:
        tmp_path: Per-test temporary directory.
        components: Component name mapped to its recipe metadata.

    Returns:
        Path of the published ``catalog.json``.

    """
    objects: ObjectStore = ObjectStore(root=tmp_path / "build" / "objects")
    recipes: dict[str, Recipe] = {
        name: scan_recipe(
            objects=objects,
            root=component_tree(root=tmp_path / name),
            name=name,
            metadata=cast(typ="dict[str, Json]", val=metadata),
        )
        for name, metadata in components.items()
    }
    output: Path = tmp_path / "dist"
    _ = publish(cache=tmp_path / "build", recipes=recipes, output=output)
    return output / "catalog.json"


@pytest.fixture(autouse=True)
def cache_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the runtime cache at the test's temporary directory.

    Args:
        tmp_path: Per-test temporary directory.
        monkeypatch: Pytest monkeypatch fixture.

    """
    monkeypatch.setenv(
        name="KAIROS_TOOLS_CACHE",
        value=str(object=tmp_path / "cache"),
    )


def test_windows_owner_tag_hashes_the_home_directory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Non-POSIX writers are separated by a hash of the home directory.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """
    monkeypatch.setattr(
        target=launcher_module,
        name="sys_platform",
        value="win32",
    )
    owner: object = _private(owner=launcher_module, name="owner_tag")
    check(
        condition=isinstance(owner, str)
        and fullmatch(pattern="h[0-9a-f]{16}", string=owner) is not None,
        reason=f"unexpected owner tag: {owner!r}",
    )


def test_symlinked_cache_root_is_rejected(tmp_path: Path) -> None:
    """A symlinked candidate root never hosts the lock file.

    Args:
        tmp_path: Per-test temporary directory.

    """
    real: Path = tmp_path / "real"
    real.mkdir()
    link: Path = tmp_path / "link"
    link.symlink_to(target=real)
    usable: object = _private(
        owner=launcher_module,
        name="usable_cache_root",
        root=link,
    )
    expect(actual=usable, expected=False)


def test_cache_root_that_cannot_be_created_is_rejected(tmp_path: Path) -> None:
    """A root below a regular file, or a file itself, is unusable.

    Args:
        tmp_path: Per-test temporary directory.

    """
    blocker: Path = tmp_path / "blocker"
    _ = blocker.write_bytes(data=b"file")
    for root in (blocker / "child", blocker):
        usable: object = _private(
            owner=launcher_module,
            name="usable_cache_root",
            root=root,
        )
        expect(actual=usable, expected=False)


def test_cache_root_with_a_bad_lock_entry_is_rejected(tmp_path: Path) -> None:
    """A symlinked or directory ``.lock`` disqualifies the root.

    Args:
        tmp_path: Per-test temporary directory.

    """
    linked: Path = tmp_path / "linked"
    linked.mkdir()
    target: Path = tmp_path / "target"
    _ = target.write_bytes(data=b"")
    (linked / ".lock").symlink_to(target=target)
    folder: Path = tmp_path / "folder"
    (folder / ".lock").mkdir(parents=True)
    for root in (linked, folder):
        usable: object = _private(
            owner=launcher_module,
            name="usable_cache_root",
            root=root,
        )
        expect(actual=usable, expected=False)


@pytest.mark.skipif(
    condition=sys_platform == "win32" or geteuid() == 0,
    reason="needs a POSIX user that honors file permissions",
)
def test_cache_root_with_an_unwritable_lock_is_rejected(
    tmp_path: Path,
) -> None:
    """A lock file the process cannot open defers to the next candidate.

    Args:
        tmp_path: Per-test temporary directory.

    """
    root: Path = tmp_path / "root"
    root.mkdir()
    lock: Path = root / ".lock"
    _ = lock.write_bytes(data=b"")
    lock.chmod(mode=0o400)
    usable: object = _private(
        owner=launcher_module,
        name="usable_cache_root",
        root=root,
    )
    lock.chmod(mode=0o600)
    expect(actual=usable, expected=False)


def test_fresh_cache_root_is_usable(tmp_path: Path) -> None:
    """A missing directory is created and accepted.

    Args:
        tmp_path: Per-test temporary directory.

    """
    usable: object = _private(
        owner=launcher_module,
        name="usable_cache_root",
        root=tmp_path / "fresh" / "root",
    )
    expect(actual=usable, expected=True)


def test_no_usable_cache_root_names_every_candidate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Report all attempted roots when none can host the lock.

    Args:
        tmp_path: Per-test temporary directory.
        monkeypatch: Pytest monkeypatch fixture.

    """

    def never(root: Path) -> bool:
        """Reject every candidate.

        Args:
            root: Candidate cache root.

        Returns:
            Always ``False``.

        """
        _ = root
        return False

    monkeypatch.setattr(
        target=launcher_module,
        name="usable_cache_root",
        value=never,
    )
    with pytest.raises(
        expected_exception=PermissionError,
        match="No writable runtime cache",
    ):
        _ = _private(
            owner=launcher_module,
            name="_select_cache_root",
            base=tmp_path,
            identity="cd" * 32,
        )


def test_cache_lock_rejects_a_symlinked_lock(tmp_path: Path) -> None:
    """Refuse to lock through a symlink.

    Args:
        tmp_path: Per-test temporary directory.

    """
    root: Path = tmp_path / "root"
    root.mkdir()
    target: Path = tmp_path / "target"
    _ = target.write_bytes(data=b"")
    (root / ".lock").symlink_to(target=target)
    with (
        pytest.raises(expected_exception=FormatError, match="symlink"),
        cache_lock(root=root),
    ):
        pass


@pytest.mark.skipif(
    condition=sys_platform == "win32",
    reason="flock is POSIX-only",
)
def test_cache_lock_times_out_while_another_holder_keeps_it(
    tmp_path: Path,
) -> None:
    """A held lock makes a zero-timeout caller fail instead of hang.

    Args:
        tmp_path: Per-test temporary directory.

    """
    fcntl: _Flock = cast(typ="_Flock", val=import_module(name="fcntl"))
    root: Path = tmp_path / "root"
    root.mkdir()
    with (root / ".lock").open(mode="a+b") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        with (
            pytest.raises(expected_exception=TimeoutError, match="timed out"),
            cache_lock(root=root, timeout=0.0),
        ):
            pass


def _fake_windows(
    *,
    monkeypatch: pytest.MonkeyPatch,
    failures: int,
) -> FakeMsvcrt:
    """Make the launcher believe it runs on Windows with a fake lock API.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        failures: Locking attempts that fail before one succeeds.

    Returns:
        The fake ``msvcrt`` recording the calls.

    """
    fake: FakeMsvcrt = FakeMsvcrt(failures=failures)

    def fake_import(*, name: str) -> object:
        """Return the fake for ``msvcrt``.

        Args:
            name: Requested module name.

        Returns:
            The fake locking module.

        """
        expect(actual=name, expected="msvcrt")
        return fake

    def no_sleep(seconds: float) -> None:
        """Skip real waiting between lock attempts.

        Args:
            seconds: Requested delay.

        """
        _ = seconds

    monkeypatch.setattr(
        target=launcher_module,
        name="sys_platform",
        value="win32",
    )
    monkeypatch.setattr(
        target=launcher_module,
        name="import_module",
        value=fake_import,
    )
    monkeypatch.setattr(target=launcher_module, name="sleep", value=no_sleep)
    return fake


def test_windows_lock_retries_then_locks_and_unlocks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The Windows path retries a busy lock and always unlocks.

    Args:
        tmp_path: Per-test temporary directory.
        monkeypatch: Pytest monkeypatch fixture.

    """
    fake: FakeMsvcrt = _fake_windows(monkeypatch=monkeypatch, failures=1)
    with cache_lock(root=tmp_path / "root", timeout=30.0):
        pass
    expect(
        actual=fake.modes,
        expected=[fake.LK_NBLCK, fake.LK_NBLCK, fake.LK_UNLCK],
    )


def test_windows_lock_times_out_when_always_busy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The Windows path gives up once the timeout has elapsed.

    Args:
        tmp_path: Per-test temporary directory.
        monkeypatch: Pytest monkeypatch fixture.

    """
    _ = _fake_windows(monkeypatch=monkeypatch, failures=10_000)
    with (
        pytest.raises(expected_exception=TimeoutError, match="timed out"),
        cache_lock(root=tmp_path / "root", timeout=0.0),
    ):
        pass


def _tool_runtime(*, tmp_path: Path) -> Runtime:
    """Build a runtime exposing one tool of every supported kind.

    Args:
        tmp_path: Per-test temporary directory.

    Returns:
        Runtime over the published catalog.

    """
    return Runtime(
        catalog_path=_catalog(tmp_path=tmp_path, components=Constants.tools),
    )


def test_python_and_probe_tools_use_the_current_interpreter(
    tmp_path: Path,
) -> None:
    """Module and probe tools run through ``sys.executable``.

    Args:
        tmp_path: Per-test temporary directory.

    """
    runtime: Runtime = _tool_runtime(tmp_path=tmp_path)
    module_command, _ = runtime.command(tool="pymod", args=["-x"])
    expect(
        actual=module_command,
        expected=[sys_executable, "-m", "http.server", "-x"],
    )
    probe_command, _ = runtime.command(tool="probe", args=[])
    expect(actual=probe_command, expected=[sys_executable, "-c", "print(1)"])


def test_binary_tool_prefers_the_materialized_file(tmp_path: Path) -> None:
    """A present binary wins; a missing one falls back to its module.

    Args:
        tmp_path: Per-test temporary directory.

    """
    runtime: Runtime = _tool_runtime(tmp_path=tmp_path)
    binary_command, _ = runtime.command(tool="binary", args=["a"])
    check(
        condition=binary_command[0].endswith("bin/run")
        and Path(binary_command[0]).is_file()
        and binary_command[1:] == ["a"],
        reason=f"unexpected binary command: {binary_command}",
    )
    fallback_command, _ = runtime.command(tool="fallback", args=[])
    expect(
        actual=fallback_command,
        expected=[sys_executable, "-m", "json.tool"],
    )


def test_javascript_tool_runs_through_the_node_component(
    tmp_path: Path,
) -> None:
    """A ``js-entry`` tool is launched by the catalog's node binary.

    Args:
        tmp_path: Per-test temporary directory.

    """
    runtime: Runtime = _tool_runtime(tmp_path=tmp_path)
    command, _ = runtime.command(tool="serve", args=["--port", "1"])
    check(
        condition=command[0].endswith("bin/run")
        and command[1].endswith("js/node_modules/serve.js")
        and command[2:] == ["--port", "1"],
        reason=f"unexpected js command: {command}",
    )


@pytest.mark.parametrize(
    argnames=("tool", "message"),
    argvalues=[
        ("ghost", "Missing bundled binary"),
        ("nothing", "Unsupported bundled tool"),
    ],
)
def test_unusable_tools_are_reported(
    tmp_path: Path,
    tool: str,
    message: str,
) -> None:
    """Missing binaries, unknown kinds and unknown tools raise clearly.

    Args:
        tmp_path: Per-test temporary directory.
        tool: Tool name under test.
        message: Expected error text.

    """
    runtime: Runtime = _tool_runtime(tmp_path=tmp_path)
    with pytest.raises(expected_exception=FormatError, match=message):
        _ = runtime.command(tool=tool, args=[])


def test_metadata_commands_print_catalog_facts(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """List tools, print the version, verify, and show usage.

    Args:
        tmp_path: Per-test temporary directory.
        capsys: Pytest output capture fixture.

    """
    path: Path = _catalog(tmp_path=tmp_path, components=Constants.tools)
    digest: str = Runtime(catalog_path=path).catalog["root_sha256"]
    expect(actual=main(catalog_path=path, arguments=("--list",)), expected=0)
    check(
        condition="pymod" in capsys.readouterr().out.split(),
        reason="--list must name bundled tools",
    )
    for flag in ("--version", "--verify", "--verify-deep"):
        expect(actual=main(catalog_path=path, arguments=(flag,)), expected=0)
        check(
            condition=digest in capsys.readouterr().out,
            reason=f"{flag} must print the catalog identity",
        )
    expect(actual=main(catalog_path=path, arguments=()), expected=0)
    check(
        condition="usage: tools.py" in capsys.readouterr().out,
        reason="no arguments must print usage",
    )


def test_unknown_tool_exits_127(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An unsupported tool is a distinct, reported failure.

    Args:
        tmp_path: Per-test temporary directory.
        capsys: Pytest output capture fixture.

    """
    path: Path = _catalog(tmp_path=tmp_path, components=Constants.tools)
    expect(actual=main(catalog_path=path, arguments=("nope",)), expected=127)
    check(
        condition="Unsupported bundled tool: nope" in capsys.readouterr().err,
        reason="stderr must name the tool",
    )


def test_missing_catalog_is_a_bundle_error(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Unreadable catalogs exit 1 with a diagnostic.

    Args:
        tmp_path: Per-test temporary directory.
        capsys: Pytest output capture fixture.

    """
    status: int = main(
        catalog_path=tmp_path / "absent" / "catalog.json",
        arguments=("--version",),
    )
    expect(actual=status, expected=1)
    check(
        condition="Bundle error" in capsys.readouterr().err,
        reason="stderr must report the bundle error",
    )


def test_non_posix_hosts_run_the_tool_as_a_child(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without ``exec``, the tool runs as a child and its status returns.

    Args:
        tmp_path: Per-test temporary directory.
        monkeypatch: Pytest monkeypatch fixture.

    """
    seen: list[list[str]] = []

    def fake_call(args: list[str], env: dict[str, str]) -> int:
        """Record the child invocation and report status 5.

        Args:
            args: Child argument vector.
            env: Child environment.

        Returns:
            The status to propagate.

        """
        _ = env
        seen.append(args)
        return 5

    def forbidden(file: str, args: list[str], env: dict[str, str]) -> int:
        """Fail if the POSIX replacement boundary is used.

        Args:
            file: Executable path.
            args: Argument vector.
            env: Environment.

        Raises:
            AssertionError: Always.

        Returns:
            Never returns.

        """
        msg: str = f"unexpected exec of {file} {args} {len(env)}"
        raise AssertionError(msg)

    monkeypatch.setattr(target=launcher_module, name="os_name", value="nt")
    monkeypatch.setattr(target=launcher_module, name="call", value=fake_call)
    path: Path = _catalog(tmp_path=tmp_path, components=Constants.tools)
    status: int = main(
        catalog_path=path,
        arguments=("pymod", "-x"),
        replace_process=cast(
            typ="launcher_module.ProcessReplacement",
            val=forbidden,
        ),
    )
    expect(actual=status, expected=5)
    expect(actual=seen, expected=[[sys_executable, "-m", "http.server", "-x"]])


@pytest.mark.parametrize(
    argnames="arguments",
    argvalues=[
        ("--rollback",),
        ("--rollback", "0" * 64),
        ("--apply-update", "/nonexistent/update.zip"),
    ],
)
def test_maintenance_failures_exit_1(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    arguments: tuple[str, ...],
) -> None:
    """Bad update or rollback requests fail with a diagnostic.

    Args:
        tmp_path: Per-test temporary directory.
        capsys: Pytest output capture fixture.
        arguments: Maintenance request under test.

    """
    path: Path = _catalog(tmp_path=tmp_path, components=Constants.tools)
    expect(actual=main(catalog_path=path, arguments=arguments), expected=1)
    check(
        condition="Bundle error" in capsys.readouterr().err,
        reason="stderr must report the bundle error",
    )
