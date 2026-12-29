# Copyright (c) 2026 Project contributors.
"""Run portable GUI installers in registered Linux and Windows QEMU VMs."""

from __future__ import annotations

from json import loads
from os import environ
from pathlib import Path
from sys import executable
from textwrap import dedent
from tomllib import load
from typing import Final, cast, final

import pytest

from tests.tools.stationer.helpers import check, expect, present
from tools.conjure import (
    QemuVm,
    SettingsLoader,
    UtmConfig,
    UtmQemuExtractor,
    UtmRunner,
    VmRegistry,
)
from tools.stationer import (
    BuildConfiguration,
    BuildResult,
    LinuxConfig,
    MacOSConfig,
    ProjectConfig,
)
from tools.stationer.portable.models import PortableSelection
from tools.stationer.portable_backend import (
    PortableBackend,
    PortableBuildRequest,
)

pytestmark: pytest.MarkDecorator = pytest.mark.real_machine


@final
class Constants:
    """Group portable QEMU integration-test constants.

    Attributes:
        pyproject: Repository ``pyproject.toml`` storing test settings.
        timeout_seconds: Execution deadline for guest probe commands.
        operations: Installer operations exercised inside each guest.

    """

    pyproject: Final[Path] = (
        Path(__file__).resolve().parents[3] / "pyproject.toml"
    )
    timeout_seconds: Final[float] = 1800.0
    operations: Final[tuple[str, ...]] = ("install", "uninstall")


def _section(*, parent: dict[str, object], key: str) -> dict[str, object]:
    """Return one nested TOML table, or an empty mapping.

    Args:
        parent: Decoded TOML table searched for ``key``.
        key: Nested table name to extract.

    Returns:
        The nested table, or an empty mapping when absent or malformed.

    """
    value: object = parent.get(key)
    return (
        cast(typ="dict[str, object]", val=value)
        if isinstance(value, dict)
        else {}
    )


def _configured(*, key: str) -> str | None:
    """Read one string from ``[tool.stationer.tests]``.

    Args:
        key: Setting name inside the tests table.

    Returns:
        The configured string, or ``None`` when absent or malformed.

    """
    with Constants.pyproject.open(mode="rb") as stream:
        document: dict[str, object] = load(stream)
    tool: dict[str, object] = _section(parent=document, key="tool")
    stationer: dict[str, object] = _section(parent=tool, key="stationer")
    tests: dict[str, object] = _section(parent=stationer, key="tests")
    value: object = tests.get(key)
    return value if isinstance(value, str) else None


def _required_setting(*, environment: str, key: str) -> str:
    """Return a required environment or repository test setting.

    Args:
        environment: Environment variable consulted first.
        key: Fallback setting inside ``[tool.stationer.tests]``.

    Returns:
        The resolved non-empty setting value.

    """
    value: str | None = environ.get(environment) or _configured(key=key)
    check(
        condition=bool(value),
        reason=(
            f"configure {environment} or [tool.stationer.tests] {key} "
            "with a Conjure QEMU registry value"
        ),
    )
    return value or ""


def _vm(*, platform_name: str) -> QemuVm | UtmRunner:
    """Materialize a registered QEMU VM or a UTM-managed QEMU guest.

    Args:
        platform_name: Platform prefix of the registry settings.

    Returns:
        Registered QEMU VM or UTM-managed QEMU guest.

    """
    bundle_text: str | None = environ.get(
        f"STATIONER_{platform_name.upper()}_QEMU_BUNDLE",
    ) or _configured(key=f"{platform_name}_qemu_bundle")
    if bundle_text is not None:
        requested: Path = Path(bundle_text).expanduser().resolve()
        bundle_names: tuple[str, ...] = tuple(
            bundle.name
            for bundle in UtmQemuExtractor().locate_bundles()
            if bundle.path.resolve() == requested
        )
        check(
            condition=len(bundle_names) == 1,
            reason=f"UTM QEMU bundle is not in the catalog: {requested}",
        )
        return UtmRunner(config=UtmConfig(name=bundle_names[0]))
    name: str = _required_setting(
        environment=f"STATIONER_{platform_name.upper()}_QEMU_VM",
        key=f"{platform_name}_qemu_vm",
    )
    if name.startswith("utm:"):
        return UtmRunner(config=UtmConfig(name=name.removeprefix("utm:")))
    return VmRegistry(path=SettingsLoader.load().registry_path).use(name=name)


def _architecture(*, platform_name: str) -> str:
    """Return the architecture configured for one QEMU guest.

    Args:
        platform_name: Platform prefix of the registry settings.

    Returns:
        Configured guest architecture string.

    """
    return _required_setting(
        environment=f"STATIONER_{platform_name.upper()}_QEMU_ARCH",
        key=f"{platform_name}_qemu_arch",
    )


def _project(*, root: Path) -> tuple[BuildConfiguration, Path]:
    """Create a tiny PySide handoff probe and its Stationer manifest.

    Args:
        root: Directory receiving the generated probe project.

    Returns:
        Build configuration and manifest path for the probe.

    """
    root.mkdir(parents=True)
    bootstrap: Path = root / "installer_probe.py"
    bootstrap.write_text(
        data=(
            dedent(
                text=(
                    '    """Portable installer QEMU probe."""\n'
                    "    import json\n"
                    "    import os\n"
                    "    import pathlib\n"
                    "    import sys\n"
                    "    from PySide6.QtWidgets import QApplication\n"
                    "    application = QApplication([])\n"
                    "    application.processEvents()\n"
                    "    path ="
                    " pathlib.Path(os.environ['STATIONER_QEMU_RESULT'])\n"
                    "    path.write_text(json.dumps({'operation': sys.argv[1],"
                    " 'pyside': True}), encoding='utf-8')\n"
                    "    application.quit()\n"
                    "    "
                ),
            )
        ),
        encoding="utf-8",
    )
    (root / "pyproject.toml").write_text(
        data=(
            dedent(
                text="""\
    [build-system]
    requires = ['setuptools>=77']
    build-backend = 'setuptools.build_meta'
    [project]
    name = 'stationer-installer-probe'
    version = '1.0.0'
    """,
            )
        ),
        encoding="utf-8",
    )
    manifest: Path = root / "stationer.toml"
    manifest.write_text(
        data='[pyz]\nbootstrap = "installer_probe.py"\n',
        encoding="utf-8",
    )
    return (
        BuildConfiguration(
            project=ProjectConfig(
                root=root,
                name="stationer-installer-probe",
                version="1.0.0",
                entrypoint=bootstrap,
                identifier="dev.stationer.installer.probe",
                console=False,
                pyinstaller_args=(),
                pip_args=(),
            ),
            linux=LinuxConfig(
                image="python:3.13-slim-bookworm",
                maintainer="Stationer tests",
                description="Portable installer QEMU probe",
            ),
            macos=MacOSConfig(python=executable, signing_identity=None),
            windows=None,
        ),
        manifest,
    )


def _artifact(
    *,
    tmp_path: Path,
    platform_name: str,
    architecture: str,
) -> Path:
    """Build one real portable GUI installer artifact.

    Args:
        tmp_path: Test-private directory receiving the build output.
        platform_name: Platform the artifact is built for.
        architecture: Guest architecture the artifact targets.

    Returns:
        Path to the built installer artifact.

    """
    configuration, manifest = _project(root=tmp_path / platform_name)
    results: tuple[BuildResult, ...] = PortableBackend().build(
        request=PortableBuildRequest(
            configuration=configuration,
            manifest=manifest,
            output=tmp_path / "build" / platform_name,
            selection=PortableSelection(
                platforms=(platform_name,),
                architecture=architecture,
            ),
            invocation="pytest portable-installer-qemu",
            installer=True,
        ),
    )
    expect(actual=len(results), expected=1)
    return present(value=results[0].installer)


def _assert_result(
    *,
    vm: QemuVm | UtmRunner,
    source: str,
    expected: str,
    destination: Path,
) -> None:
    """Download and validate one PySide probe result.

    Args:
        vm: Guest used to download the probe result.
        source: Guest-side path of the probe result file.
        expected: Operation the probe result must report.
        destination: Local path receiving the downloaded result.

    """
    vm.download(source=source, destination=destination)
    document: object = loads(s=destination.read_text(encoding="utf-8"))
    expect(actual=document, expected={"operation": expected, "pyside": True})


def test_portable_installer_runs_in_linux_qemu(tmp_path: Path) -> None:
    """Bootstrap PySide and execute install/uninstall in Linux QEMU.

    Args:
        tmp_path: Test-private directory receiving build artifacts.

    """
    artifact: Path = _artifact(
        tmp_path=tmp_path,
        platform_name="linux",
        architecture=_architecture(platform_name="linux"),
    )
    remote_artifact: str = "stationer-installer-probe"
    with _vm(platform_name="linux") as vm:
        vm.upload(source=artifact, destination=remote_artifact)
        _ = vm.run(command=("chmod", "+x", remote_artifact), check=True)
        for operation in Constants.operations:
            result: str = f"stationer-{operation}.json"
            _ = vm.run(
                command=(
                    "env",
                    "QT_QPA_PLATFORM=offscreen",
                    f"STATIONER_QEMU_RESULT={result}",
                    f"./{remote_artifact}",
                    operation,
                ),
                check=True,
                timeout_seconds=Constants.timeout_seconds,
            )
            _assert_result(
                vm=vm,
                source=result,
                expected=operation,
                destination=tmp_path / f"linux-{operation}.json",
            )


def test_portable_installer_runs_in_windows_qemu(tmp_path: Path) -> None:
    """Bootstrap PySide and execute install/uninstall in Windows QEMU.

    Args:
        tmp_path: Test-private directory receiving build artifacts.

    """
    artifact: Path = _artifact(
        tmp_path=tmp_path,
        platform_name="windows",
        architecture=_architecture(platform_name="windows"),
    )
    remote_artifact: str = "C:/Windows/Temp/stationer-installer-probe.exe"
    with _vm(platform_name="windows") as vm:
        vm.upload(source=artifact, destination=remote_artifact)
        for operation in Constants.operations:
            result: str = f"C:/Windows/Temp/stationer-{operation}.json"
            _ = vm.run(
                command=(
                    "cmd.exe",
                    "/d",
                    "/s",
                    "/c",
                    (
                        "set QT_QPA_PLATFORM=offscreen&&"
                        f"set STATIONER_QEMU_RESULT={result}&&"
                        f'"{remote_artifact}" {operation}'
                    ),
                ),
                check=True,
                timeout_seconds=Constants.timeout_seconds,
            )
            _assert_result(
                vm=vm,
                source=result,
                expected=operation,
                destination=tmp_path / f"windows-{operation}.json",
            )
