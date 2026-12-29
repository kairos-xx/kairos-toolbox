# Copyright (c) 2026 Project contributors.
"""PySide skin and unattended entry point for the portable installer."""

from __future__ import annotations

from dataclasses import replace
from io import StringIO
from os import environ
from pathlib import Path
from sys import argv, executable
from typing import TYPE_CHECKING, Final, cast, final

from maire.installer import (
    InstallerActions,
    InstallerController,
    InstallerOptions,
)
from maire.render.loader import load_qt_renderer
from maire.render.protocol import Choice, Renderer

from .installer import Constants as InstallerConstants
from .installer import (
    Installer,
    Layout,
    Reporter,
    resolve_selection,
    running_archive,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from maire.installer import ProgressCallback
    from maire.model import Answers, AnswerValue

    from .installer import Component


@final
class Constants:
    """Group installer-only environment and argument names.

    Attributes:
        operation_environment: Environment variable selecting the operation.
        operation_option: Command-line option selecting the operation.

    """

    operation_environment: Final[str] = "DISTRICT_INSTALLER_OPERATION"
    operation_option: Final[str] = "--installer-operation="


@final
class DistrictInstallerActions(InstallerActions):
    """Adapt District's existing reversible installer to Maire's UI."""

    def __init__(self, *, source_root: Path, home: Path) -> None:
        """Create actions for one payload and home directory.

        Args:
            source_root: Running District archive.
            home: User home owning the installation.

        """
        self._source_root: Path = source_root
        self._home: Path = home

    def install(
        self,
        *,
        answers: Answers,
        repair: bool,
        progress: ProgressCallback,
    ) -> None:
        """Install every chosen District integration.

        Args:
            answers: Validated wizard answers.
            repair: Whether an existing installation is being repaired.
            progress: UI progress callback.

        Raises:
            RuntimeError: When District reports a failed installation.

        """
        progress(label="Preparing the District installation", fraction=0.1)
        installer: Installer = self.installer()
        layout: Layout = installer.layout(
            alias=InstallerConstants.default_alias,
            mode="pyz",
            bin_dir=None,
            lib_dir=None,
        )
        interpreter: AnswerValue | None = answers.get(field_id="interpreter")
        if isinstance(interpreter, str) and interpreter:
            layout = replace(layout, python=interpreter)
        components: tuple[Component, ...] = installer.components(layout=layout)
        selected_answer: AnswerValue | None = answers.get(
            field_id="components",
        )
        selected: frozenset[str] = (
            frozenset(selected_answer)
            if isinstance(selected_answer, tuple) and selected_answer
            else resolve_selection(
                components=components,
                preset="default",
                with_keys=frozenset(),
                without_keys=frozenset(),
            )
        )
        progress(
            label="Installing the command and integrations",
            fraction=0.35,
        )
        result: int = installer.install(
            layout=layout,
            selected=selected,
            dry_run=False,
            force=repair,
        )
        if result != 0:
            msg: str = f"District installation failed with status {result}"
            raise RuntimeError(msg)
        progress(label="District is ready", fraction=1.0)

    def uninstall(
        self,
        *,
        answers: Answers,
        progress: ProgressCallback,
    ) -> None:
        """Remove recorded District effects.

        Args:
            answers: Validated wizard answers.
            progress: UI progress callback.

        Raises:
            RuntimeError: When District reports a failed uninstall.

        """
        _ = answers
        progress(label="Reading the installation receipt", fraction=0.15)
        result: int = self.installer().uninstall(purge=False, dry_run=False)
        if result != 0:
            msg: str = f"District uninstall failed with status {result}"
            raise RuntimeError(msg)
        progress(label="District was removed", fraction=1.0)

    def installer(self) -> Installer:
        """Create the existing installer with a quiet reporter.

        Returns:
            District installer instance.

        """
        return Installer(
            source_root=self._source_root,
            home=self._home,
            reporter=Reporter(colour=False, quiet=True, stream=StringIO()),
        )


def _operation(*, arguments: tuple[str, ...]) -> str | None:
    """Resolve the optional unattended operation.

    Args:
        arguments: Installer command-line arguments.

    Returns:
        ``install``, ``repair``, ``uninstall``, or ``None``.

    Raises:
        ValueError: When an unsupported operation was supplied.

    """
    selected: str | None = environ.get(Constants.operation_environment)
    for argument in arguments:
        if argument.startswith(Constants.operation_option):
            selected = argument.removeprefix(Constants.operation_option)
    if selected not in (None, "install", "repair", "uninstall"):
        msg: str = f"unsupported installer operation: {selected}"
        raise ValueError(msg)
    return selected


def _source_root() -> Path:
    """Return the running archive that must be installed durably.

    Returns:
        Running District archive.

    Raises:
        RuntimeError: When installer mode was entered without an archive.

    """
    archive: Path | None = running_archive()
    if archive is None:
        msg: str = "portable installer did not provide a District archive"
        raise RuntimeError(msg)
    return archive


def _choices(
    *,
    actions: DistrictInstallerActions,
) -> dict[str, tuple[Choice, ...]]:
    """Build runtime choices for the complete District graph.

    Args:
        actions: Bound installer actions.

    Returns:
        Maire choice providers.

    """
    installer: Installer = actions.installer()
    layout: Layout = installer.layout(
        alias=InstallerConstants.default_alias,
        mode="pyz",
        bin_dir=None,
        lib_dir=None,
    )
    return {
        "scopes": (Choice(value="user", label="Only me (recommended)"),),
        "interpreters": (
            Choice(value="auto", label="Private managed Python (recommended)"),
            Choice(value="current", label=f"Bundled Python: {executable}"),
            Choice(value="browse", label="Choose another Python"),
        ),
        "components": tuple(
            Choice(
                value=component.key,
                label=f"{component.title} — {component.summary}",
            )
            for component in installer.components(layout=layout)
            if component.available
        ),
    }


def _run_unattended(
    *,
    operation: str,
    actions: DistrictInstallerActions,
) -> int:
    """Run one deterministic operation for VM and container tests.

    Args:
        operation: Requested operation.
        actions: Bound effects.

    Returns:
        Process exit code.

    """
    if operation == "uninstall":
        result: int = actions.installer().uninstall(purge=False, dry_run=False)
    else:
        installer: Installer = actions.installer()
        layout: Layout = installer.layout(
            alias=InstallerConstants.default_alias,
            mode="pyz",
            bin_dir=None,
            lib_dir=None,
        )
        selected: frozenset[str] = resolve_selection(
            components=installer.components(layout=layout),
            preset="default",
            with_keys=frozenset(),
            without_keys=frozenset(),
        )
        result = installer.install(
            layout=layout,
            selected=selected,
            dry_run=False,
            force=operation == "repair",
        )
    return result


def main(*, arguments: tuple[str, ...] | None = None) -> int:
    """Run the native installer or its unattended VM test path.

    Args:
        arguments: Optional explicit arguments.

    Returns:
        Process exit code.

    Raises:
        RuntimeError: When PySide is unavailable after bootstrap.

    """
    args: tuple[str, ...] = tuple(argv[1:]) if arguments is None else arguments
    actions: DistrictInstallerActions = DistrictInstallerActions(
        source_root=_source_root(),
        home=Path.home(),
    )
    operation: str | None = _operation(arguments=args)
    if operation is not None:
        return _run_unattended(operation=operation, actions=actions)
    renderer_type: type[Renderer] | None = load_qt_renderer()
    if renderer_type is None:
        msg: str = (
            "PySide6 bootstrap completed without an available Qt renderer"
        )
        raise RuntimeError(msg)
    renderer_factory: Callable[..., Renderer] = cast(
        typ="Callable[..., Renderer]",
        val=renderer_type,
    )
    controller: InstallerController = InstallerController(
        renderer=renderer_factory(application_name="District Installer"),
        actions=actions,
        options=InstallerOptions(
            project_kind="tool",
            choices=_choices(actions=actions),
        ),
    )
    _ = controller.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
