# Copyright (c) 2026 Project contributors.
"""The answers a user gave to the wizard, or an answers file supplied."""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping
type AnswerValue = str | bool | tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class Answers:
    """Map of field id to a typed value, frozen at creation.

    Attributes:
        values: Answers by field id. Copied on creation, so later changes to
            the caller's mapping are not seen.

    """

    values: Mapping[str, AnswerValue]

    def get(self, *, field_id: str) -> AnswerValue | None:
        """Return the answer for a field.

        Args:
            field_id: Field identifier from the wizard tree.

        Returns:
            The answer, or ``None`` when the field was not answered.

        """
        return self.values.get(field_id)

    def __post_init__(self) -> None:
        """Replace the caller's mapping with a read-only copy."""
        object.__setattr__(
            self,
            "values",
            MappingProxyType(mapping=dict(self.values)),
        )
