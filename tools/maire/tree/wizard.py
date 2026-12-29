# Copyright (c) 2026 Project contributors.
"""Validation and traversal of declarative installer wizards."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .expr import evaluate

if TYPE_CHECKING:
    from maire.model import Answers, AnswerValue

    from .field import Field
    from .page import Page


class WizardError(ValueError):
    """Raised when a wizard tree is invalid or addressed incorrectly."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Wizard:
    """A complete renderer-independent wizard.

    Attributes:
        start: Identifier of the first page.
        pages: Pages in stable export order.

    """

    start: str
    pages: tuple[Page, ...]

    def page(self, *, page_id: str) -> Page:
        """Return a page by identifier.

        Args:
            page_id: Page to find.

        Returns:
            Matching page.

        Raises:
            WizardError: When the identifier is not in this wizard.

        """
        for page in self.pages:
            if page.id == page_id:
                return page
        msg: str = f"unknown wizard page {page_id!r}"
        raise WizardError(msg)

    def next_page(self, *, current: str, answers: Answers) -> str | None:
        """Select the first matching transition from a page.

        Args:
            current: Current page identifier.
            answers: Answers collected so far.

        Returns:
            Next page identifier, or ``None`` when the flow finishes or no
            route matches.

        """
        for transition in self.page(page_id=current).transitions:
            if transition.when is None or evaluate(
                expr=transition.when,
                answers=answers,
            ):
                return transition.to
        return None

    def visible_fields(
        self,
        *,
        page_id: str,
        answers: Answers,
    ) -> tuple[Field, ...]:
        """Return fields currently visible on a page in focus order.

        Args:
            page_id: Page to inspect.
            answers: Answers collected so far.

        Returns:
            Visible fields in declaration order.

        """
        return tuple(
            field
            for field in self.page(page_id=page_id).fields
            if field.visible_when is None
            or evaluate(expr=field.visible_when, answers=answers)
        )

    def validate(self, *, page_id: str, answers: Answers) -> tuple[str, ...]:
        """Validate visible and enabled fields on one page.

        Args:
            page_id: Page whose answers are being submitted.
            answers: Current answers.

        Returns:
            Human-readable issues in field order; empty when valid.

        """
        issues: list[str] = []
        for field in self.visible_fields(page_id=page_id, answers=answers):
            if field.enabled_when is not None and not evaluate(
                expr=field.enabled_when,
                answers=answers,
            ):
                continue
            value: AnswerValue | None = answers.get(field_id=field.id)
            if value is None:
                value = field.default
            issue: str | None = _field_issue(field=field, value=value)
            if issue is not None:
                issues.append(issue)
        return tuple(issues)

    def __post_init__(self) -> None:
        """Validate page identity and transition targets.

        Raises:
            WizardError: When the graph contains a dangling reference or
                repeated page identifier.

        """
        page_ids: tuple[str, ...] = tuple(page.id for page in self.pages)
        if not self.pages or self.start not in page_ids:
            msg: str = f"wizard start page {self.start!r} does not exist"
            raise WizardError(msg)
        if len(page_ids) != len(set(page_ids)):
            msg = "wizard page ids must be unique"
            raise WizardError(msg)
        targets: tuple[str, ...] = tuple(
            transition.to
            for page in self.pages
            for transition in page.transitions
            if transition.to is not None
        )
        unknown: tuple[str, ...] = tuple(
            target for target in targets if target not in page_ids
        )
        if unknown:
            msg = f"wizard transition targets do not exist: {unknown}"
            raise WizardError(msg)


def _field_issue(*, field: Field, value: AnswerValue | None) -> str | None:
    """Return the first validation issue for one active field.

    Args:
        field: Field under validation.
        value: Answer or field default.

    Returns:
        Human-readable issue, or ``None`` when valid.

    """
    if field.kind in ("info", "summary", "progress") or value is None:
        return (
            f"{field.label}: an answer is required"
            if field.required
            and field.kind not in ("info", "summary", "progress")
            else None
        )
    if field.required and (
        (isinstance(value, str | tuple) and not value)
        or (field.kind == "checkbox" and value is not True)
    ):
        return f"{field.label}: an answer is required"
    type_issue: str | None = _type_issue(field=field, value=value)
    return (
        type_issue
        if type_issue is not None
        else _path_issue(field=field, value=value)
    )


def _type_issue(*, field: Field, value: AnswerValue) -> str | None:
    """Return a control-type mismatch.

    Args:
        field: Field under validation.
        value: Non-missing answer.

    Returns:
        Type issue, or ``None`` when the value fits the control.

    """
    if field.kind == "checkbox" and not isinstance(value, bool):
        return f"{field.label}: expected yes or no"
    if field.kind == "checklist" and not isinstance(value, tuple):
        return f"{field.label}: expected a list of choices"
    if field.kind in ("choice", "path", "text") and not isinstance(value, str):
        return f"{field.label}: expected text"
    return None


def _path_issue(*, field: Field, value: AnswerValue) -> str | None:
    """Return a filesystem-path constraint failure.

    Args:
        field: Field under validation.
        value: Type-checked answer.

    Returns:
        Path issue, or ``None`` when no path check applies or it passes.

    """
    if field.kind != "path" or not isinstance(value, str):
        return None
    path: Path = Path(value).expanduser()
    if field.must_exist and not path.exists():
        return f"{field.label}: path does not exist: {value}"
    if field.path_kind == "file" and path.exists() and not path.is_file():
        return f"{field.label}: expected a file: {value}"
    if field.path_kind == "dir" and path.exists() and not path.is_dir():
        return f"{field.label}: expected a directory: {value}"
    return None
