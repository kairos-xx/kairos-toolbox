"""Public renderer contract shared by terminal and graphical front ends."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Mapping

    from maire.model import Answers
    from maire.tree import Field, Page


@dataclass(frozen=True, slots=True, kw_only=True)
class Choice:
    """A value and label exposed by a runtime choice provider.

    Attributes:
        value: Answer value stored when the option is selected.
        label: Human-readable option text.

    """

    value: str
    label: str


class Renderer(Protocol):
    """Render wizard pages and observable installation progress."""

    def show_page(
        self,
        *,
        page: Page,
        fields: tuple[Field, ...],
        answers: Answers,
        choices: Mapping[str, tuple[Choice, ...]],
    ) -> Answers:
        """Show one page and return the updated answers.

        Args:
            page: Declarative page.
            fields: Fields currently visible on the page.
            answers: Answers already collected.
            choices: Runtime choices by provider name.

        Returns:
            A new immutable answer set.

        """
        ...

    def progress(self, *, label: str, fraction: float) -> None:
        """Show honest progress from zero through one.

        Args:
            label: Concrete work currently running.
            fraction: Honest completed fraction from zero through one.

        """
        ...

    def finish(self, *, message: str, success: bool) -> None:
        """Show an explicit successful or failed terminal state.

        Args:
            message: Outcome and recovery guidance.
            success: Whether the operation completed.

        """
        ...
