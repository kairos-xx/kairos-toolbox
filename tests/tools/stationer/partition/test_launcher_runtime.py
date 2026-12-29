# Copyright (c) 2026 Project contributors.
"""Boundary-coverage tests for the partition launcher runtime."""

from __future__ import annotations

from hashlib import sha256
from importlib import import_module as real_import_module
from os import getuid
from os import name as os_name
from pathlib import Path
from typing import TYPE_CHECKING, Final, NoReturn, cast, final

import pytest
from stationer.partition import launcher
from stationer.partition.launcher import (
    Runtime,
    cache_lock,
    main,
    owner_tag,
    usable_cache_root,
)
from stationer.partition.store import FormatError

from tests.tools.stationer.helpers import check, expect

from .test_launcher import catalog_with_tool as build_catalog

if TYPE_CHECKING:
    from types import ModuleType


def _catalog(*, tmp_path: Path, metadata: dict[str, object]) -> Path:
    """Publish a one-component catalog carrying ``metadata``.

    Args:
        tmp_path: Per-test temporary directory.
        metadata: Component metadata recorded in the recipe.

    Returns:
        Directory holding ``catalog.json`` and packs.

    """
    return build_catalog(tmp_path=tmp_path, metadata=metadata)


def test_usable_cache_root_rejects_bad_candidates(tmp_path: Path) -> None:
    """Symlinked, unwritable or file-held roots are all refused.

    Args:
        tmp_path: Per-test temporary directory.

    """
    good: Path = tmp_path / "good"
    check(
        condition=usable_cache_root(root=good),
        reason="Fresh directory must qualify.",
    )
    real: Path = tmp_path / "real"
    real.mkdir()
    linked: Path = tmp_path / "linked"
    linked.symlink_to(target=real)
    check(
        condition=not usable_cache_root(root=linked),
        reason="Symlink root must be refused.",
    )
    blocked: Path = tmp_path / "blocked"
    _ = blocked.write_bytes(data=b"x")
    check(
        condition=not usable_cache_root(root=blocked),
        reason="A file where the root belongs must be refused.",
    )
    lock_dir: Path = tmp_path / "lockdir"
    (lock_dir / ".lock").mkdir(parents=True)
    check(
        condition=not usable_cache_root(root=lock_dir),
        reason="A directory named .lock must be refused.",
    )
    lock_link: Path = tmp_path / "locklink"
    lock_link.mkdir()
    (lock_link / ".lock").symlink_to(target=real / "x")
    check(
        condition=not usable_cache_root(root=lock_link),
        reason="A symlinked .lock must be refused.",
    )


def test_owner_tag_uses_uid_on_posix() -> None:
    """The POSIX owner tag derives from the process uid."""
    tag: str = owner_tag()
    if os_name == "posix":
        expect(actual=tag, expected=f"u{getuid()}")
    else:
        check(condition=tag.startswith("h"), reason="Windows tag hashes home.")


def test_owner_tag_hashes_home_on_win32(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The Windows owner tag hashes the home directory.

    Args:
        monkeypatch: Fixture patching the platform marker.

    """
    monkeypatch.setattr(target=launcher, name="sys_platform", value="win32")
    expected: str = (
        "h" + sha256(data=str(object=Path.home()).encode()).hexdigest()[:16]
    )
    expect(actual=owner_tag(), expected=expected)


def test_cache_lock_windows_path_uses_msvcrt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The win32 branch locks with msvcrt LK_NBLCK then LK_UNLCK.

    Args:
        tmp_path: Per-test temporary directory.
        monkeypatch: Fixture patching platform and module loading.

    """
    calls: list[int] = []

    @final
    class FakeMsvcrt:
        """Minimal msvcrt stand-in recording lock operations."""

        LK_NBLCK: Final[int] = 1
        LK_UNLCK: Final[int] = 2

        @staticmethod
        def locking(_fd: int, mode: int, _nbytes: int) -> None:
            """Record the lock mode.

            Args:
                fd: File descriptor.
                mode: Lock mode flag.
                nbytes: Byte count.

            """
            calls.append(mode)

    def fake_import(name: str) -> ModuleType:
        """Return the fake msvcrt for the locking import.

        Args:
            name: Module name requested.

        Returns:
            The fake module for ``msvcrt``; the real one otherwise.

        """
        if name == "msvcrt":
            return cast(typ="ModuleType", val=FakeMsvcrt())
        return real_import_module(name=name)

    monkeypatch.setattr(target=launcher, name="sys_platform", value="win32")
    monkeypatch.setattr(
        target=launcher,
        name="import_module",
        value=fake_import,
    )
    with cache_lock(root=tmp_path):
        pass
    expect(actual=calls, expected=[1, 2])


def test_cache_lock_times_out_when_held(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A permanently contended lock raises TimeoutError.

    Args:
        tmp_path: Per-test temporary directory.
        monkeypatch: Fixture patching the lock primitive.

    """

    @final
    class BusyFcntl:
        """Flock that never grants the lock."""

        LOCK_EX: Final[int] = 2
        LOCK_NB: Final[int] = 4
        LOCK_UN: Final[int] = 8

        @staticmethod
        def flock(_stream: object, _operation: int) -> None:
            """Report lock contention always.

            Args:
                stream: Locked stream.
                operation: Lock flag.

            Raises:
                BlockingIOError: Always.

            """
            raise BlockingIOError

    def busy_import(*, name: str) -> ModuleType:
        """Return the contended lock module for ``fcntl``.

        Args:
            name: Module name requested.

        Returns:
            The busy stand-in for ``fcntl``; the real module otherwise.

        """
        if name == "fcntl":
            return cast(typ="ModuleType", val=BusyFcntl())
        return launcher.import_module(name=name)

    monkeypatch.setattr(
        target=launcher,
        name="import_module",
        value=busy_import,
    )
    with (
        pytest.raises(expected_exception=TimeoutError, match="timed out"),
        cache_lock(root=tmp_path, timeout=0.05),
    ):
        pass


def test_cache_lock_rejects_symlink_lock(tmp_path: Path) -> None:
    """A symlinked ``.lock`` is a hard refusal.

    Args:
        tmp_path: Per-test temporary directory.

    """
    victim: Path = tmp_path / "victim"
    _ = victim.write_bytes(data=b"x")
    (tmp_path / ".lock").symlink_to(target=victim)
    with (
        pytest.raises(expected_exception=FormatError, match="symlink"),
        cache_lock(root=tmp_path),
    ):
        pass


def _runtime(*, tmp_path: Path, metadata: dict[str, object]) -> Runtime:
    """Build a Runtime over a catalog carrying ``metadata``.

    Args:
        tmp_path: Per-test temporary directory.
        metadata: Component metadata recorded in the recipe.

    Returns:
        Ready runtime.

    """
    return Runtime(
        catalog_path=_catalog(tmp_path=tmp_path, metadata=metadata)
        / "catalog.json",
    )


def test_command_python_module_and_probe(tmp_path: Path) -> None:
    """``python-module`` and ``probe`` kinds build interpreter commands.

    Args:
        tmp_path: Per-test temporary directory.

    """
    runtime: Runtime = _runtime(
        tmp_path=tmp_path,
        metadata={
            "tools": {
                "mod": {"kind": "python-module", "target": "pkg.tool"},
                "prb": {"kind": "probe", "target": "import sys;print(1)"},
            },
        },
    )
    command, _env = runtime.command(tool="mod", args=["-v"])
    check(
        condition="-m" in command and "pkg.tool" in command,
        reason="Module command missing interpreter pieces.",
    )
    probe_command, _ = runtime.command(tool="prb", args=[])
    check(
        condition="-c" in probe_command,
        reason="Probe must run code under -c.",
    )


def test_command_binary_fallbacks(tmp_path: Path) -> None:
    """Binary tools fall back to a module and refuse when absent.

    Args:
        tmp_path: Per-test temporary directory.

    """
    runtime: Runtime = _runtime(
        tmp_path=tmp_path,
        metadata={
            "tools": {
                "ghost": {
                    "kind": "binary",
                    "target": "bin/ghost",
                    "module": "ghost.mod",
                },
                "missing": {"kind": "binary", "target": "bin/nope"},
            },
        },
    )
    command, _env = runtime.command(tool="ghost", args=[])
    check(
        condition="ghost.mod" in command,
        reason="Module fallback did not apply.",
    )
    with pytest.raises(expected_exception=FormatError, match="Missing"):
        _ = runtime.command(tool="missing", args=[])


def test_command_rejects_unknown_tool(tmp_path: Path) -> None:
    """An unknown tool is a refusal, not a guess.

    Args:
        tmp_path: Per-test temporary directory.

    """
    runtime: Runtime = _runtime(tmp_path=tmp_path, metadata={"tools": {}})
    with pytest.raises(
        expected_exception=FormatError,
        match="Unsupported bundled tool",
    ):
        _ = runtime.command(tool="nope", args=[])


def test_main_lists_tools_and_versions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``--list-tools`` and ``--version`` print catalog data.

    Args:
        tmp_path: Per-test temporary directory.
        monkeypatch: Fixture pointing the cache at ``tmp_path``.

    """
    monkeypatch.setenv(
        name="KAIROS_TOOLS_CACHE",
        value=str(object=tmp_path / "cache"),
    )
    catalog: Path = _catalog(
        tmp_path=tmp_path,
        metadata={"tools": {"run": {"kind": "binary", "target": "bin/run"}}},
    )
    expect(
        actual=main(
            catalog_path=catalog / "catalog.json",
            arguments=("--list-tools",),
        ),
        expected=0,
    )
    expect(
        actual=main(
            catalog_path=catalog / "catalog.json",
            arguments=("--version",),
        ),
        expected=0,
    )
    expect(
        actual=main(
            catalog_path=catalog / "catalog.json",
            arguments=("--help",),
        ),
        expected=0,
    )
    expect(
        actual=main(catalog_path=catalog / "catalog.json", arguments=()),
        expected=0,
    )


def test_main_verify_and_unknown_tool(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``--verify`` passes; unknown tools return 127.

    Args:
        tmp_path: Per-test temporary directory.
        monkeypatch: Fixture pointing the cache at ``tmp_path``.

    """
    monkeypatch.setenv(
        name="KAIROS_TOOLS_CACHE",
        value=str(object=tmp_path / "cache"),
    )
    catalog: Path = _catalog(
        tmp_path=tmp_path,
        metadata={"tools": {"run": {"kind": "binary", "target": "bin/run"}}},
    )
    expect(
        actual=main(
            catalog_path=catalog / "catalog.json",
            arguments=("--verify",),
        ),
        expected=0,
    )
    expect(
        actual=main(
            catalog_path=catalog / "catalog.json",
            arguments=("--verify-deep",),
        ),
        expected=0,
    )
    expect(
        actual=main(
            catalog_path=catalog / "catalog.json",
            arguments=("no-such-tool",),
        ),
        expected=127,
    )


def test_main_dispatch_records_posix_replacement(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A catalog tool dispatches through the replacement boundary.

    Args:
        tmp_path: Per-test temporary directory.
        monkeypatch: Fixture pointing the cache at ``tmp_path``.

    """
    monkeypatch.setenv(
        name="KAIROS_TOOLS_CACHE",
        value=str(object=tmp_path / "cache"),
    )
    catalog: Path = _catalog(
        tmp_path=tmp_path,
        metadata={"tools": {"run": {"kind": "binary", "target": "bin/run"}}},
    )
    recorded: dict[str, object] = {}

    def fake_replace(
        file: str,
        args: list[str],
        env: dict[str, str],
    ) -> NoReturn:
        """Capture the replacement invocation.

        Args:
            file: Executable chosen by the launcher.
            args: Argument vector.
            env: Dependency-aware environment.

        Raises:
            SystemExit: Always, matching ``execvpe`` semantics.

        """
        recorded["file"] = file
        recorded["args"] = list(args)
        recorded["env"] = dict(env)
        raise SystemExit(0)

    with pytest.raises(expected_exception=SystemExit):
        _ = main(
            catalog_path=catalog / "catalog.json",
            arguments=("run", "x"),
            replace_process=fake_replace,
        )
    invoked: str = cast(typ="str", val=recorded["file"])
    check(
        condition=invoked.endswith("bin/run"),
        reason=f"Unexpected tool path: {invoked}",
    )


def test_main_error_returns_one(tmp_path: Path) -> None:
    """A broken catalog is ``1`` on stderr, not a traceback.

    Args:
        tmp_path: Per-test temporary directory.

    """
    broken: Path = tmp_path / "catalog.json"
    _ = broken.write_text(data="{not json", encoding="utf-8")
    expect(
        actual=main(catalog_path=broken, arguments=("--verify",)),
        expected=1,
    )
