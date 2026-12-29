"""PySide-controlled install, repair, and uninstall orchestration."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Protocol, final

from maire.render.driver import drive
from maire.render.protocol import Choice
from maire.tree import (
    Field,
    Page,
    Transition,
    Wizard,
    plugin_wizard,
    tool_wizard,
    uninstall_wizard,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from maire.model import Answers, AnswerValue
    from maire.render.protocol import Renderer


class InstallerMode(StrEnum):
    """Top-level operation selected inside the installer.

    Attributes:
        INSTALL: Fresh installation of the selected components.
        REPAIR: Re-run installation over an existing copy.
        UNINSTALL: Remove the recorded installation effects.

    """

    INSTALL = "install"
    REPAIR = "repair"
    UNINSTALL = "uninstall"


class InstallerActions(Protocol):
    """Execute effects after the renderer has collected valid answers."""

    def install(
        self,
        *,
        answers: Answers,
        repair: bool,
        progress: ProgressCallback,
    ) -> None:
        """Install or repair the selected components.

        Args:
            answers: Validated answers collected by the wizard.
            repair: Whether to repair instead of installing fresh.
            progress: Callback reporting honest progress.

        """
        ...

    def uninstall(
        self,
        *,
        answers: Answers,
        progress: ProgressCallback,
    ) -> None:
        """Invert the recorded installation effects.

        Args:
            answers: Validated answers collected by the wizard.
            progress: Callback reporting honest progress.

        """
        ...


class ProgressCallback(Protocol):
    """Receive one honest installation progress update."""

    def __call__(self, *, label: str, fraction: float) -> None:
        """Report current work and its completed fraction.

        Args:
            label: Concrete work currently running.
            fraction: Honest completed fraction from zero through one.

        """
        ...


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class InstallerOptions:
    """Runtime choices used to populate the complete installer graph.

    Attributes:
        project_kind: Manifest kind selecting the install graph.
        choices: Runtime choices by provider name.

    """

    project_kind: str
    choices: Mapping[str, tuple[Choice, ...]]


@final
class InstallerController:
    """Own the full install/repair/uninstall interaction and execution."""

    def __init__(
        self,
        *,
        renderer: Renderer,
        actions: InstallerActions,
        options: InstallerOptions,
    ) -> None:
        """Bind one renderer to reversible installer actions.

        Args:
            renderer: UI rendering wizard pages and progress.
            actions: Effect executor for the selected operation.
            options: Runtime choices populating the wizard graph.

        """
        self._renderer = renderer
        self._actions = actions
        self._options = options

    def run(self) -> InstallerMode:
        """Collect all graph options and execute the selected operation.

        Returns:
            Operation that completed successfully.

        Raises:
            TypeError: When the installer operation was not selected.

        """
        answers: Answers = drive(
            wizard=_operation_wizard(),
            renderer=self._renderer,
            choices={
                "operations": (
                    Choice(value="install", label="Install"),
                    Choice(value="repair", label="Repair"),
                    Choice(value="uninstall", label="Uninstall"),
                ),
            },
        )
        raw_mode: AnswerValue | None = answers.get(field_id="operation")
        if not isinstance(raw_mode, str):
            msg: str = "the installer operation was not selected"
            raise TypeError(msg)
        mode: InstallerMode = InstallerMode(raw_mode)
        wizard: Wizard = (
            uninstall_wizard()
            if mode is InstallerMode.UNINSTALL
            else plugin_wizard()
            if self._options.project_kind == "extension"
            else tool_wizard()
        )
        configured: Answers = drive(
            wizard=wizard,
            renderer=self._renderer,
            choices=self._options.choices,
            initial=answers,
            stop_before="progress",
        )
        try:
            if mode is InstallerMode.UNINSTALL:
                self._actions.uninstall(
                    answers=configured,
                    progress=self._renderer.progress,
                )
            else:
                self._actions.install(
                    answers=configured,
                    repair=mode is InstallerMode.REPAIR,
                    progress=self._renderer.progress,
                )
        except Exception as error:
            self._renderer.finish(
                message=(
                    f"{error}. No completed step was discarded; "
                    "review the details and try again."
                ),
                success=False,
            )
            raise
        self._renderer.finish(
            message=(
                "The application and its recorded effects were removed."
                if mode is InstallerMode.UNINSTALL
                else "The application is ready to use."
            ),
            success=True,
        )
        return mode


def _operation_wizard() -> Wizard:
    """Return the top-level maintenance operation graph.

    Returns:
        Wizard containing only the operation selection page.

    """
    return Wizard(
        start="operation",
        pages=(
            Page(
                id="operation",
                title="Set up this application",
                fields=(
                    Field(
                        id="operation",
                        kind="choice",
                        label="What would you like to do?",
                        default="install",
                        choices="operations",
                        required=True,
                    ),
                ),
                transitions=(Transition(to=None),),
                action="Review selected action",
            ),
        ),
    )
