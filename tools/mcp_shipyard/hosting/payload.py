# Copyright (c) 2026 Project contributors.
"""Stage the broker's installable payload.

The payload is exactly the repository source the broker imports: the
stager follows import statements from the entry module and copies only
those files, so it cannot drift from the code and never drags in the rest
of the repository. Third-party imports found on the way are written to a
``requirements.txt`` using the constraints from ``pyproject.toml``.
"""

from __future__ import annotations

from ast import Import, ImportFrom, Module, parse, walk
from dataclasses import dataclass
from re import Match, match
from shutil import copy2
from sys import stdlib_module_names
from tomllib import loads
from typing import TYPE_CHECKING, Final, cast, final

if TYPE_CHECKING:
    from pathlib import Path


@final
class Constants:
    """Fixed values of the payload stager.

    Attributes:
        local_roots: Top-level packages that are repository source.
        extra_requirements: Runtime packages no import statement shows.
        requirements_name: File listing the third-party requirements.
        requirement_pattern: Splits a requirement into name and constraint.
        distributions: Distribution names that differ from the import name.

    """

    local_roots: Final[frozenset[str]] = frozenset(
        {"mcp", "tools", "hook", "mcp_shipyard"},
    )
    extra_requirements: Final[tuple[str, ...]] = ("python-multipart",)
    requirements_name: Final[str] = "requirements.txt"
    requirement_pattern: Final[str] = r"^\s*([A-Za-z0-9_.-]+)\s*(.*)$"
    distributions: Final[dict[str, str]] = {"pil": "pillow"}


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class StagedPayload:
    """What was staged.

    Attributes:
        files: Repository-relative POSIX paths copied, sorted.
        requirements: Requirement lines written, sorted.

    """

    files: tuple[str, ...]
    requirements: tuple[str, ...]


def stage_payload(
    *,
    repo: Path,
    destination: Path,
    entry: str,
) -> StagedPayload:
    """Copy the broker's source closure into a directory.

    Args:
        repo: Repository root holding the ``mcp`` and ``tools`` packages.
        destination: Directory to stage into; created when missing.
        entry: Trusted application entry module selected by the operator.

    Returns:
        The files and requirements staged.

    """
    local: set[str] = set()
    foreign: set[str] = set()
    pending: list[str] = [entry]
    while pending:
        name: str = pending.pop()
        if name in local:
            continue
        source: Path | None = _locate(repo=repo, module=name)
        if source is None:
            continue
        local.add(name)
        pending.extend(_parents(module=name))
        for target in _imports(source=source, module=name):
            root: str = target.split(sep=".")[0]
            if root in Constants.local_roots:
                pending.append(target)
            elif root not in stdlib_module_names and root != "__future__":
                foreign.add(root)
    files: list[str] = []
    for name in sorted(local):
        source = _locate(repo=repo, module=name)
        if source is None:
            continue
        relative: str = (
            source.relative_to(repo / "tools").as_posix()
            if name.split(sep=".")[0] == "mcp_shipyard"
            else source.relative_to(repo).as_posix()
        )
        target_path: Path = destination / relative
        target_path.parent.mkdir(parents=True, exist_ok=True)
        _ = copy2(src=source, dst=target_path)
        files.append(relative)
        if source.name == "__init__.py":
            files.extend(
                _resources(
                    source=source.parent,
                    destination=target_path.parent,
                    root=destination,
                ),
            )
    requirements: tuple[str, ...] = _requirements(repo=repo, names=foreign)
    destination.mkdir(parents=True, exist_ok=True)
    _ = (destination / Constants.requirements_name).write_text(
        data="\n".join(requirements) + "\n",
        encoding="utf-8",
    )
    return StagedPayload(files=tuple(sorted(files)), requirements=requirements)


def _locate(*, repo: Path, module: str) -> Path | None:
    """Find the source file of a repository module.

    Args:
        repo: Repository root.
        module: Dotted module name.

    Returns:
        The ``.py`` file or package ``__init__``, or ``None`` when the
        name is not a module (for example an imported class).

    """
    root: Path = (
        repo / "tools"
        if module.split(maxsplit=1, sep=".")[0] == ("mcp_shipyard")
        else repo
    )
    base: Path = root.joinpath(*module.split(sep="."))
    plain: Path = base.with_suffix(suffix=".py")
    package: Path = base / "__init__.py"
    if plain.is_file():
        return plain
    return package if package.is_file() else None


def _parents(*, module: str) -> list[str]:
    """List the enclosing packages of a module.

    Args:
        module: Dotted module name.

    Returns:
        Every proper dotted prefix, which Python imports first.

    """
    parts: list[str] = module.split(sep=".")
    return [".".join(parts[:end]) for end in range(1, len(parts))]


def _imports(*, source: Path, module: str) -> set[str]:
    """Collect the modules a source file may import.

    Args:
        source: The file to read.
        module: Its dotted name.

    Returns:
        Candidate dotted names, absolute; names that are not modules are
        filtered out later by :func:`_locate`.

    """
    tree: Module = parse(source=source.read_text(encoding="utf-8"))
    is_package: bool = source.name == "__init__.py"
    package: list[str] = (
        module.split(sep=".") if is_package else module.split(sep=".")[:-1]
    )
    found: set[str] = set()
    for node in walk(node=tree):
        if isinstance(node, Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ImportFrom):
            if node.level:
                anchor: list[str] = package[: len(package) - node.level + 1]
                tail: list[str] = [node.module] if node.module else []
                base: str = ".".join([*anchor, *tail])
            else:
                base = node.module or ""
            if not base:
                continue
            found.add(base)
            found.update(f"{base}.{alias.name}" for alias in node.names)
    return found


def _requirements(*, repo: Path, names: set[str]) -> tuple[str, ...]:
    """Turn imported distribution names into requirement lines.

    Args:
        repo: Repository root holding ``pyproject.toml``.
        names: Third-party top-level import names.

    Returns:
        Sorted requirement lines, constrained like ``pyproject.toml``
        where it declares them.

    """
    declared: dict[str, str] = {}
    pyproject: Path = repo / "pyproject.toml"
    if pyproject.is_file():
        document: dict[str, object] = loads(
            pyproject.read_text(encoding="utf-8"),
        )
        project: object = document.get("project")
        listed: object = (
            cast(typ="dict[str, object]", val=project).get("dependencies")
            if isinstance(project, dict)
            else None
        )
        entries: list[object] = (
            cast(typ="list[object]", val=listed)
            if isinstance(listed, list)
            else []
        )
        for entry in entries:
            found: Match[str] | None = (
                match(pattern=Constants.requirement_pattern, string=entry)
                if isinstance(entry, str)
                else None
            )
            if found is not None:
                declared[found.group(1).lower().replace("_", "-")] = str(
                    object=entry,
                )
    wanted: set[str] = {
        Constants.distributions.get(key, key)
        for key in (
            name.lower().replace("_", "-")
            for name in (*names, *Constants.extra_requirements)
        )
    }
    return tuple(sorted(declared.get(name, name) for name in wanted))


def _resources(*, source: Path, destination: Path, root: Path) -> list[str]:
    """Copy explicit template and resource directories of a visited package.

    Args:
        source: Canonical package directory.
        destination: Staged package directory.
        root: Staging root for the relative manifest.

    Returns:
        Copied resource paths relative to the staging root.

    """
    copied: list[str] = []
    for folder in ("templates", "resources"):
        directory: Path = source / folder
        if not directory.is_dir() or directory.is_symlink():
            continue
        for path in sorted(directory.rglob(pattern="*")):
            if not path.is_file() or path.is_symlink():
                continue
            relative: Path = path.relative_to(source)
            target: Path = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            _ = copy2(src=path, dst=target)
            copied.append(target.relative_to(root).as_posix())
    return copied
