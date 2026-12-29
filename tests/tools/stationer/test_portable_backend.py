# Copyright (c) 2026 Project contributors.
"""Exercise the portable backend and its API dispatch."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final, final

from tools.stationer import api as stationer_api
from tools.stationer.api import BuildRequest, Stationer
from tools.stationer.builder import (
    BuildConfiguration,
    BuildResult,
    LinuxConfig,
    MacOSConfig,
    ProjectConfig,
)
from tools.stationer.portable.models import (
    BuildArtifact,
    PortableSelection,
    Target,
)
from tools.stationer.portable.models import BuildResult as PortableResult
from tools.stationer.portable_backend import (
    PortableBackend,
    PortableBuildRequest,
)
from tools.stationer.pyz_builder import PyzBuilder

from .helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


@final
class Constants:
    """Group test constants.

    Attributes:
        windows_cells: Windows amd64 selection produces one matrix cell.
        expected_backend: Portable results carry the portable backend.
        pyz_calls: Each cell issues one zipapp build.
        linux_cells: One Linux selection with one ABI produces two cells.

    """

    windows_cells: Final[int] = 1
    expected_backend: Final[str] = "portable"
    pyz_calls: Final[int] = 1
    linux_cells: Final[int] = 2


def _configuration(*, root: Path) -> BuildConfiguration:
    """Build a minimal validated configuration.

    Args:
        root: Project root.

    Returns:
        The configuration.

    """
    root.mkdir(parents=True, exist_ok=True)
    (root / "app.py").write_text(data="print('ok')\n", encoding="utf-8")
    (root / "boot.py").write_text(data="print('boot')\n", encoding="utf-8")
    return BuildConfiguration(
        project=ProjectConfig(
            root=root,
            name="demo",
            version="1.2.3",
            entrypoint=root / "app.py",
            identifier="dev.example.demo",
            console=True,
            pyinstaller_args=(),
            pip_args=(),
        ),
        linux=LinuxConfig(
            docker_platform="linux/amd64",
            image="img",
            maintainer="M",
            description="D",
        ),
        macos=MacOSConfig(python="python3", signing_identity=None),
        windows=None,
    )


def _manifest(*, tmp_path: Path) -> Path:
    """Write a manifest pointing at the project's bootstrap.

    Args:
        tmp_path: Scratch directory.

    Returns:
        The manifest path.

    """
    manifest: Path = tmp_path / "manifest.toml"
    manifest.write_text(
        data='[pyz]\nbootstrap = "boot.py"\n',
        encoding="utf-8",
    )
    return manifest


def _stub_builders(
    *,
    monkeypatch: pytest.MonkeyPatch,
    artifact_dir: bool,
    pyz_calls: list[Path],
) -> None:
    """Replace native builders with deterministic fakes.

    Args:
        monkeypatch: Fixture patching attributes.
        artifact_dir: Return a directory instead of a file artifact.
        pyz_calls: Records each ``.pyz`` output folder.

    """

    def pyz_build(
        _self: PyzBuilder,
        *,
        project: ProjectConfig,
        config: object,
        output: Path,
        target: object,
    ) -> Path:
        """Record the zipapp build and emit a stub archive.

        Args:
            _self: Patched builder instance (unused).
            project: Project configuration (unused).
            config: Build configuration (unused).
            output: Artifact output directory recorded by the stub.
            target: Native target (unused).

        Returns:
            Path of the emitted stub archive.

        """
        pyz_calls.append(output)
        _ = (project, config, target)
        pyz: Path = output / "demo.pyz"
        pyz.parent.mkdir(parents=True, exist_ok=True)
        pyz.write_bytes(data=b"pyz")
        return pyz

    class FakeLauncher:
        """Pretend to compile and package a launcher."""

        def __init__(self, *, options: object) -> None:
            """Accept the build options.

            Args:
                options: Launcher options (unused).

            """

        @staticmethod
        def build(
            *,
            targets: tuple[Target, ...],
            output: Path,
        ) -> PortableResult:
            """Emit a fake artifact file or directory.

            Args:
                targets: Requested targets.
                output: Build scratch directory.

            Returns:
                One artifact result.

            """
            output.mkdir(parents=True, exist_ok=True)
            target: Target = targets[0]
            path: Path = output / ("app.app" if artifact_dir else "app")
            if artifact_dir:
                path.mkdir(parents=True)
                (path / "Contents").mkdir()
                (path / "Contents" / "x").write_bytes(data=b"x")
            else:
                path.write_bytes(data=b"native")
            return PortableResult(
                artifacts=(BuildArtifact(target=target, path=path),),
            )

    monkeypatch.setattr(target=PyzBuilder, name="build", value=pyz_build)
    monkeypatch.setattr(
        target="tools.stationer.portable_backend.LauncherBuilder",
        name=FakeLauncher,
    )


def test_portable_backend_builds_cells(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A Windows cell produces a copied portable artifact.

    Args:
        monkeypatch: Fixture patching attributes.
        tmp_path: Scratch directory.

    """
    root: Path = tmp_path / "project"
    calls: list[Path] = []
    _stub_builders(
        monkeypatch=monkeypatch,
        artifact_dir=False,
        pyz_calls=calls,
    )
    results: tuple[BuildResult, ...] = PortableBackend().build(
        request=PortableBuildRequest(
            configuration=_configuration(root=root),
            manifest=_manifest(tmp_path=tmp_path),
            output=tmp_path / "out",
            selection=PortableSelection(
                platforms=("windows",),
                architecture="amd64",
            ),
            invocation="stationer",
        ),
    )
    expect(actual=len(results), expected=Constants.windows_cells)
    result: BuildResult = results[0]
    expect(actual=result.backend, expected=Constants.expected_backend)
    expect(actual=result.platform, expected="windows")
    check(
        condition=result.executable.is_file(),
        reason="the portable artifact should exist",
    )
    check(
        condition=bool(result.executable_sha256),
        reason="the artifact should be hashed",
    )
    expect(actual=len(calls), expected=Constants.pyz_calls)


def test_portable_backend_archives_bundles(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A macOS cell zips the ``.app`` directory artifact.

    Args:
        monkeypatch: Fixture patching attributes.
        tmp_path: Scratch directory.

    """
    root: Path = tmp_path / "project"
    calls: list[Path] = []
    _stub_builders(monkeypatch=monkeypatch, artifact_dir=True, pyz_calls=calls)
    results: tuple[BuildResult, ...] = PortableBackend().build(
        request=PortableBuildRequest(
            configuration=_configuration(root=root),
            manifest=_manifest(tmp_path=tmp_path),
            output=tmp_path / "out",
            selection=PortableSelection(
                platforms=("macos",),
                architecture="arm64",
            ),
            invocation="stationer",
        ),
    )
    expect(actual=len(results), expected=Constants.windows_cells)
    artifact: Path = results[0].executable
    check(
        condition=artifact.suffix == ".zip",
        reason="an application bundle should be zipped",
    )


def test_stationer_dispatches_portable(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """``Backend.PORTABLE`` routes through ``PortableBackend``.

    Args:
        monkeypatch: Fixture patching attributes.
        tmp_path: Scratch directory.

    """
    configuration: BuildConfiguration = _configuration(
        root=tmp_path / "project",
    )
    calls: list[PortableBuildRequest] = []

    class FakeBackend:
        """Pretend to be the portable backend."""

        @staticmethod
        def build(*, request: PortableBuildRequest) -> tuple[()]:
            """Record the request.

            Args:
                request: Forwarded build request.

            Returns:
                No results.

            """
            calls.append(request)
            return ()

    def load_stub(**_kwargs: object) -> BuildConfiguration:
        """Return the prepared configuration.

        Args:
            _kwargs: Forwarded loader arguments (unused).

        Returns:
            The prepared build configuration.

        """
        return configuration

    monkeypatch.setattr(
        target=stationer_api.ManifestLoader,
        name="load",
        value=load_stub,
    )
    monkeypatch.setattr(
        target=stationer_api,
        name="PortableBackend",
        value=FakeBackend,
    )
    results: tuple[BuildResult, ...] = Stationer.build(
        request=BuildRequest(
            project=tmp_path / "project",
            manifest=tmp_path / "manifest.toml",
            output=tmp_path / "out",
            platforms=("linux",),
            backend=stationer_api.Backend.PORTABLE,
        ),
    )
    expect(actual=results, expected=())
    expect(actual=len(calls), expected=1)
    expect(actual=calls[0].selection.platforms, expected=("linux",))
