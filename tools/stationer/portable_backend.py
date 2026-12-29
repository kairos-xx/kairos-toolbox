"""Build Stationer artifacts with the embedded-launcher backend."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from shutil import copy2, make_archive
from tempfile import TemporaryDirectory
from time import monotonic
from typing import TYPE_CHECKING, Final, cast, final

from tools.stationer.build_report import BuildReport, BuildSource
from tools.stationer.builder import (
    ArtifactUtilities,
    BuildResult,
    PlatformName,
    ProjectConfig,
)
from tools.stationer.installer_support import (
    ensure_python_ps1,
    ensure_python_sh,
)
from tools.stationer.layout import Cell, bin_cell, kind_of
from tools.stationer.portable.bootstrap import (
    BootstrapAssets,
    BootstrapBuilder,
    BootstrapPlatform,
)
from tools.stationer.portable.builder import Builder as LauncherBuilder
from tools.stationer.portable.models import (
    BuildOptions,
    PortableSelection,
    Resource,
    ResourceMode,
    Target,
)
from tools.stationer.pyz_builder import PyzBuilder, PyzConfig, PyzTarget

if TYPE_CHECKING:
    from tools.stationer.builder import BuildConfiguration


@dataclass(frozen=True, slots=True, kw_only=True)
class PortableBuildRequest:
    """Describe one portable-backend build.

    Attributes:
        configuration: Validated Stationer project configuration.
        manifest: Stationer manifest containing ``[pyz]``.
        output: Build output root.
        selection: Operating-system and CPU matrix selection.
        invocation: Rebuild command recorded in ``BUILD.md``.
        installer: Whether this artifact bootstraps the PySide installer.

    """

    configuration: BuildConfiguration
    manifest: Path
    output: Path
    selection: PortableSelection
    invocation: str
    installer: bool = False


@final
class PortableBackend:
    """Implement Stationer's embedded-launcher backend.

    The backend consumes the same Stationer manifest and matrix selection as
    Docker and VM builds. It cross-builds a target ``.pyz`` and embeds it in
    the embedded launcher container without exposing a second CLI or
    configuration surface.
    """

    def __init__(self) -> None:
        """Initialize the backend's concrete builders."""
        self._pyz: Final[PyzBuilder] = PyzBuilder()

    def build(
        self,
        *,
        request: PortableBuildRequest,
    ) -> tuple[BuildResult, ...]:
        """Build the selected platform matrix with launcher containers.

        Args:
            request: Configuration, target matrix and output paths.

        Returns:
            Uniform Stationer results for every built launcher.

        """
        project: ProjectConfig = request.configuration.project
        config: PyzConfig = PyzConfig.load(
            manifest=request.manifest,
            project_root=project.root,
            default_name=project.name,
        )
        results: tuple[BuildResult, ...] = tuple(
            self._cell(
                configuration=request.configuration,
                config=config,
                output=request.output,
                cell=cell,
                installer=request.installer,
            )
            for cell in PyzTarget.cells(
                platforms=request.selection.platforms,
                architecture=request.selection.architecture,
            )
        )
        _ = BuildReport.write(
            output=request.output,
            source=BuildSource(
                name=project.name,
                version=project.version,
                root=project.root,
                invocation=request.invocation,
            ),
            results=results,
        )
        return results

    @staticmethod
    def _target(*, cell: PyzTarget) -> Target:
        """Map a Stationer matrix cell to a launcher target.

        Args:
            cell: Stationer matrix cell.

        Returns:
            Embedded-launcher target.

        """
        if cell.platform_name == "macos":
            return Target.MACOS_UNIVERSAL2
        suffix: str = "ARM64" if cell.architecture == "arm64" else "X86_64"
        return Target[f"{cell.platform_name.upper()}_{suffix}"]

    @staticmethod
    def _collect(*, source: Path, destination: Path, name: str) -> Path:
        """Copy a launcher or archive an application bundle.

        Args:
            source: Generated launcher file or ``.app`` directory.
            destination: Stationer cell's portable output folder.
            name: Versioned artifact base name.

        Returns:
            Final artifact file.

        """
        if source.is_dir():
            base: Path = destination / name
            archive: str = make_archive(
                base_name=str(object=base),
                format="zip",
                root_dir=source.parent,
                base_dir=source.name,
            )
            return Path(archive)
        target: Path = destination / name
        _ = copy2(src=source, dst=target)
        return target

    def _cell(
        self,
        *,
        configuration: BuildConfiguration,
        config: PyzConfig,
        output: Path,
        cell: PyzTarget,
        installer: bool,
    ) -> BuildResult:
        """Build one portable matrix cell.

        Args:
            configuration: Project configuration.
            config: Zipapp configuration.
            output: Build output root.
            cell: Target platform, CPU and ABI.
            installer: Whether to embed the GUI bootstrap runtime.

        Returns:
            Uniform build result.

        """
        started_at: float = monotonic()
        project: ProjectConfig = configuration.project
        package: Path = bin_cell(
            root=output,
            cell=Cell(
                platform_name=cell.platform_name,
                architecture=cell.architecture,
                abi=cell.abi,
                kind=kind_of(project_path=project.root),
                name=project.name,
            ),
        )
        destination: Path = package / "portable"
        destination.mkdir(parents=True, exist_ok=True)
        pyz: Path = self._pyz.build(
            project=project,
            config=config,
            output=ArtifactUtilities.pyz_folder(package=package),
            target=cell,
        )
        target: Target = self._target(cell=cell)
        with TemporaryDirectory(prefix="stationer-portable-") as raw:
            scratch: Path = Path(raw)
            bootstrap: BootstrapAssets | None = (
                BootstrapBuilder.generate(
                    platform=cast(
                        typ="BootstrapPlatform",
                        val=cell.platform_name,
                    ),
                    output=scratch / "bootstrap",
                )
                if installer
                else None
            )
            ensure_posix: Path = scratch / "ensure-python.sh"
            ensure_windows: Path = scratch / "ensure-python.ps1"
            if installer:
                ensure_posix.write_text(
                    data=ensure_python_sh(),
                    encoding="utf-8",
                )
                ensure_posix.chmod(mode=0o700)
                ensure_windows.write_text(
                    data=ensure_python_ps1(),
                    encoding="utf-8",
                )
            built: Path = (
                LauncherBuilder(
                    options=BuildOptions(
                        name=project.name,
                        pyz=pyz,
                        version=project.version,
                        identifier=project.identifier,
                        pre_run_windows=(
                            bootstrap.hook
                            if bootstrap is not None
                            and cell.platform_name == "windows"
                            else None
                        ),
                        pre_run_posix=(
                            bootstrap.hook
                            if bootstrap is not None
                            and cell.platform_name != "windows"
                            else project.hooks.init_posix
                        ),
                        post_run_posix=project.hooks.end_posix,
                        resources=(
                            (
                                Resource(
                                    name="installer-requirements.txt",
                                    source=bootstrap.requirements,
                                    mode=ResourceMode.CACHE,
                                ),
                                Resource(
                                    name="ensure-python.sh",
                                    source=ensure_posix,
                                    mode=ResourceMode.CACHE,
                                    executable=True,
                                ),
                                Resource(
                                    name="ensure-python.ps1",
                                    source=ensure_windows,
                                    mode=ResourceMode.CACHE,
                                ),
                            )
                            if installer and bootstrap is not None
                            else ()
                        ),
                        installer=installer,
                    ),
                )
                .build(targets=(target,), output=scratch)
                .artifacts[0]
                .path
            )
            artifact: Path = self._collect(
                source=built,
                destination=destination,
                name=(
                    f"{project.name}-{project.version}-{cell.tag}"
                    + (".exe" if cell.platform_name == "windows" else "")
                ),
            )
        return BuildResult(
            platform=cast(typ="PlatformName", val=cell.platform_name),
            architecture=cell.architecture,
            abi=cell.abi,
            backend="portable",
            executable=artifact,
            installer=artifact if installer else None,
            executable_sha256=ArtifactUtilities.digest(path=artifact),
            installer_sha256=(
                ArtifactUtilities.digest(path=artifact) if installer else ""
            ),
            duration_seconds=monotonic() - started_at,
        )
