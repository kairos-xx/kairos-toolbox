# Copyright (c) 2026 Project contributors.
"""Discover supported VS Code-compatible editor installations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, final

if TYPE_CHECKING:
    from pathlib import Path

    from .environment import Environment
type Product = tuple[str, str, tuple[str, ...], str]


@final
class Constants:
    """Group the editor table shared with existing plugin installers.

    Attributes:
        products: Supported editors as identifier, label, command names and
            user-home-relative extension directory.

    """

    products: Final[tuple[Product, ...]] = (
        ("code", "Visual Studio Code", ("code",), ".vscode/extensions"),
        (
            "code-insiders",
            "Visual Studio Code Insiders",
            ("code-insiders",),
            ".vscode-insiders/extensions",
        ),
        (
            "vscodium",
            "VSCodium",
            ("codium", "vscodium"),
            ".vscode-oss/extensions",
        ),
        ("cursor", "Cursor", ("cursor",), ".cursor/extensions"),
        ("windsurf", "Windsurf", ("windsurf",), ".windsurf/extensions"),
        ("devin", "Devin", ("devin",), ".devin/extensions"),
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class Editor:
    """One discovered VS Code-compatible editor.

    Attributes:
        identifier: Stable editor identifier.
        label: Human-readable product name.
        command: Discovered command executable, when available.
        extensions: User extension directory, when known.

    """

    identifier: str
    label: str
    command: str | None
    extensions: Path | None


def discover_editors(*, environment: Environment) -> tuple[Editor, ...]:
    """Discover supported editors in stable product order.

    Args:
        environment: Injected machine snapshot.

    Returns:
        Editors with a command or existing product directory.

    """
    found: list[Editor] = []
    for identifier, label, commands, relative in Constants.products:
        command: str | None = _command(names=commands, environment=environment)
        extensions: Path = environment.home / relative
        if command is not None or extensions.parent.exists():
            found.append(
                Editor(
                    identifier=identifier,
                    label=label,
                    command=command,
                    extensions=extensions,
                ),
            )
    return tuple(found)


def _command(
    *,
    names: tuple[str, ...],
    environment: Environment,
) -> str | None:
    """Find the first command executable in the injected path.

    Args:
        names: Product command names in preference order.
        environment: Injected machine snapshot.

    Returns:
        Command path, or ``None`` when absent.

    """
    suffixes: tuple[str, ...] = (
        ("", ".exe", ".cmd", ".bat")
        if environment.system == "windows"
        else ("",)
    )
    return next(
        (
            str(object=candidate)
            for name in names
            for directory in environment.path_entries
            for suffix in suffixes
            if (candidate := directory / f"{name}{suffix}").is_file()
        ),
        None,
    )
