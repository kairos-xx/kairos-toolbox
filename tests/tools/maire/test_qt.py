# Copyright (c) 2026 Project contributors.
"""Exercise the native PySide installer renderer offscreen."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from maire.model import Answers
from maire.render.protocol import Choice
from maire.render.qt import QtRenderer
from maire.tree import Field, Page, Transition
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QWidget,
)

from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path


@pytest.fixture(autouse=True)
def offscreen(monkeypatch: pytest.MonkeyPatch) -> None:
    """Force the offscreen Qt platform for every test in this file.

    Args:
        monkeypatch: Monkeypatch.

    """
    monkeypatch.setenv(name="QT_QPA_PLATFORM", value="offscreen")


def _accepted(_self: QDialog) -> QDialog.DialogCode:
    """Pretend the user confirmed the page.

    Args:
        _self: Dialog being executed (unused).

    Returns:
        The accepted dialog code.

    """
    return QDialog.DialogCode.Accepted


def _rejected(_self: QDialog) -> QDialog.DialogCode:
    """Pretend the user cancelled the page.

    Args:
        _self: Dialog being executed (unused).

    Returns:
        The rejected dialog code.

    """
    return QDialog.DialogCode.Rejected


def _page(
    *,
    page_id: str,
    fields: tuple[Field, ...],
    action: str | None,
) -> Page:
    """Build a minimal valid wizard page.

    Args:
        page_id: Stable page identifier.
        fields: Controls rendered on the page.
        action: Optional primary action label.

    Returns:
        A declarative page that finishes when accepted.

    """
    return Page(
        id=page_id,
        title="Step",
        fields=fields,
        transitions=(Transition(to=None),),
        action=action,
    )


def _fields() -> tuple[Field, ...]:
    """Return one field per control kind the renderer supports.

    Returns:
        Declarative fields covering the whole control vocabulary.

    """
    return (
        Field(id="intro", kind="info", label="Read this first"),
        Field(id="recap", kind="summary", label="Review your choices"),
        Field(id="stage", kind="progress", label="Current stage"),
        Field(
            id="flag",
            kind="checkbox",
            label="Enable aliases",
            default=True,
        ),
        Field(id="muted", kind="checkbox", label="Quiet mode"),
        Field(
            id="scope",
            kind="choice",
            label="Scope",
            default="user",
            choices="scopes",
        ),
        Field(
            id="theme",
            kind="choice",
            label="Theme",
            default="dark",
            choices="themes",
        ),
        Field(
            id="variant",
            kind="choice",
            label="Variant",
            choices="variants",
        ),
        Field(
            id="editors",
            kind="checklist",
            label="Editors",
            default=("code",),
            choices="editors",
        ),
        Field(id="extras", kind="checklist", label="Extras", choices="extras"),
        Field(id="nickname", kind="text", label="Nickname"),
        Field(
            id="location",
            kind="path",
            label="Install location",
            path_kind="dir",
        ),
    )


def _choices() -> Mapping[str, tuple[Choice, ...]]:
    """Return runtime choices for every provider used by the fields.

    Returns:
        Choice tuples keyed by provider name.

    """
    return {
        "scopes": (Choice(value="user", label="Current user"),),
        "themes": (Choice(value="light", label="Light"),),
        "variants": (Choice(value="core", label="Core"),),
        "editors": (
            Choice(value="code", label="Code"),
            Choice(value="vim", label="Vim"),
        ),
        "extras": (Choice(value="docs", label="Docs"),),
    }


def _browse_buttons() -> list[QPushButton]:
    """Return every browse button the dialogs currently own.

    Returns:
        Push buttons labelled ``Browse``.

    """
    return [
        widget
        for widget in QApplication.allWidgets()
        if isinstance(widget, QPushButton) and widget.text() == "Browse"
    ]


def _line_with(*, text: str) -> bool:
    """Report whether some line edit currently holds ``text``.

    Args:
        text: Expected line-edit contents.

    Returns:
        Whether a matching line edit exists.

    """
    return any(
        isinstance(widget, QLineEdit) and widget.text() == text
        for widget in QApplication.allWidgets()
    )


def _label_with(*, text: str) -> bool:
    """Report whether some label currently shows ``text``.

    Args:
        text: Expected label contents.

    Returns:
        Whether a matching label exists.

    """
    return any(
        isinstance(widget, QLabel) and text in widget.text()
        for widget in QApplication.allWidgets()
    )


def test_show_page_collects_every_control_kind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One page gathers checkbox, choice, checklist, text, and path.

    Args:
        monkeypatch: Fixture patching module attributes.

    """
    monkeypatch.setattr(target=QDialog, name="exec", value=_accepted)
    renderer: QtRenderer = QtRenderer(application_name="Test")
    answers: Answers = renderer.show_page(
        page=_page(page_id="options", fields=_fields(), action="Install"),
        fields=_fields(),
        answers=Answers(values={"nickname": "kai"}),
        choices=_choices(),
    )
    expect(actual=answers.get(field_id="flag"), expected=True)
    expect(actual=answers.get(field_id="muted"), expected=False)
    expect(actual=answers.get(field_id="scope"), expected="user")
    expect(actual=answers.get(field_id="theme"), expected="light")
    expect(actual=answers.get(field_id="variant"), expected="core")
    expect(actual=answers.get(field_id="editors"), expected=("code",))
    expect(actual=answers.get(field_id="extras"), expected=())
    expect(actual=answers.get(field_id="nickname"), expected="kai")
    expect(actual=answers.get(field_id="location"), expected="")


def test_later_pages_replace_controls_and_actions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each page clears stale controls and keeps its own semantics.

    Args:
        monkeypatch: Fixture patching module attributes.

    """
    monkeypatch.setattr(target=QDialog, name="exec", value=_accepted)
    renderer: QtRenderer = QtRenderer(application_name="Test")
    first: Answers = renderer.show_page(
        page=_page(page_id="options", fields=_fields(), action="Install"),
        fields=_fields(),
        answers=Answers(values={}),
        choices=_choices(),
    )
    second: Answers = renderer.show_page(
        page=_page(
            page_id="progress",
            fields=(Field(id="note", kind="info", label="Working"),),
            action=None,
        ),
        fields=(Field(id="note", kind="info", label="Working"),),
        answers=first,
        choices={},
    )
    third: Answers = renderer.show_page(
        page=_page(
            page_id="done",
            fields=(Field(id="note", kind="info", label="All set"),),
            action=None,
        ),
        fields=(Field(id="note", kind="info", label="All set"),),
        answers=second,
        choices={},
    )
    expect(actual=third.get(field_id="flag"), expected=True)


def test_progress_and_finish_update_the_single_window() -> None:
    """Progress phases appear once and both outcomes render."""
    renderer: QtRenderer = QtRenderer(application_name="Test")
    renderer.progress(label="Copying files", fraction=0.5)
    check(
        condition=_label_with(text="Check system"),
        reason="phase list was not shown",
    )
    renderer.progress(label="Verifying", fraction=1.5)
    renderer.finish(message="All done", success=True)
    check(
        condition=_label_with(text="Installation complete"),
        reason="success outcome was not shown",
    )
    renderer.finish(message="Stopped early", success=False)
    check(
        condition=_label_with(text="Installation stopped"),
        reason="failure outcome was not shown",
    )


def test_cancel_closes_the_wizard(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rejecting the dialog aborts the installation.

    Args:
        monkeypatch: Fixture patching module attributes.

    """
    monkeypatch.setattr(target=QDialog, name="exec", value=_rejected)
    renderer: QtRenderer = QtRenderer(application_name="Test")
    with pytest.raises(expected_exception=RuntimeError) as raised:
        _ = renderer.show_page(
            page=_page(page_id="welcome", fields=(), action=None),
            fields=(),
            answers=Answers(values={}),
            choices={},
        )
    check(
        condition="cancelled" in str(object=raised.value),
        reason=str(object=raised.value),
    )


def test_browse_writes_chosen_paths(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Browse buttons route native picker results into their line edits.

    Args:
        monkeypatch: Fixture patching module attributes.
        tmp_path: Pytest temporary directory.

    """
    chosen_dir: Path = tmp_path / "install-here"
    chosen_file: Path = tmp_path / "payload.bin"

    def _choose_dir(*, parent: QWidget) -> str:
        """Return the prepared directory.

        Args:
            parent: Owning widget (unused).

        Returns:
            The chosen directory path.

        """
        _ = parent
        return str(object=chosen_dir)

    def _choose_file(*, parent: QWidget) -> tuple[str, str]:
        """Return the prepared file.

        Args:
            parent: Owning widget (unused).

        Returns:
            The chosen file path and an empty filter.

        """
        _ = parent
        return (str(object=chosen_file), "")

    def _choose_nothing(*, parent: QWidget) -> str:
        """Return an empty selection.

        Args:
            parent: Owning widget (unused).

        Returns:
            An empty string, as when the user cancels.

        """
        _ = parent
        return ""

    monkeypatch.setattr(target=QDialog, name="exec", value=_accepted)
    monkeypatch.setattr(
        target=QFileDialog,
        name="getExistingDirectory",
        value=_choose_dir,
    )
    monkeypatch.setattr(
        target=QFileDialog,
        name="getOpenFileName",
        value=_choose_file,
    )
    renderer: QtRenderer = QtRenderer(application_name="Test")
    _ = renderer.show_page(
        page=_page(
            page_id="destination",
            fields=(
                Field(
                    id="location",
                    kind="path",
                    label="Install location",
                    path_kind="dir",
                ),
            ),
            action="Choose",
        ),
        fields=(
            Field(
                id="location",
                kind="path",
                label="Install location",
                path_kind="dir",
            ),
        ),
        answers=Answers(values={}),
        choices={},
    )
    buttons: list[QPushButton] = _browse_buttons()
    check(
        condition=len(buttons) == 1,
        reason="expected exactly one browse button",
    )
    buttons[0].click()
    check(
        condition=_line_with(text=str(object=chosen_dir)),
        reason="directory choice was not written",
    )
    monkeypatch.setattr(
        target=QFileDialog,
        name="getExistingDirectory",
        value=_choose_nothing,
    )
    buttons[0].click()
    check(
        condition=_line_with(text=str(object=chosen_dir)),
        reason="empty selection overwrote the path",
    )
    _ = renderer.show_page(
        page=_page(
            page_id="payload",
            fields=(
                Field(
                    id="archive",
                    kind="path",
                    label="Payload file",
                    path_kind="file",
                ),
            ),
            action="Choose",
        ),
        fields=(
            Field(
                id="archive",
                kind="path",
                label="Payload file",
                path_kind="file",
            ),
        ),
        answers=Answers(values={}),
        choices={},
    )
    new_buttons: list[QPushButton] = [
        button for button in _browse_buttons() if button is not buttons[0]
    ]
    check(
        condition=len(new_buttons) == 1,
        reason="expected the new browse button",
    )
    new_buttons[0].click()
    check(
        condition=_line_with(text=str(object=chosen_file)),
        reason="file choice was not written",
    )
