# Copyright (c) 2026 Project contributors.
"""Helpers that keep tests away from the real machine.

Installers, schedulers and profile editors change shell profiles, agent
configuration, ``PATH``, launch agents and ``site-packages``. Every test
therefore runs against a throwaway home directory and a guard that refuses
to start the commands that change a machine. The few end-to-end tests that
need the real thing carry the ``real_machine`` marker and run only with
``--real-machine``.
"""

from __future__ import annotations

from os import PathLike, environ, fspath, pathsep, sep
from pathlib import Path
from re import Pattern
from re import compile as re_compile
from shutil import which
from sys import addaudithook, executable
from typing import TYPE_CHECKING, Final, cast, final

import pytest

from tools.stationer.partition.store import hash_file

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence


@final
class Constants:
    """Group the fixed names the sandbox relies on.

    Attributes:
        forbidden_commands: Programs that change the real machine.
        shells: Programs that run a command string.
        executable_suffixes: Windows suffixes ignored when matching.
        passthrough_programs: Programs the suite itself needs.
        short_base: POSIX directory short enough for Unix socket paths.
        marker: Name of the opt-in pytest marker.
        option: Name of the opt-in command-line flag.
        process_events: Audit events that start a program.
        word: Pattern that picks program-like words out of a shell line.
        separator: Pattern that splits a path on either separator.

    """

    forbidden_commands: Final[frozenset[str]] = frozenset(
        {
            "apk",
            "docker",
            "dpkg",
            "installer",
            "launchctl",
            "pkgbuild",
            "reg",
            "schtasks",
            "sudo",
            "systemctl",
            "tmux",
        },
    )
    shells: Final[frozenset[str]] = frozenset(
        {"bash", "cmd", "dash", "fish", "powershell", "pwsh", "sh", "zsh"},
    )
    executable_suffixes: Final[tuple[str, ...]] = (
        ".exe",
        ".cmd",
        ".bat",
        ".com",
    )
    passthrough_programs: Final[tuple[str, ...]] = (
        "git",
        "node",
        "npm",
        "pwsh",
    )
    marker: Final[str] = "real_machine"
    short_base: Final[Path] = Path(sep) / "tmp"
    option: Final[str] = "--real-machine"
    process_events: Final[frozenset[str]] = frozenset(
        {
            "os.exec",
            "os.posix_spawn",
            "os.spawn",
            "os.system",
            "subprocess.Popen",
        },
    )
    word: Final[Pattern[str]] = re_compile(pattern=r"[A-Za-z0-9_.:\\/-]+")
    separator: Final[Pattern[str]] = re_compile(pattern=r"[\\/]")


class RealMachineAccessError(RuntimeError):
    """Raised when a test tries to start a command that changes the machine."""


def _text(*, value: object) -> str | None:
    """Return a path-like or text value as text.

    Args:
        value: Audit argument.

    Returns:
        The text, or ``None`` when the value is not text or a path.

    """
    if isinstance(value, bytes):
        return value.decode(encoding="utf-8", errors="replace")
    if isinstance(value, str | PathLike):
        return fspath(path=value)
    return None


def _program_name(*, text: str) -> str:
    """Reduce a program path to its lower-case bare name.

    Args:
        text: Program as written by the caller.

    Returns:
        The name without directories or Windows executable suffix.

    """
    name: str = Constants.separator.split(string=text.strip())[-1].lower()
    for suffix in Constants.executable_suffixes:
        name = name.removesuffix(suffix)
    return name


def _temporary_executable(*, text: str) -> bool:
    """Return whether an explicit executable lives in the test sandbox.

    Args:
        text: Program as written by the caller.

    Returns:
        ``True`` for an explicit path below the sandbox home, sandbox
        temporary directory, or pytest's per-run temporary directory.

    """
    candidate: Path = Path(text)
    if candidate.parent == Path():
        return False
    resolved: Path = candidate.resolve()
    roots: tuple[Path, ...] = tuple(
        Path(value).resolve()
        for name in ("HOME", "TMPDIR")
        if (value := environ.get(name)) is not None
    )
    return any(resolved.is_relative_to(root) for root in roots) or (
        resolved.is_file()
        and any(part.startswith("pytest-of-") for part in resolved.parts)
    )


def _words(*, text: str) -> list[str]:
    """Return the program-like words of a shell command string.

    Args:
        text: Shell command line.

    Returns:
        Normalized words.

    """
    return [
        _program_name(text=word)
        for word in Constants.word.findall(string=text)
    ]


def _argument_programs(*, argv: object) -> list[str]:
    """Return the programs named by a process argument list.

    Args:
        argv: Argument list, or a command string on Windows shells.

    Returns:
        Normalized program names: the first element, plus every word when
        the first element is a shell.

    """
    if isinstance(argv, str | bytes):
        text: str | None = _text(value=argv)
        return [] if text is None else _words(text=text)
    if not isinstance(argv, list | tuple) or not argv:
        return []
    sequence: list[object] | tuple[object, ...] = cast(
        typ="list[object] | tuple[object, ...]",
        val=argv,
    )
    items: list[str] = [
        item
        for item in (_text(value=element) for element in sequence)
        if item is not None
    ]
    if not items:
        return []
    first: str = items[0]
    if _program_name(text=first) in Constants.shells:
        return [first, *(w for item in items[1:] for w in _words(text=item))]
    return [first]


def _programs(*, event: str, arguments: Sequence[object]) -> list[str]:
    """Return the program names an audit event is about to start.

    Args:
        event: Audit event name.
        arguments: Audit event arguments.

    Returns:
        Normalized program names; empty for unrelated events.

    """
    if event not in Constants.process_events:
        return []
    names: list[str] = []
    match event, tuple(arguments):
        case "subprocess.Popen", (executable, argv, *_):
            program: str | None = _text(value=executable)
            if program is not None:
                names.append(program)
            names.extend(_argument_programs(argv=argv))
        case "os.system", (command, *_):
            line: str | None = _text(value=command)
            names.extend([] if line is None else _words(text=line))
        case "os.spawn", (_, _, argv, *_):
            names.extend(_argument_programs(argv=argv))
        case "os.exec" | "os.posix_spawn", (_, argv, *_):
            names.extend(_argument_programs(argv=argv))
        case _:
            pass
    return names


@final
class CommandGuard:
    """Refuse to start the commands that change the real machine.

    The guard listens to the interpreter's audit events, so it sees
    ``subprocess``, ``os.system``, ``os.exec*`` and ``os.spawn*`` without
    wrapping any of them. An audit hook cannot be removed, so the hook is
    installed once per process and the guard is switched with ``arm`` and
    ``disarm``.
    """

    def __init__(self) -> None:
        """Create an armed guard that is not yet listening."""
        self._armed: bool = True
        self._installed: bool = False

    @property
    def armed(self) -> bool:
        """Return whether commands are currently refused.

        Returns:
            ``True`` while forbidden commands raise.

        """
        return self._armed

    def arm(self) -> None:
        """Start refusing commands."""
        self._armed = True

    def disarm(self) -> None:
        """Stop refusing commands (``real_machine`` tests only)."""
        self._armed = False

    def install(self) -> None:
        """Start listening to audit events; later calls do nothing."""
        if not self._installed:
            addaudithook(hook=self._hook)
            self._installed = True

    def check(self, *, event: str, arguments: Sequence[object]) -> None:
        """Raise when an audit event would start a forbidden command.

        Args:
            event: Audit event name.
            arguments: Audit event arguments.

        Raises:
            RealMachineAccessError: When the guard is armed and the event
                starts a command from the refusal list.

        """
        if not self._armed:
            return
        for program in _programs(event=event, arguments=arguments):
            name: str = _program_name(text=program)
            if (
                name in Constants.forbidden_commands
                and not _temporary_executable(text=program)
            ):
                msg: str = (
                    f"test tried to run {name!r} on the real machine; "
                    f"mark it {Constants.marker!r} and pass "
                    f"{Constants.option} only if that is intended"
                )
                raise RealMachineAccessError(msg)

    def _hook(self, event: str, arguments: tuple[object, ...]) -> None:
        """Audit hook entry point.

        Args:
            event: Audit event name.
            arguments: Audit event arguments.

        """
        self.check(event=event, arguments=arguments)


def _search_path(*, bin_dir: Path) -> str:
    """Compose the sandbox ``PATH``.

    Args:
        bin_dir: Sandbox ``bin`` directory, searched first.

    Returns:
        The interpreter directory, the directories of the programs the
        suite needs, and the minimal system directories.

    """
    entries: list[str] = [str(object=bin_dir)]
    entries.append(str(object=Path(executable).parent))
    for program in Constants.passthrough_programs:
        found: str | None = which(cmd=program)
        if found is not None:
            entries.append(str(object=Path(found).parent))
    system_root: str | None = environ.get("SYSTEMROOT")
    entries.extend(
        [str(object=Path(system_root) / "System32")]
        if system_root
        else ["/usr/bin", "/bin"],
    )
    return pathsep.join(dict.fromkeys(entries))


def create_sandbox(*, root: Path) -> Mapping[str, str]:
    """Create a throwaway machine and name the variables that point at it.

    Args:
        root: Empty directory that becomes the sandbox.

    Returns:
        Environment variables to set for the duration of one test.

    """
    folders: dict[str, Path] = {
        "HOME": root / "home",
        "XDG_CONFIG_HOME": root / "config",
        "XDG_DATA_HOME": root / "data",
        "XDG_CACHE_HOME": root / "cache",
        "XDG_STATE_HOME": root / "state",
        "APPDATA": root / "appdata" / "Roaming",
        "LOCALAPPDATA": root / "appdata" / "Local",
        "TMPDIR": root / "tmp",
        "SANDBOX_BIN": root / "bin",
    }
    for folder in folders.values():
        folder.mkdir(parents=True, exist_ok=True)
    variables: dict[str, str] = {
        name: str(object=folder) for name, folder in folders.items()
    }
    variables["USERPROFILE"] = variables["HOME"]
    variables["PATH"] = _search_path(bin_dir=folders["SANDBOX_BIN"])
    _ = variables.pop("SANDBOX_BIN")
    return variables


def machine_snapshot(*, root: Path) -> Mapping[str, str]:
    """Describe every entry below ``root`` so two states can be compared.

    Args:
        root: Directory to describe; a missing directory is empty.

    Returns:
        Relative POSIX path to ``dir``, ``link:<target>`` or the file's
        SHA-256.

    """
    rows: dict[str, str] = {}
    if not root.is_dir():
        return rows
    for path in sorted(root.rglob(pattern="*")):
        key: str = path.relative_to(root).as_posix()
        if path.is_symlink():
            rows[key] = f"link:{path.readlink().as_posix()}"
        elif path.is_dir():
            rows[key] = "dir"
        elif path.is_file():
            rows[key] = hash_file(path=path)
        else:
            rows[key] = "special"
    return rows


def add_real_machine_option(*, parser: pytest.Parser) -> None:
    """Register the opt-in flag for ``real_machine`` tests.

    Args:
        parser: Pytest argument parser.

    """
    parser.addoption(
        Constants.option,
        action="store_true",
        default=False,
        help="run tests marked real_machine against the real machine",
    )


def register_real_machine_marker(*, config: pytest.Config) -> None:
    """Declare the ``real_machine`` marker.

    Args:
        config: Pytest configuration.

    """
    config.addinivalue_line(
        name="markers",
        line=(
            f"{Constants.marker}: runs real commands; needs {Constants.option}"
        ),
    )


def skip_real_machine_tests(
    *,
    config: pytest.Config,
    items: Sequence[pytest.Item],
) -> None:
    """Skip ``real_machine`` tests unless the owner opted in.

    Args:
        config: Pytest configuration.
        items: Collected tests.

    """
    if config.getoption(name=Constants.option):
        return
    skip: pytest.MarkDecorator = pytest.mark.skip(
        reason=f"needs {Constants.option}",
    )
    for item in items:
        if item.get_closest_marker(name=Constants.marker) is not None:
            item.add_marker(marker=skip)
