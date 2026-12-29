# Copyright (c) 2026 Project contributors.
"""Tests for the renderer-independent maire wizard trees."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from maire.model import Answers
from maire.tree import (
    Eq,
    Field,
    Page,
    Transition,
    Wizard,
    WizardError,
    plugin_wizard,
    tool_wizard,
    uninstall_wizard,
)

from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


def _walk(*, wizard: Wizard, answers: Answers) -> tuple[str, ...]:
    """Follow one answer path until the wizard ends.

    Args:
        wizard: Wizard under test.
        answers: Answers that select conditional transitions.

    Returns:
        Page identifiers in visit order.

    Raises:
        AssertionError: When a path cycles.

    """
    current: str | None = wizard.start
    visited: list[str] = []
    while current is not None:
        check(
            condition=current not in visited,
            reason=f"wizard path cycles at {current}",
        )
        visited.append(current)
        current = wizard.next_page(current=current, answers=answers)
    return tuple(visited)


def test_tool_wizard_default_path_ends_at_done() -> None:
    """The ordinary tool install visits every intended step once."""
    expect(
        actual=_walk(
            wizard=tool_wizard(),
            answers=Answers(
                values={
                    "aliases": True,
                    "interpreter_choice": "auto",
                    "scope": "user",
                },
            ),
        ),
        expected=(
            "welcome",
            "scope",
            "interpreter",
            "aliases",
            "components",
            "summary",
            "progress",
            "done",
        ),
    )


def test_interpreter_path_field_only_when_browse() -> None:
    """Progressive disclosure shows the path only for Browse."""
    wizard: Wizard = tool_wizard()
    auto_ids: tuple[str, ...] = tuple(
        field.id
        for field in wizard.visible_fields(
            page_id="interpreter",
            answers=Answers(values={"interpreter_choice": "auto"}),
        )
    )
    browse_ids: tuple[str, ...] = tuple(
        field.id
        for field in wizard.visible_fields(
            page_id="interpreter",
            answers=Answers(values={"interpreter_choice": "browse"}),
        )
    )
    check(
        condition="interpreter" not in auto_ids,
        reason=f"path leaked into automatic choice: {auto_ids}",
    )
    check(
        condition="interpreter" in browse_ids,
        reason=f"browse did not reveal the path: {browse_ids}",
    )


def test_plugin_wizard_skips_interpreter() -> None:
    """An editor extension never asks for a Python interpreter."""
    pages: tuple[str, ...] = _walk(
        wizard=plugin_wizard(),
        answers=Answers(values={"editors": ("code",), "scope": "user"}),
    )
    expect(
        actual=pages,
        expected=(
            "welcome",
            "scope",
            "editors",
            "summary",
            "progress",
            "done",
        ),
    )
    check(
        condition="interpreter" not in pages,
        reason=f"plugin path unexpectedly contains an interpreter: {pages}",
    )


def test_validate_reports_missing_required_and_nonexistent_path(
    tmp_path: Path,
) -> None:
    """Visible required fields and path constraints produce clear errors.

    Args:
        tmp_path: Pytest temporary directory.

    """
    wizard: Wizard = tool_wizard()
    missing: tuple[str, ...] = wizard.validate(
        page_id="interpreter",
        answers=Answers(values={"interpreter_choice": "browse"}),
    )
    check(
        condition=any("Python executable" in issue for issue in missing),
        reason=f"missing path was not reported: {missing}",
    )
    absent: Path = tmp_path / "missing-python"
    nonexistent: tuple[str, ...] = wizard.validate(
        page_id="interpreter",
        answers=Answers(
            values={
                "interpreter_choice": "browse",
                "interpreter": str(object=absent),
            },
        ),
    )
    check(
        condition=any("does not exist" in issue for issue in nonexistent),
        reason=f"nonexistent path was not reported: {nonexistent}",
    )
    executable: Path = tmp_path / "python"
    executable.write_bytes(data=b"")
    expect(
        actual=wizard.validate(
            page_id="interpreter",
            answers=Answers(
                values={
                    "interpreter_choice": "browse",
                    "interpreter": str(object=executable),
                },
            ),
        ),
        expected=(),
    )


def test_hidden_required_field_is_not_validated() -> None:
    """A progressively disclosed field is required only while visible."""
    expect(
        actual=tool_wizard().validate(
            page_id="interpreter",
            answers=Answers(values={"interpreter_choice": "auto"}),
        ),
        expected=(),
    )


def test_field_rejects_inconsistent_renderer_contracts() -> None:
    """Fields fail early when a renderer could not represent them."""
    with pytest.raises(expected_exception=ValueError, match="non-empty"):
        _ = Field(id="", kind="text", label="Name")
    with pytest.raises(expected_exception=ValueError, match="choice provider"):
        _ = Field(id="editor", kind="choice", label="Editor")
    with pytest.raises(expected_exception=ValueError, match="path_kind"):
        _ = Field(id="python", kind="path", label="Python")
    with pytest.raises(expected_exception=ValueError, match="path options"):
        _ = Field(id="name", kind="text", label="Name", path_kind="file")


def test_page_rejects_invalid_identity_and_structure() -> None:
    """Pages require identity, actions, unique fields, and a route."""
    transition: Transition = Transition(to=None)
    field: Field = Field(id="name", kind="text", label="Name")
    with pytest.raises(expected_exception=ValueError, match="non-empty"):
        _ = Page(id="", title="Title", fields=(), transitions=(transition,))
    with pytest.raises(expected_exception=ValueError, match="action"):
        _ = Page(
            id="page",
            title="Title",
            fields=(),
            transitions=(transition,),
            action=" ",
        )
    with pytest.raises(expected_exception=ValueError, match="unique"):
        _ = Page(
            id="page",
            title="Title",
            fields=(field, field),
            transitions=(transition,),
        )
    with pytest.raises(expected_exception=ValueError, match="transition"):
        _ = Page(id="page", title="Title", fields=(), transitions=())


def test_wizard_rejects_missing_and_duplicate_pages() -> None:
    """Wizard construction validates the start page and page identities."""
    with pytest.raises(expected_exception=WizardError, match="does not exist"):
        _ = Wizard(start="missing", pages=())
    page: Page = Page(
        id="page",
        title="Title",
        fields=(),
        transitions=(Transition(to=None),),
    )
    with pytest.raises(expected_exception=WizardError, match="unique"):
        _ = Wizard(start="page", pages=(page, page))


def test_wizard_reports_unknown_pages_and_unmatched_routes() -> None:
    """Addressing and route misses have deterministic outcomes."""
    conditional: Page = Page(
        id="page",
        title="Title",
        fields=(),
        transitions=(
            Transition(to=None, when=Eq(field="scope", value="system")),
        ),
    )
    wizard: Wizard = Wizard(start="page", pages=(conditional,))
    with pytest.raises(expected_exception=WizardError, match="unknown"):
        _ = wizard.page(page_id="missing")
    expect(
        actual=wizard.next_page(
            current="page",
            answers=Answers(values={"scope": "user"}),
        ),
        expected=None,
    )


def test_validation_skips_disabled_fields_and_reports_types() -> None:
    """Only enabled fields validate, using each control's answer type."""
    page: Page = Page(
        id="page",
        title="Title",
        fields=(
            Field(
                id="disabled",
                kind="text",
                label="Disabled",
                required=True,
                enabled_when=Eq(field="enable", value=True),
            ),
            Field(id="flag", kind="checkbox", label="Flag"),
            Field(
                id="items",
                kind="checklist",
                label="Items",
                choices="editors",
            ),
            Field(id="name", kind="text", label="Name"),
        ),
        transitions=(Transition(to=None),),
    )
    issues: tuple[str, ...] = Wizard(start="page", pages=(page,)).validate(
        page_id="page",
        answers=Answers(values={"flag": "yes", "items": False, "name": True}),
    )
    expect(actual=len(issues), expected=3)
    check(
        condition=all("expected" in issue for issue in issues),
        reason=f"type issues were incomplete: {issues}",
    )


def test_path_validation_distinguishes_files_and_directories(
    tmp_path: Path,
) -> None:
    """Path controls report file-versus-directory mismatches.

    Args:
        tmp_path: Pytest temporary directory.

    """
    file_path: Path = tmp_path / "file"
    file_path.write_text(data="value", encoding="utf-8")
    page: Page = Page(
        id="page",
        title="Title",
        fields=(
            Field(id="file", kind="path", label="File", path_kind="file"),
            Field(
                id="directory",
                kind="path",
                label="Directory",
                path_kind="dir",
            ),
        ),
        transitions=(Transition(to=None),),
    )
    issues: tuple[str, ...] = Wizard(start="page", pages=(page,)).validate(
        page_id="page",
        answers=Answers(
            values={
                "file": str(object=tmp_path),
                "directory": str(object=file_path),
            },
        ),
    )
    check(
        condition=any("expected a file" in issue for issue in issues),
        reason=f"file mismatch missing: {issues}",
    )
    check(
        condition=any("expected a directory" in issue for issue in issues),
        reason=f"directory mismatch missing: {issues}",
    )


def test_uninstall_requires_explicit_confirmation() -> None:
    """The destructive path cannot advance on a false confirmation."""
    wizard: Wizard = uninstall_wizard()
    answers: Answers = Answers(values={"confirm": False})
    check(
        condition=any(
            "Remove the installed application" in issue
            for issue in wizard.validate(page_id="confirm", answers=answers)
        ),
        reason="false confirmation was accepted",
    )
    expect(
        actual=wizard.next_page(current="confirm", answers=answers),
        expected=None,
    )
    expect(
        actual=wizard.next_page(
            current="confirm",
            answers=Answers(values={"confirm": True}),
        ),
        expected="progress",
    )


@pytest.mark.parametrize(
    argnames="builder",
    argvalues=[tool_wizard, plugin_wizard, uninstall_wizard],
)
def test_page_actions_name_their_outcome(
    builder: Callable[[], Wizard],
) -> None:
    """Interactive pages never force renderers to invent ``Continue``.

    Args:
        builder: Wizard constructor under test.

    """
    wizard: Wizard = builder()
    actions: tuple[str, ...] = tuple(
        page.action for page in wizard.pages if page.action is not None
    )
    check(
        condition="Continue" not in actions,
        reason=f"ambiguous page action in {actions}",
    )
    check(
        condition=all(action.strip() for action in actions),
        reason=f"empty page action in {actions}",
    )


def _can_terminate(*, wizard: Wizard, start: str) -> bool:
    """Return whether some structural path reaches a terminal transition.

    Args:
        wizard: Wizard under test.
        start: Page from which to search.

    Returns:
        Whether a terminal transition is reachable without revisiting a
        page.

    """
    frontier: list[tuple[str, frozenset[str]]] = [(start, frozenset())]
    while frontier:
        page_id, seen = frontier.pop()
        if page_id in seen:
            continue
        page: Page = wizard.page(page_id=page_id)
        for transition in page.transitions:
            if transition.to is None:
                return True
            frontier.append((transition.to, seen | {page_id}))
    return False


@pytest.mark.parametrize(
    argnames="builder",
    argvalues=[tool_wizard, plugin_wizard, uninstall_wizard],
)
def test_every_page_is_reachable_and_can_terminate(
    builder: Callable[[], Wizard],
) -> None:
    """All declared pages belong to a reachable, terminating graph.

    Args:
        builder: Wizard constructor under test.

    """
    wizard: Wizard = builder()
    reachable: set[str] = set()
    frontier: list[str] = [wizard.start]
    while frontier:
        page_id: str = frontier.pop()
        if page_id in reachable:
            continue
        reachable.add(page_id)
        frontier.extend(
            transition.to
            for transition in wizard.page(page_id=page_id).transitions
            if transition.to is not None
        )
    page_ids: set[str] = {page.id for page in wizard.pages}
    expect(actual=reachable, expected=page_ids)
    check(
        condition=all(
            _can_terminate(wizard=wizard, start=page_id)
            for page_id in page_ids
        ),
        reason=f"some page cannot terminate in {sorted(page_ids)}",
    )


def test_wizard_rejects_unknown_transition_target() -> None:
    """Invalid trees fail when they are constructed, not in a renderer."""
    good: Wizard = uninstall_wizard()
    bad_page: Page = good.page(page_id="done")
    bad_transition: Transition = Transition(to="missing", when=None)
    replacement: Page = Page(
        id=bad_page.id,
        title=bad_page.title,
        fields=bad_page.fields,
        transitions=(bad_transition,),
    )
    with pytest.raises(expected_exception=WizardError, match="missing"):
        _ = Wizard(
            start=good.start,
            pages=tuple(
                replacement if page.id == "done" else page
                for page in good.pages
            ),
        )
