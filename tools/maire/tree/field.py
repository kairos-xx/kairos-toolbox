# Copyright (c) 2026 Project contributors.
"""Fields in the portable installer wizard vocabulary."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from maire.model import AnswerValue

    from .expr import Expr
type FieldKind = Literal[
    "checkbox",
    "checklist",
    "choice",
    "path",
    "text",
    "info",
    "summary",
    "progress",
]
type PathKind = Literal["file", "dir"]


@dataclass(frozen=True, slots=True, kw_only=True)
class Field:
    """One renderer-independent wizard control.

    Attributes:
        id: Stable answer identifier.
        kind: Control from the shared renderer vocabulary.
        label: Visible, accessible control label.
        default: Value used when the user has not answered.
        visible_when: Condition that progressively reveals this field.
        enabled_when: Condition that enables this field.
        choices: Runtime choice-provider identifier.
        path_kind: Whether a path selects a file or directory.
        must_exist: Whether a selected path must already exist.
        required: Whether the active field needs an answer.

    """

    id: str
    kind: FieldKind
    label: str
    default: AnswerValue | None = None
    visible_when: Expr | None = None
    enabled_when: Expr | None = None
    choices: str | None = None
    path_kind: PathKind | None = None
    must_exist: bool = False
    required: bool = False

    def __post_init__(self) -> None:
        """Validate renderer-independent field invariants.

        Raises:
            ValueError: When the field cannot be rendered consistently.

        """
        if not self.id or not self.label:
            msg: str = "field id and label must be non-empty"
            raise ValueError(msg)
        if self.kind in ("choice", "checklist") and self.choices is None:
            msg = f"{self.id}: {self.kind} requires a choice provider"
            raise ValueError(msg)
        if self.kind == "path" and self.path_kind is None:
            msg = f"{self.id}: path field requires path_kind"
            raise ValueError(msg)
        if self.kind != "path" and (
            self.path_kind is not None or self.must_exist
        ):
            msg = f"{self.id}: path options require a path field"
            raise ValueError(msg)
