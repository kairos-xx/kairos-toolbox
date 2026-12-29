# Copyright (c) 2026 Project contributors.
"""Injected machine facts used by discovery and installation."""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path
type System = Literal["linux", "macos", "windows"]


@dataclass(frozen=True, slots=True, kw_only=True)
class Environment:
    """A deterministic snapshot of machine facts.

    Attributes:
        home: User home directory.
        path_entries: Command-search directories in lookup order.
        system: Normalized operating-system name.
        variables: Environment variables needed by discovery.

    """

    home: Path
    path_entries: tuple[Path, ...]
    system: System
    variables: Mapping[str, str]

    def __post_init__(self) -> None:
        """Freeze the caller-owned variables mapping."""
        object.__setattr__(
            self,
            "variables",
            MappingProxyType(mapping=dict(self.variables)),
        )
