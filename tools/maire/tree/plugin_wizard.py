# Copyright (c) 2026 Project contributors.
"""Wizard tree for installing an editor extension."""

from __future__ import annotations

from .field import Field
from .page import Page, Transition
from .wizard import Wizard


def plugin_wizard() -> Wizard:
    """Build the editor-extension installation wizard.

    Returns:
        A complete wizard from welcome through completion.

    """
    return Wizard(
        start="welcome",
        pages=(
            Page(
                id="welcome",
                title="Install this editor extension",
                fields=(
                    Field(
                        id="welcome_message",
                        kind="info",
                        label=(
                            "Choose an installation scope and the editors "
                            "that should receive the extension."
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
                        label="Who should be able to use this extension?",
                        default="user",
                        choices="scopes",
                        required=True,
                    ),
                ),
                transitions=(Transition(to="editors"),),
                action="Choose editors",
            ),
            Page(
                id="editors",
                title="Choose editors",
                fields=(
                    Field(
                        id="editors",
                        kind="checklist",
                        label="Install the extension in these editors",
                        choices="editors",
                        required=True,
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
                        label="Review the selected scope and editors.",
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
                        label=(
                            "The extension is installed in the selected "
                            "editors."
                        ),
                    ),
                ),
                transitions=(Transition(to=None),),
                action="Close",
            ),
        ),
    )
