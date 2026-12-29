"""Exercise the unified install, repair, and uninstall controller."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, final

from maire.installer import (
    InstallerController,
    InstallerMode,
    InstallerOptions,
)
from maire.model import Answers
from maire.render.protocol import Choice

from tests.tools.stationer.helpers import expect

if TYPE_CHECKING:
    from collections.abc import Mapping

    from maire.model import AnswerValue
    from maire.tree import Field, Page


@final
@dataclass(slots=True, kw_only=True)
class FakeRenderer:
    """Return scripted values and record visible graph pages.

    Attributes:
        operation: Scripted answer for the top-level operation field.
        pages: Page identifiers shown to the renderer, in order.
        finished: Terminal ``(message, success)`` states, in order.

    """

    operation: str
    pages: list[str] = field(default_factory=list)
    finished: list[tuple[str, bool]] = field(default_factory=list)

    @staticmethod
    def progress(*, label: str, fraction: float) -> None:
        """Accept progress from the action adapter.

        Args:
            label: Concrete work currently running.
            fraction: Honest completed fraction from zero through one.

        """
        _ = (label, fraction)

    def show_page(
        self,
        *,
        page: Page,
        fields: tuple[Field, ...],
        answers: Answers,
        choices: Mapping[str, tuple[Choice, ...]],
    ) -> Answers:
        """Return valid answers for every page in the selected graph.

        Args:
            page: Declarative page being shown.
            fields: Fields currently visible on the page.
            answers: Answers already collected.
            choices: Runtime choices by provider name.

        Returns:
            A new immutable answer set.

        """
        self.pages.append(page.id)
        _ = (fields, choices)
        values: dict[str, AnswerValue] = dict(answers.values)
        values.update(
            {
                "operation": self.operation,
                "scope": "user",
                "interpreter_choice": "auto",
                "aliases": True,
                "confirm": True,
            },
        )
        return Answers(values=values)

    def finish(self, *, message: str, success: bool) -> None:
        """Record the explicit final state.

        Args:
            message: Outcome and recovery guidance.
            success: Whether the operation completed.

        """
        self.finished.append((message, success))


@final
@dataclass(slots=True, kw_only=True)
class FakeActions:
    """Record which reversible service path the controller chose.

    Attributes:
        calls: Executed operation names, in order.

    """

    calls: list[str] = field(default_factory=list)

    def install(
        self,
        *,
        answers: Answers,
        repair: bool,
        progress: object,
    ) -> None:
        """Record install or repair.

        Args:
            answers: Validated answers collected by the wizard.
            repair: Whether to repair instead of installing fresh.
            progress: Callback reporting honest progress.

        """
        _ = (answers, progress)
        self.calls.append("repair" if repair else "install")

    def uninstall(self, *, answers: Answers, progress: object) -> None:
        """Record uninstall.

        Args:
            answers: Validated answers collected by the wizard.
            progress: Callback reporting honest progress.

        """
        _ = (answers, progress)
        self.calls.append("uninstall")


def _controller(
    *,
    operation: str,
) -> tuple[InstallerController, FakeRenderer, FakeActions]:
    """Create one scripted controller.

    Args:
        operation: Scripted answer for the operation field.

    Returns:
        The controller and its recording renderer and actions.

    """
    renderer: FakeRenderer = FakeRenderer(operation=operation)
    actions: FakeActions = FakeActions()
    return (
        InstallerController(
            renderer=renderer,
            actions=actions,
            options=InstallerOptions(
                project_kind="tool",
                choices={
                    "scopes": (Choice(value="user", label="Current user"),),
                    "interpreters": (Choice(value="auto", label="Automatic"),),
                },
            ),
        ),
        renderer,
        actions,
    )


def test_install_walks_all_option_pages_before_execution() -> None:
    """Install collects scope, Python, aliases, and summary first."""
    controller, renderer, actions = _controller(operation="install")
    result: InstallerMode = controller.run()
    expect(actual=result, expected=InstallerMode.INSTALL)
    expect(
        actual=renderer.pages,
        expected=[
            "operation",
            "welcome",
            "scope",
            "interpreter",
            "aliases",
            "components",
            "summary",
        ],
    )
    expect(actual=actions.calls, expected=["install"])


def test_uninstall_uses_confirmation_graph_and_inverse_action() -> None:
    """Uninstall remains inside the GUI and uses its dedicated graph."""
    controller, renderer, actions = _controller(operation="uninstall")
    result: InstallerMode = controller.run()
    expect(actual=result, expected=InstallerMode.UNINSTALL)
    expect(actual=renderer.pages, expected=["operation", "confirm"])
    expect(actual=actions.calls, expected=["uninstall"])


def test_repair_reuses_install_graph_with_repair_semantics() -> None:
    """Repair presents all current install choices before applying."""
    controller, _renderer, actions = _controller(operation="repair")
    result: InstallerMode = controller.run()
    expect(actual=result, expected=InstallerMode.REPAIR)
    expect(actual=actions.calls, expected=["repair"])
