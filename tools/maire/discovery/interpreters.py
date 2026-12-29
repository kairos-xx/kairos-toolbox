# Copyright (c) 2026 Project contributors.
"""Discover supported Python interpreters from injected machine facts."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal, final

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from .environment import Environment
type InterpreterSource = Literal["path", "uv", "pyenv", "conda", "system"]
type Version = tuple[int, int, int]
type Candidate = tuple[Path, InterpreterSource]


@final
class Constants:
    """Group interpreter discovery constants.

    Attributes:
        minimum_version: Oldest supported Python version.
        source_order: Tie-break order for equally new interpreters.

    """

    minimum_version: Final[Version] = (3, 13, 0)
    source_order: Final[dict[InterpreterSource, int]] = {
        "path": 0,
        "uv": 1,
        "pyenv": 2,
        "conda": 3,
        "system": 4,
    }


@dataclass(frozen=True, slots=True, kw_only=True)
class Interpreter:
    """One discovered supported Python interpreter.

    Attributes:
        path: Interpreter executable.
        version: Three-part Python version.
        source: Layout that discovered the executable first.

    """

    path: Path
    version: Version
    source: InterpreterSource


def discover_interpreters(
    *,
    environment: Environment,
    probe: Callable[[Path], Version | None],
) -> tuple[Interpreter, ...]:
    """Discover supported interpreters in deterministic newest-first order.

    Args:
        environment: Injected machine snapshot.
        probe: Boundary that returns an interpreter's version.

    Returns:
        Deduplicated Python 3.13+ interpreters, newest first.

    """
    seen: set[str] = set()
    found: list[Interpreter] = []
    for path, source in _candidates(environment=environment):
        identity: str = (
            str(object=path).casefold()
            if environment.system == "windows"
            else str(object=path)
        )
        if identity in seen:
            continue
        seen.add(identity)
        version: Version | None = probe(path)
        if version is not None and version >= Constants.minimum_version:
            found.append(
                Interpreter(path=path, version=version, source=source),
            )
    return tuple(sorted(found, key=_sort_key))


def _sort_key(interpreter: Interpreter) -> tuple[int, int, int, int, str]:
    """Return the stable newest-first interpreter sort key.

    Args:
        interpreter: Discovered interpreter.

    Returns:
        Negative version, source priority and path.

    """
    major, minor, patch = interpreter.version
    return (
        -major,
        -minor,
        -patch,
        Constants.source_order[interpreter.source],
        str(object=interpreter.path),
    )


def _candidates(*, environment: Environment) -> tuple[Candidate, ...]:
    """Return every supported-layout candidate in ownership order.

    Args:
        environment: Injected machine snapshot.

    Returns:
        Candidate executable and source pairs.

    """
    return (
        *_path_candidates(environment=environment),
        *_uv_candidates(environment=environment),
        *_pyenv_candidates(environment=environment),
        *_conda_candidates(environment=environment),
        *_system_candidates(environment=environment),
    )


def _path_candidates(*, environment: Environment) -> tuple[Candidate, ...]:
    """Return candidates from the injected command path.

    Args:
        environment: Injected machine snapshot.

    Returns:
        PATH candidates in lookup order.

    """
    names: tuple[str, ...] = (
        ("python.exe", "python3.exe")
        if environment.system == "windows"
        else ("python3", "python")
    )
    return tuple(
        (directory / name, "path")
        for directory in environment.path_entries
        for name in names
    )


def _uv_candidates(*, environment: Environment) -> tuple[Candidate, ...]:
    """Return candidates managed by uv.

    Args:
        environment: Injected machine snapshot.

    Returns:
        uv candidates in path order.

    """
    root: Path = environment.home / ".local/share/uv/python"
    pattern: str = (
        "*/python.exe" if environment.system == "windows" else "*/bin/python3"
    )
    return _tagged(
        paths=sorted(root.glob(pattern=pattern), key=str),
        source="uv",
    )


def _pyenv_candidates(*, environment: Environment) -> tuple[Candidate, ...]:
    """Return candidates managed by pyenv.

    Args:
        environment: Injected machine snapshot.

    Returns:
        pyenv candidates in path order.

    """
    root: Path = environment.home / ".pyenv/versions"
    pattern: str = (
        "*/python.exe" if environment.system == "windows" else "*/bin/python"
    )
    return _tagged(
        paths=sorted(root.glob(pattern=pattern), key=str),
        source="pyenv",
    )


def _conda_candidates(*, environment: Environment) -> tuple[Candidate, ...]:
    """Return candidates managed by conda distributions.

    Args:
        environment: Injected machine snapshot.

    Returns:
        Active, base and named-environment candidates.

    """
    roots: tuple[Path, ...] = (
        environment.home / "miniconda3",
        environment.home / "anaconda3",
    )
    configured: str | None = environment.variables.get("CONDA_PREFIX")
    prefixes: tuple[Path, ...] = (
        *((Path(configured),) if configured else ()),
        *roots,
        *(
            prefix
            for root in roots
            for prefix in sorted(root.glob(pattern="envs/*"), key=str)
        ),
    )
    suffix: Path = (
        Path("python.exe")
        if environment.system == "windows"
        else Path("bin/python")
    )
    return tuple((prefix / suffix, "conda") for prefix in prefixes)


def _system_candidates(*, environment: Environment) -> tuple[Candidate, ...]:
    """Return conventional system interpreter locations.

    Args:
        environment: Injected machine snapshot.

    Returns:
        Conventional candidates for the target operating system.

    """
    if environment.system == "windows":
        local: Path = Path(
            environment.variables.get(
                "LOCALAPPDATA",
                str(object=environment.home / "AppData/Local"),
            ),
        )
        return _tagged(
            paths=sorted(
                (local / "Programs/Python").glob(pattern="*/python.exe"),
                key=str,
            ),
            source="system",
        )
    paths: tuple[Path, ...] = (
        Path("/opt/homebrew/bin/python3"),
        Path("/usr/local/bin/python3"),
        Path("/usr/bin/python3"),
    )
    return _tagged(paths=paths, source="system")


def _tagged(
    *,
    paths: Iterable[Path],
    source: InterpreterSource,
) -> tuple[Candidate, ...]:
    """Attach one source to an iterable of candidate paths.

    Args:
        paths: Candidate executable paths.
        source: Layout that owns the candidates.

    Returns:
        Tagged candidates in input order.

    """
    return tuple((path, source) for path in paths)
