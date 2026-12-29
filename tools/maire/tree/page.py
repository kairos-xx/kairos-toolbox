# Copyright (c) 2026 Project contributors.
"""Pages and transitions in a declarative installer wizard."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .expr import Expr
    from .field import Field


@dataclass(frozen=True, slots=True, kw_only=True)
class Transition:
    """One ordered route from a page.

    Attributes:
        to: Destination page, or ``None`` to finish.
        when: Condition for taking this route; ``None`` is unconditional.

    """

    to: str | None
    when: Expr | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class Page:
    """One step in an installer wizard.

    Attributes:
        id: Stable page identifier.
        title: Visible page heading.
        fields: Controls in reading and focus order.
        transitions: Candidate routes in evaluation order.
        action: Outcome-specific primary action label, or ``None`` while a
            renderer reports progress.

    """

    id: str
    title: str
    fields: tuple[Field, ...]
    transitions: tuple[Transition, ...]
    action: str | None = None

    def __post_init__(self) -> None:
        """Validate page identity and field ordering.

        Raises:
            ValueError: When identifiers are empty or repeated, or when the
                page cannot advance or finish.

        """
        if not self.id or not self.title:
            msg: str = "page id and title must be non-empty"
            raise ValueError(msg)
        if self.action is not None and not self.action.strip():
            msg = f"{self.id}: action label must be non-empty"
            raise ValueError(msg)
        field_ids: tuple[str, ...] = tuple(field.id for field in self.fields)
        if len(field_ids) != len(set(field_ids)):
            msg = f"{self.id}: field ids must be unique"
            raise ValueError(msg)
        if not self.transitions:
            msg = f"{self.id}: at least one transition is required"
            raise ValueError(msg)
