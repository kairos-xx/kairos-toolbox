# Copyright (c) 2026 Project contributors.
"""Wizard tree for safely uninstalling an installed project."""

from __future__ import annotations

from .expr import Eq
from .field import Field
from .page import Page, Transition
from .wizard import Wizard


def uninstall_wizard() -> Wizard:
    """Build the uninstall confirmation and progress wizard.

    Returns:
        A wizard that advances only after explicit confirmation.

    """
    return Wizard(
        start="confirm",
        pages=(
            Page(
                id="confirm",
                title="Confirm uninstall",
                fields=(
                    Field(
                        id="confirm",
                        kind="checkbox",
                        label="Remove the installed application",
                        default=False,
                        required=True,
                    ),
                ),
                transitions=(
                    Transition(
                        to="progress",
                        when=Eq(field="confirm", value=True),
                    ),
                    Transition(to=None),
                ),
                action="Uninstall",
            ),
            Page(
                id="progress",
                title="Uninstalling",
                fields=(
                    Field(
                        id="progress",
                        kind="progress",
                        label="Uninstall progress",
                    ),
                ),
                transitions=(Transition(to="done"),),
            ),
            Page(
                id="done",
                title="Uninstall complete",
                fields=(
                    Field(
                        id="done_message",
                        kind="info",
                        label=(
                            "The application and its recorded effects were "
                            "removed."
                        ),
                    ),
                ),
                transitions=(Transition(to=None),),
                action="Close",
            ),
        ),
    )
