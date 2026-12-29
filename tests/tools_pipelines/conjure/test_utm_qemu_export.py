"""Tests for the declarative Conjure image pipeline."""

from __future__ import annotations

from io import StringIO
from pathlib import Path
from typing import TYPE_CHECKING

from tools_pipelines.conjure import utm_qemu_export

if TYPE_CHECKING:
    import pytest


def expect(*, actual: object, expected: object) -> None:
    """Require equality.

    Args:
        actual: Observed value.
        expected: Required value.

    Raises:
        AssertionError: When values differ.

    """
    if actual != expected:
        msg: str = f"expected {expected!r}, got {actual!r}"
        raise AssertionError(msg)


def check(*, condition: object, reason: str) -> None:
    """Require one truthy condition.

    Args:
        condition: Predicate under test.
        reason: Failure detail.

    Raises:
        AssertionError: When the predicate is false.

    """
    if not condition:
        raise AssertionError(reason)


def test_module_paths_resolve_inside_the_checkout() -> None:
    """Artifacts and bootstrap credentials use their declared roots."""
    expect(
        actual=utm_qemu_export.Table.root,
        expected=Path(__file__).resolve().parents[3],
    )
    expect(
        actual=utm_qemu_export.Constants.images,
        expected=utm_qemu_export.Table.root
        / "artifacts"
        / "tools_pipelines"
        / "conjure"
        / "images",
    )
    expect(
        actual=utm_qemu_export.Constants.qemu_archives,
        expected=utm_qemu_export.Constants.images / "qemu",
    )
    expect(
        actual=utm_qemu_export.Constants.docker_archives,
        expected=utm_qemu_export.Constants.images / "docker",
    )
    expect(
        actual=utm_qemu_export.Constants.vagrant_bootstrap_identity,
        expected=utm_qemu_export.Table.root
        / "dev"
        / "images"
        / "bootstrap"
        / "vagrant-rsa",
    )


def test_project_declaration() -> None:
    """``PROJECT`` carries the QEMU and Docker image declarations."""
    project: utm_qemu_export.WorkerProject = utm_qemu_export.Constants.project
    expect(
        actual=project.destination,
        expected=utm_qemu_export.Constants.images,
    )
    expect(
        actual=project.qemu_archive_directory,
        expected=utm_qemu_export.Constants.qemu_archives,
    )
    expect(
        actual=project.docker_archive_directory,
        expected=utm_qemu_export.Constants.docker_archives,
    )
    expect(
        actual=project.archive_chunk_size,
        expected=utm_qemu_export.Constants.archive_chunk_size,
    )
    expect(
        actual=utm_qemu_export.Constants.archive_chunk_size,
        expected=64 * 1024 * 1024,
    )
    expect(
        actual=tuple(image.name for image in project.qemu_images),
        expected=(
            "linux-arm64",
            "linux-amd64",
            "windows-arm64",
            "windows-amd64",
        ),
    )
    sources: tuple[type, ...] = tuple(
        type(image.source) for image in project.qemu_images
    )
    expect(
        actual=sources,
        expected=(
            utm_qemu_export.RegistrySpec,
            utm_qemu_export.RegistrySpec,
            utm_qemu_export.WindowsIsoSource,
            utm_qemu_export.WindowsIsoSource,
        ),
    )
    for image in project.qemu_images[:2]:
        expect(
            actual=image.bootstrap_identity,
            expected=utm_qemu_export.Constants.vagrant_bootstrap_identity,
        )
    for image in project.qemu_images[2:]:
        expect(actual=image.bootstrap_identity, expected=None)
    expect(actual=len(project.docker_images), expected=1)
    docker: utm_qemu_export.DockerImageRequest = project.docker_images[0]
    expect(actual=docker.architectures, expected=("arm64", "amd64"))
    expect(actual=docker.python_version, expected="3.13")
    expect(actual=docker.image_name, expected="exactus-python-ssh")


def test_sources_and_installers_are_grouped_by_operating_system() -> None:
    """ISOs live in ``sources/iso`` and installers in ``installers``.

    Raises:
        TypeError: When a declared source is not a Windows ISO source.

    """
    constants: type[utm_qemu_export.Constants] = utm_qemu_export.Constants
    root: Path = constants.artifacts
    expect(
        actual=constants.windows_isos,
        expected=root / "sources" / "iso" / "windows",
    )
    expect(
        actual=constants.windows_installers,
        expected=root / "installers" / "windows",
    )
    for image in constants.project.qemu_images[2:]:
        source: object = image.source
        if not isinstance(source, utm_qemu_export.WindowsIsoSource):
            msg: str = "expected a Windows ISO source"
            raise TypeError(msg)
        stem: str = f"windows-{source.architecture}-qemu"
        expect(
            actual=source.iso,
            expected=constants.windows_isos / f"{stem}.iso",
        )
        expect(
            actual=source.python_installer,
            expected=constants.windows_installers / f"{stem}.exe",
        )
    arm64: object = constants.project.qemu_images[2].source
    if not isinstance(arm64, utm_qemu_export.WindowsIsoSource):
        msg = "expected a Windows ISO source"
        raise TypeError(msg)
    expect(
        actual=arm64.driver_iso,
        expected=constants.windows_isos / "windows-arm64-qemu-drivers.iso",
    )


def test_provisioning_specs() -> None:
    """Linux rotates the SSH key while Windows keeps its identity."""
    check(
        condition=utm_qemu_export.Constants.linux.require_ssh,
        reason="expected truthy",
    )
    check(
        condition=utm_qemu_export.Constants.linux.rotate_ssh_key,
        reason="expected truthy",
    )
    check(
        condition=utm_qemu_export.Constants.linux.require_python,
        reason="expected truthy",
    )
    check(
        condition=utm_qemu_export.Constants.windows.require_ssh,
        reason="expected truthy",
    )
    check(
        condition=not utm_qemu_export.Constants.windows.rotate_ssh_key,
        reason="Windows must not rotate the bootstrap key",
    )
    check(
        condition=utm_qemu_export.Constants.windows.require_python,
        reason="expected truthy",
    )
    expect(
        actual=tuple(
            image.provisioning
            for image in utm_qemu_export.Constants.project.qemu_images
        ),
        expected=(
            utm_qemu_export.Constants.linux,
            utm_qemu_export.Constants.linux,
            utm_qemu_export.Constants.windows,
            utm_qemu_export.Constants.windows,
        ),
    )


def test_main_dispatches_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    """``main`` forwards to ``qemu_cli.main`` with the dev images root.

    Args:
        monkeypatch: Monkeypatch fixture supplied by pytest.

    """
    captured: dict[str, object] = {}

    def fake_main(**kwargs: object) -> None:
        """Capture forwarded CLI arguments.

        Args:
            **kwargs: Forwarded CLI arguments.

        """
        captured.update(kwargs)

    monkeypatch.setattr(target="tools.conjure.qemu_cli.main", name=fake_main)
    utm_qemu_export.main(arguments=["worker", "ps"])
    expect(actual=captured["arguments"], expected=["worker", "ps"])
    expect(
        actual=captured["default_images"],
        expected=utm_qemu_export.Constants.images,
    )


def test_main_builds_declared_project(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """No arguments and ``build-project`` build the embedded declaration.

    Args:
        monkeypatch: Monkeypatch fixture supplied by pytest.
        capsys: Standard-stream capture supplied by pytest.

    """
    expected: utm_qemu_export.ProjectResult = utm_qemu_export.ProjectResult(
        qemu_archives=(Path("linux-arm64-qemu.tar.xz"),),
        docker_archives=(Path("linux-arm64-docker.tar"),),
    )

    def fake_build() -> utm_qemu_export.ProjectResult:
        """Return a deterministic project result.

        Returns:
            Synthetic project build result.

        """
        return expected

    monkeypatch.setattr(
        target="tools_pipelines.conjure.utm_qemu_export.build",
        name=fake_build,
    )
    monkeypatch.setattr(
        target="tools_pipelines.conjure.utm_qemu_export.argv",
        name=["utm_qemu_export.py"],
    )
    output: StringIO = StringIO()
    monkeypatch.setattr(
        target="tools_pipelines.conjure.utm_qemu_export.stdout",
        name=output,
    )
    utm_qemu_export.main()
    first: str = output.getvalue()
    output.seek(0)
    output.truncate(0)
    utm_qemu_export.main(arguments=["build-project"])
    second: str = output.getvalue()
    expect(actual=capsys.readouterr().out, expected="")
    expect(actual=first, expected=second)
    check(
        condition="linux-arm64-qemu.tar.xz" in first,
        reason="project result must list the QEMU archive",
    )


def test_build_delegates_to_worker_project(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``build`` sends the embedded project to ``build_project``.

    Args:
        monkeypatch: Monkeypatch fixture supplied by pytest.

    """
    sentinel: object = object()
    captured: dict[str, object] = {}

    def fake_build_project(**kwargs: object) -> object:
        """Capture the project and return a sentinel result.

        Args:
            **kwargs: Forwarded project-builder arguments.

        Returns:
            Sentinel build result.

        """
        captured.update(kwargs)
        return sentinel

    monkeypatch.setattr(
        target="tools_pipelines.conjure.utm_qemu_export.build_project",
        name=fake_build_project,
    )
    check(
        condition=utm_qemu_export.build() is sentinel,
        reason="build must return the build_project result",
    )
    check(
        condition=getattr(captured["project"], "qemu_images", None)
        == utm_qemu_export.Constants.project.qemu_images,
        reason="build must preserve the module project declarations",
    )


def test_build_project_accepts_image_selection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``--image`` is repeatable and reaches ``build`` as a tuple.

    Args:
        monkeypatch: Monkeypatch fixture supplied by pytest.

    """
    captured: dict[str, object] = {}

    def fake_build(**kwargs: object) -> utm_qemu_export.ProjectResult:
        """Capture build arguments and return an empty result.

        Args:
            **kwargs: Arguments forwarded by ``main``.

        Returns:
            An empty project result.

        """
        captured.update(kwargs)
        return utm_qemu_export.ProjectResult(
            qemu_archives=(),
            docker_archives=(),
        )

    monkeypatch.setattr(
        target="tools_pipelines.conjure.utm_qemu_export.build",
        name=fake_build,
    )
    monkeypatch.setattr(
        target="tools_pipelines.conjure.utm_qemu_export.stdout",
        name=StringIO(),
    )
    utm_qemu_export.main(
        arguments=[
            "build-project",
            "--image",
            "windows-arm64",
            "--image",
            "docker",
        ],
    )
    expect(actual=captured["images"], expected=("windows-arm64", "docker"))


def test_build_narrows_the_declared_project(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``build(images=...)`` hands only the selected images to the builder.

    Args:
        monkeypatch: Monkeypatch fixture supplied by pytest.

    """
    captured: dict[str, object] = {}

    def fake_build_project(**kwargs: object) -> object:
        """Capture the narrowed project.

        Args:
            **kwargs: Forwarded project-builder arguments.

        Returns:
            Sentinel build result.

        """
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(
        target="tools_pipelines.conjure.utm_qemu_export.build_project",
        name=fake_build_project,
    )
    _ = utm_qemu_export.build(images=("windows-arm64",))
    project: object = captured["project"]
    expect(
        actual=tuple(
            image.name for image in getattr(project, "qemu_images", ())
        ),
        expected=("windows-arm64",),
    )
    expect(actual=getattr(project, "docker_images", None), expected=())


def test_all_exports_resolve() -> None:
    """Every name in ``__all__`` is bound on the module."""
    missing: list[str] = [
        name
        for name in utm_qemu_export.__all__
        if not hasattr(utm_qemu_export, name)
    ]
    expect(actual=missing, expected=[])
