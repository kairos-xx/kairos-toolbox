# Copyright (c) 2026 Project contributors.
"""Portable installer orchestration tests."""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar, cast

import pytest
from district import portable_installer
from district.installer import Component, Layout
from district.portable_installer import (
    Constants,
    DistrictInstallerActions,
    main,
)
from maire.installer import InstallerMode
from maire.model import Answers

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from district.installer import Installer, Reporter
    from maire.installer import InstallerActions, InstallerOptions
    from maire.render.protocol import Choice, Renderer
from .helpers import check, expect, present


class FakeInstaller:
    """Record the calls the portable layer forwards to the installer.

    Attributes:
        instances: Every fake created through the patched factory.
        layout_result: Canned layout returned by ``layout``.
        component_table: Canned components returned by ``components``.
        install_result: Exit status returned by ``install``.
        uninstall_result: Exit status returned by ``uninstall``.
        source_root: Running archive supplied by the actions adapter.
        home: Home directory supplied by the actions adapter.
        reporter: Quiet reporter built by the actions adapter.

    """

    instances: ClassVar[list[FakeInstaller]] = []
    layout_result: ClassVar[Layout | None] = None
    component_table: ClassVar[tuple[Component, ...]] = ()
    install_result: ClassVar[int] = 0
    uninstall_result: ClassVar[int] = 0

    def __init__(
        self,
        *,
        source_root: Path,
        home: Path,
        reporter: Reporter,
    ) -> None:
        """Bind the recorded install context and register the fake.

        Args:
            source_root: Running archive supplied by the adapter.
            home: Home directory supplied by the adapter.
            reporter: Quiet reporter built by the adapter.

        """
        self.source_root: Path = source_root
        self.home: Path = home
        self.reporter: Reporter = reporter
        self.layout_calls: int = 0
        self.installed_layout: Layout | None = None
        self.installed_selected: frozenset[str] | None = None
        self.installed_dry_run: bool | None = None
        self.installed_force: bool | None = None
        self.uninstall_purge: bool | None = None
        self.uninstall_dry_run: bool | None = None
        FakeInstaller.instances.append(self)

    @classmethod
    def reset(
        cls,
        *,
        layout: Layout,
        components: tuple[Component, ...],
    ) -> None:
        """Clear recorded state and configure canned responses.

        Args:
            layout: Layout returned by ``layout``.
            components: Components returned by ``components``.

        """
        cls.instances = []
        cls.layout_result = layout
        cls.component_table = components
        cls.install_result = 0
        cls.uninstall_result = 0

    @classmethod
    def last(cls) -> FakeInstaller:
        """Return the most recently created fake installer.

        Returns:
            The newest recorded instance.

        """
        newest: FakeInstaller | None = (
            cls.instances[-1] if cls.instances else None
        )
        return present(value=newest)

    @classmethod
    def components(cls, *, layout: Layout) -> tuple[Component, ...]:
        """Return the canned component table.

        Args:
            layout: Ignored layout.

        Returns:
            The configured component table.

        """
        del layout
        return cls.component_table

    def layout(
        self,
        *,
        alias: str | None,
        mode: str,
        bin_dir: Path | None,
        lib_dir: Path | None,
    ) -> Layout:
        """Return the canned layout and record the request.

        Args:
            alias: Ignored alias override.
            mode: Ignored install mode.
            bin_dir: Ignored bin directory override.
            lib_dir: Ignored library directory override.

        Returns:
            The configured canned layout.

        """
        del alias, mode, bin_dir, lib_dir
        self.layout_calls += 1
        return present(value=FakeInstaller.layout_result)

    def install(
        self,
        *,
        layout: Layout,
        selected: frozenset[str],
        dry_run: bool,
        force: bool,
    ) -> int:
        """Record one install request and return the canned status.

        Args:
            layout: Layout received from the caller.
            selected: Component keys received from the caller.
            dry_run: Dry-run flag received from the caller.
            force: Force flag received from the caller.

        Returns:
            The configured install status.

        """
        self.installed_layout = layout
        self.installed_selected = selected
        self.installed_dry_run = dry_run
        self.installed_force = force
        return FakeInstaller.install_result

    def uninstall(self, *, purge: bool, dry_run: bool) -> int:
        """Record one uninstall request and return the canned status.

        Args:
            purge: Purge flag received from the caller.
            dry_run: Dry-run flag received from the caller.

        Returns:
            The configured uninstall status.

        """
        self.uninstall_purge = purge
        self.uninstall_dry_run = dry_run
        return FakeInstaller.uninstall_result


class ProgressRecorder:
    """Capture progress updates for later assertions.

    Attributes:
        events: ``(label, fraction)`` pairs in arrival order.

    """

    def __init__(self) -> None:
        """Create an empty capture buffer."""
        self.events: list[tuple[str, float]] = []

    def __call__(self, *, label: str, fraction: float) -> None:
        """Record one progress update.

        Args:
            label: Work label reported by the installer.
            fraction: Completion fraction reported by the installer.

        """
        self.events.append((label, fraction))


class FakeRenderer:
    """Accept the Qt renderer constructor arguments without a GUI.

    Attributes:
        application_name: Window title supplied by ``main``.

    """

    def __init__(self, *, application_name: str) -> None:
        """Store the application title.

        Args:
            application_name: Window title supplied by ``main``.

        """
        self.application_name: str = application_name


class FakeController:
    """Record interactive controller construction and the run request.

    Attributes:
        instances: Every controller created through the patch.
        renderer: Renderer received by the controller.
        actions: Installer actions received by the controller.
        options: Installer options received by the controller.
        ran: Whether ``run`` was invoked.

    """

    instances: ClassVar[list[FakeController]] = []

    def __init__(
        self,
        *,
        renderer: Renderer,
        actions: InstallerActions,
        options: InstallerOptions,
    ) -> None:
        """Store the orchestration collaborators.

        Args:
            renderer: Renderer chosen by ``main``.
            actions: Effect executor chosen by ``main``.
            options: Runtime choices chosen by ``main``.

        """
        self.renderer: Renderer = renderer
        self.actions: InstallerActions = actions
        self.options: InstallerOptions = options
        self.ran: bool = False
        FakeController.instances.append(self)

    def run(self) -> InstallerMode:
        """Pretend to run the wizard and report an install.

        Returns:
            The simulated completed operation.

        """
        self.ran = True
        return InstallerMode.INSTALL


def _layout(*, home: Path, source: Path) -> Layout:
    """Build a pyz layout rooted at the scratch home.

    Args:
        home: Scratch home directory.
        source: Running archive path.

    Returns:
        The resolved layout.

    """
    return Layout(
        home=home,
        bin_dir=home / "bin",
        lib_dir=home / "lib",
        alias="district",
        mode="pyz",
        source_root=source,
        python="/managed/python3",
    )


def _component(*, key: str, available: bool, selected: bool) -> Component:
    """Build a minimal component table entry.

    Args:
        key: Component key.
        available: Whether the component can be installed here.
        selected: Whether the default preset selects it.

    Returns:
        The component entry.

    """

    def _install(*, layout: Layout) -> str:
        """Pretend to install the component.

        Args:
            layout: Ignored layout.

        Returns:
            A fixed detail line.

        """
        del layout
        return "installed"

    def _installed(*, layout: Layout) -> bool:
        """Report the component as absent.

        Args:
            layout: Ignored layout.

        Returns:
            Always ``False``.

        """
        del layout
        return False

    return Component(
        key=key,
        title=f"{key} title",
        summary=f"{key} summary",
        available=available,
        selected=selected,
        required=False,
        install=_install,
        remove=None,
        installed=_installed,
    )


def _archive_stub(*, source: Path) -> Callable[[], Path]:
    """Return a stub reporting a fixed running archive.

    Args:
        source: Archive the stub reports.

    Returns:
        A ``running_archive`` replacement.

    """

    def _running_archive() -> Path:
        """Return the fixed running archive.

        Returns:
            The scratch archive path.

        """
        return source

    return _running_archive


@pytest.fixture
def patched_installer(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> type[FakeInstaller]:
    """Patch the District installer with the recording fake.

    Args:
        tmp_path: Scratch payload location.
        monkeypatch: Attribute patch helper.

    Returns:
        The fake installer class for configuration and inspection.

    """
    source: Path = tmp_path / "district.pyz"
    home: Path = tmp_path / "home"
    FakeInstaller.reset(
        layout=_layout(home=home, source=source),
        components=(
            _component(key="launcher", available=True, selected=True),
            _component(key="extras", available=True, selected=True),
            _component(key="optin", available=True, selected=False),
            _component(key="blocked", available=False, selected=True),
        ),
    )
    monkeypatch.setattr(
        target=portable_installer,
        name="Installer",
        value=FakeInstaller,
    )
    return FakeInstaller


def test_operation_prefers_cli_and_validates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLI operation overrides environment selection and invalid values fail.

    Args:
        monkeypatch: Environment patch helper.

    """
    operation: Callable[..., str | None] = vars(portable_installer)[
        "_operation"
    ]
    monkeypatch.setenv(name=Constants.operation_environment, value="install")
    expect(actual=operation(arguments=()), expected="install")
    expect(
        actual=operation(
            arguments=("--installer-operation=repair", "--verbose"),
        ),
        expected="repair",
    )
    monkeypatch.delenv(name=Constants.operation_environment)
    expect(actual=operation(arguments=()), expected=None)
    with pytest.raises(
        expected_exception=ValueError,
        match="unsupported installer operation",
    ):
        _ = operation(arguments=("--installer-operation=explode",))


def test_source_root_requires_running_archive(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Portable mode resolves its archive and rejects a missing payload.

    Args:
        tmp_path: Scratch payload location.
        monkeypatch: Attribute patch helper.

    """
    archive: Path = tmp_path / "district.pyz"
    monkeypatch.setattr(
        target=portable_installer,
        name="running_archive",
        value=_archive_stub(source=archive),
    )
    source_root: Callable[..., Path] = vars(portable_installer)["_source_root"]
    expect(actual=source_root(), expected=archive)

    def _missing_archive() -> None:
        """Report that no running archive exists."""
        return

    monkeypatch.setattr(
        target=portable_installer,
        name="running_archive",
        value=_missing_archive,
    )
    with pytest.raises(expected_exception=RuntimeError, match="archive"):
        _ = source_root()


def test_actions_bind_source_and_home(tmp_path: Path) -> None:
    """Action adapter retains the payload and target home.

    Args:
        tmp_path: Scratch payload location.

    """
    source: Path = tmp_path / "district.pyz"
    actions: DistrictInstallerActions = DistrictInstallerActions(
        source_root=source,
        home=tmp_path,
    )
    installer: Installer | None = cast(
        typ="Installer | None",
        val=actions.installer(),
    )
    check(condition=installer is not None, reason="installer can be built")


def test_actions_install_applies_answers(
    tmp_path: Path,
    patched_installer: type[FakeInstaller],
) -> None:
    """The adapter applies the interpreter and component answers.

    Args:
        tmp_path: Scratch payload location.
        patched_installer: Recording fake installer.

    """
    actions: DistrictInstallerActions = DistrictInstallerActions(
        source_root=tmp_path / "district.pyz",
        home=tmp_path / "home",
    )
    progress: ProgressRecorder = ProgressRecorder()
    actions.install(
        answers=Answers(
            values={
                "interpreter": "/custom/python3",
                "components": ("extras",),
            },
        ),
        repair=True,
        progress=progress,
    )
    fake: FakeInstaller = patched_installer.last()
    expect(actual=fake.layout_calls, expected=1)
    check(
        condition=fake.installed_force is True,
        reason="repair maps to the force flag",
    )
    check(
        condition=fake.installed_dry_run is False,
        reason="the wizard path installs for real",
    )
    installed_layout: Layout = present(value=fake.installed_layout)
    expect(actual=installed_layout.python, expected="/custom/python3")
    expect(actual=fake.installed_selected, expected=frozenset({"extras"}))
    expect(actual=progress.events[-1], expected=("District is ready", 1.0))


def test_actions_install_uses_default_selection(
    tmp_path: Path,
    patched_installer: type[FakeInstaller],
) -> None:
    """Missing answers fall back to the default component preset.

    Args:
        tmp_path: Scratch payload location.
        patched_installer: Recording fake installer.

    """
    actions: DistrictInstallerActions = DistrictInstallerActions(
        source_root=tmp_path / "district.pyz",
        home=tmp_path / "home",
    )
    actions.install(
        answers=Answers(values={}),
        repair=False,
        progress=ProgressRecorder(),
    )
    fake: FakeInstaller = patched_installer.last()
    expect(
        actual=fake.installed_selected,
        expected=frozenset({"launcher", "extras"}),
    )
    check(
        condition=fake.installed_force is False,
        reason="a fresh install does not force",
    )
    installed_layout: Layout = present(value=fake.installed_layout)
    expect(actual=installed_layout.python, expected="/managed/python3")


def test_actions_install_raises_on_failure(
    tmp_path: Path,
    patched_installer: type[FakeInstaller],
) -> None:
    """A non-zero install status surfaces as a runtime error.

    Args:
        tmp_path: Scratch payload location.
        patched_installer: Recording fake installer.

    """
    patched_installer.install_result = 3
    actions: DistrictInstallerActions = DistrictInstallerActions(
        source_root=tmp_path / "district.pyz",
        home=tmp_path / "home",
    )
    progress: ProgressRecorder = ProgressRecorder()
    with pytest.raises(expected_exception=RuntimeError, match="status 3"):
        actions.install(
            answers=Answers(values={}),
            repair=False,
            progress=progress,
        )
    expect(actual=progress.events[-1][1], expected=0.35)


def test_actions_uninstall_reports_result(
    tmp_path: Path,
    patched_installer: type[FakeInstaller],
) -> None:
    """The adapter forwards a real, non-purging uninstall request.

    Args:
        tmp_path: Scratch payload location.
        patched_installer: Recording fake installer.

    """
    actions: DistrictInstallerActions = DistrictInstallerActions(
        source_root=tmp_path / "district.pyz",
        home=tmp_path / "home",
    )
    progress: ProgressRecorder = ProgressRecorder()
    actions.uninstall(answers=Answers(values={}), progress=progress)
    fake: FakeInstaller = patched_installer.last()
    check(
        condition=fake.uninstall_purge is False,
        reason="wizard uninstall keeps state",
    )
    check(
        condition=fake.uninstall_dry_run is False,
        reason="the wizard path removes for real",
    )
    expect(actual=progress.events[-1], expected=("District was removed", 1.0))


def test_actions_uninstall_raises_on_failure(
    tmp_path: Path,
    patched_installer: type[FakeInstaller],
) -> None:
    """A non-zero uninstall status surfaces as a runtime error.

    Args:
        tmp_path: Scratch payload location.
        patched_installer: Recording fake installer.

    """
    patched_installer.uninstall_result = 5
    actions: DistrictInstallerActions = DistrictInstallerActions(
        source_root=tmp_path / "district.pyz",
        home=tmp_path / "home",
    )
    with pytest.raises(expected_exception=RuntimeError, match="status 5"):
        actions.uninstall(
            answers=Answers(values={}),
            progress=ProgressRecorder(),
        )


def test_choices_lists_available_components(
    tmp_path: Path,
    patched_installer: type[FakeInstaller],
) -> None:
    """Runtime choices hide unavailable components and label interpreters.

    Args:
        tmp_path: Scratch payload location.
        patched_installer: Recording fake installer.

    """
    choices: Callable[..., dict[str, tuple[Choice, ...]]] = vars(
        portable_installer,
    )["_choices"]
    actions: DistrictInstallerActions = DistrictInstallerActions(
        source_root=tmp_path / "district.pyz",
        home=tmp_path / "home",
    )
    providers: dict[str, tuple[Choice, ...]] = choices(actions=actions)
    expect(actual=patched_installer.last().layout_calls, expected=1)
    expect(
        actual=set(providers),
        expected={"scopes", "interpreters", "components"},
    )
    expect(actual=providers["scopes"][0].value, expected="user")
    check(
        condition="Bundled Python" in providers["interpreters"][1].label,
        reason="the bundled interpreter is labelled",
    )
    expect(
        actual=tuple(choice.value for choice in providers["components"]),
        expected=("launcher", "extras", "optin"),
    )


def test_run_unattended_dispatches_operations(
    tmp_path: Path,
    patched_installer: type[FakeInstaller],
) -> None:
    """Unattended install, repair, and uninstall reach the installer.

    Args:
        tmp_path: Scratch payload location.
        patched_installer: Recording fake installer.

    """
    run_unattended: Callable[..., int] = vars(portable_installer)[
        "_run_unattended"
    ]
    actions: DistrictInstallerActions = DistrictInstallerActions(
        source_root=tmp_path / "district.pyz",
        home=tmp_path / "home",
    )
    patched_installer.uninstall_result = 4
    expect(
        actual=run_unattended(operation="uninstall", actions=actions),
        expected=4,
    )
    check(
        condition=patched_installer.last().uninstall_purge is False,
        reason="unattended uninstall keeps state",
    )
    expect(
        actual=run_unattended(operation="repair", actions=actions),
        expected=0,
    )
    check(
        condition=patched_installer.last().installed_force is True,
        reason="repair forces reinstall",
    )
    expect(
        actual=run_unattended(operation="install", actions=actions),
        expected=0,
    )
    fake: FakeInstaller = patched_installer.last()
    check(
        condition=fake.installed_force is False,
        reason="a fresh unattended install does not force",
    )
    expect(
        actual=fake.installed_selected,
        expected=frozenset({"launcher", "extras"}),
    )


def test_main_runs_unattended_operation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    patched_installer: type[FakeInstaller],
) -> None:
    """``main`` executes the requested operation without a renderer.

    Args:
        tmp_path: Scratch payload location.
        monkeypatch: Attribute patch helper.
        patched_installer: Recording fake installer.

    """
    source: Path = tmp_path / "district.pyz"
    monkeypatch.setattr(
        target=portable_installer,
        name="running_archive",
        value=_archive_stub(source=source),
    )
    monkeypatch.delenv(name=Constants.operation_environment, raising=False)
    patched_installer.uninstall_result = 7
    expect(
        actual=main(arguments=("--installer-operation=uninstall",)),
        expected=7,
    )


def test_main_requires_a_renderer(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``main`` fails loudly when the Qt renderer is unavailable.

    Args:
        tmp_path: Scratch payload location.
        monkeypatch: Attribute patch helper.

    """
    source: Path = tmp_path / "district.pyz"

    def _no_renderer() -> None:
        """Report the Qt renderer as unavailable."""
        return

    monkeypatch.setattr(
        target=portable_installer,
        name="running_archive",
        value=_archive_stub(source=source),
    )
    monkeypatch.setattr(
        target=portable_installer,
        name="load_qt_renderer",
        value=_no_renderer,
    )
    monkeypatch.delenv(name=Constants.operation_environment, raising=False)
    with pytest.raises(expected_exception=RuntimeError, match="Qt renderer"):
        _ = main(arguments=())


def test_main_runs_the_interactive_controller(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    patched_installer: type[FakeInstaller],
) -> None:
    """``main`` wires the renderer, choices, and controller together.

    Args:
        tmp_path: Scratch payload location.
        monkeypatch: Attribute patch helper.
        patched_installer: Recording fake installer.

    """
    source: Path = tmp_path / "district.pyz"

    def _renderer() -> type[Renderer]:
        """Return the fake renderer class.

        Returns:
            The fake renderer type.

        """
        return cast(typ="type[Renderer]", val=FakeRenderer)

    FakeController.instances = []
    monkeypatch.setattr(
        target=portable_installer,
        name="running_archive",
        value=_archive_stub(source=source),
    )
    monkeypatch.setattr(
        target=portable_installer,
        name="load_qt_renderer",
        value=_renderer,
    )
    monkeypatch.setattr(
        target=portable_installer,
        name="InstallerController",
        value=FakeController,
    )
    monkeypatch.delenv(name=Constants.operation_environment, raising=False)
    expect(actual=main(arguments=()), expected=0)
    expect(actual=patched_installer.last().layout_calls, expected=1)
    newest: FakeController | None = (
        FakeController.instances[-1] if FakeController.instances else None
    )
    controller: FakeController = present(value=newest)
    check(condition=controller.ran, reason="the controller ran")
    renderer: FakeRenderer = cast(typ="FakeRenderer", val=controller.renderer)
    expect(actual=renderer.application_name, expected="District Installer")
    expect(actual=controller.options.project_kind, expected="tool")
    check(
        condition="components" in controller.options.choices,
        reason="component choices were supplied",
    )
