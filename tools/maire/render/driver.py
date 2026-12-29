"""Drive every declarative wizard through a renderer."""

from __future__ import annotations

from typing import TYPE_CHECKING

from maire.model import Answers

if TYPE_CHECKING:
    from collections.abc import Mapping

    from maire.tree import Wizard
    from maire.tree.page import Page

    from .protocol import Choice, Renderer


def drive(
    *,
    wizard: Wizard,
    renderer: Renderer,
    choices: Mapping[str, tuple[Choice, ...]],
    initial: Answers | None = None,
    stop_before: str | None = None,
) -> Answers:
    """Traverse a wizard and collect every active answer.

    Args:
        wizard: Validated declarative graph.
        renderer: Terminal, scripted, or PySide renderer.
        choices: Runtime provider results by field provider id.
        initial: Answers supplied by a previous graph.
        stop_before: Page id that marks execution owned by the controller.

    Returns:
        Complete immutable answers when the graph finishes.

    Raises:
        ValueError: When a renderer returns invalid answers three times.

    """
    answers: Answers = initial or Answers(values={})
    page_id: str | None = wizard.start
    while page_id is not None:
        if page_id == stop_before:
            break
        page: Page = wizard.page(page_id=page_id)
        issues: tuple[str, ...] = ()
        for _attempt in range(3):
            answers = renderer.show_page(
                page=page,
                fields=wizard.visible_fields(page_id=page_id, answers=answers),
                answers=answers,
                choices=choices,
            )
            issues = wizard.validate(page_id=page_id, answers=answers)
            if not issues:
                break
        if issues:
            msg: str = "; ".join(issues)
            raise ValueError(msg)
        page_id = wizard.next_page(current=page_id, answers=answers)
    return answers
