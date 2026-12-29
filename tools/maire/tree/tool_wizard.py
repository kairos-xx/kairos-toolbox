# Copyright (c) 2026 Project contributors.
"""Wizard tree for installing a command-line tool."""

from __future__ import annotations

from .expr import Eq
from .field import Field
from .page import Page, Transition
from .wizard import Wizard


def tool_wizard() -> Wizard:
    """Build the command-line tool installation wizard.

    Returns:
        A complete wizard from welcome through completion.

    """
    return Wizard(
        start="welcome",
        pages=(
            Page(
                id="welcome",
                title="Install this tool",
                fields=(
                    Field(
                        id="welcome_message",
                        kind="info",
                        label=(
                            "Choose where to install the tool and how it "
                            "should use Python."
                        ),
                    ),
                ),
                transitions=(Transition(to="scope"),),
                action="Choose scope",
            ),
            Page(
                id="scope",
                title="Choose an installation scope",
                fields=(
                    Field(
                        id="scope",
                        kind="choice",
                        label="Who should be able to use this tool?",
                        default="user",
                        choices="scopes",
                        required=True,
                    ),
                ),
                transitions=(Transition(to="interpreter"),),
                action="Choose Python",
            ),
            Page(
                id="interpreter",
                title="Choose Python",
                fields=(
                    Field(
                        id="interpreter_choice",
                        kind="choice",
                        label="How should Maire provide Python?",
                        default="auto",
                        choices="interpreters",
                        required=True,
                    ),
                    Field(
                        id="interpreter",
                        kind="path",
                        label="Python executable",
                        visible_when=Eq(
                            field="interpreter_choice",
                            value="browse",
                        ),
                        path_kind="file",
                        must_exist=True,
                        required=True,
                    ),
                ),
                transitions=(Transition(to="aliases"),),
                action="Choose aliases",
            ),
            Page(
                id="aliases",
                title="Choose command aliases",
                fields=(
                    Field(
                        id="aliases",
                        kind="checkbox",
                        label="Create command aliases",
                        default=True,
                    ),
                ),
                transitions=(Transition(to="components"),),
                action="Choose integrations",
            ),
            Page(
                id="components",
                title="Choose integrations",
                fields=(
                    Field(
                        id="components",
                        kind="checklist",
                        label=(
                            "Select the command, shells, agents, and web "
                            "integrations to install. An empty selection uses "
                            "the recommended defaults."
                        ),
                        choices="components",
                    ),
                ),
                transitions=(Transition(to="summary"),),
                action="Review installation",
            ),
            Page(
                id="summary",
                title="Review the installation",
                fields=(
                    Field(
                        id="summary",
                        kind="summary",
                        label=(
                            "Review the selected scope, Python, and aliases."
                        ),
                    ),
                ),
                transitions=(Transition(to="progress"),),
                action="Install",
            ),
            Page(
                id="progress",
                title="Installing",
                fields=(
                    Field(
                        id="progress",
                        kind="progress",
                        label="Installation progress",
                    ),
                ),
                transitions=(Transition(to="done"),),
            ),
            Page(
                id="done",
                title="Installation complete",
                fields=(
                    Field(
                        id="done_message",
                        kind="info",
                        label="The tool is ready to use.",
                    ),
                ),
                transitions=(Transition(to=None),),
                action="Close",
            ),
        ),
    )
