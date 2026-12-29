"""Uniform Python API for Stationer build backends."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, final

from tools.stationer.builder import (
    BuildConfiguration,
    BuildResult,
    ManifestLoader,
    PlatformName,
    ProgressDisplay,
    ReleaseBuilder,
)
from tools.stationer.portable.models import PortableSelection
from tools.stationer.portable_backend import (
    PortableBackend,
    PortableBuildRequest,
)

if TYPE_CHECKING:
    from pathlib import Path


class Backend(StrEnum):
    """Execution environment used to produce native output.

    Attributes:
        AUTO: Select local, Docker or VM from the target and manifest.
        DOCKER: Force the Linux Docker builder.
        VM: Force an SSH-accessible VM builder.
        PORTABLE: Cross-build an embedded zipapp launcher.

    """

    AUTO = "auto"
    DOCKER = "docker"
    VM = "vm"
    PORTABLE = "portable"


@dataclass(frozen=True, slots=True, kw_only=True)
class BuildRequest:
    """Describe one backend-independent Stationer build.

    Attributes:
        project: Python project root.
        manifest: Stationer manifest.
        output: Build output root.
        platforms: Target operating systems.
        architecture: CPU selection or ``None`` for the matrix default.
        backend: Execution backend.
        invocation: Rebuild command recorded in the report.
        installer: Build the portable artifact as a GUI installer.

    """

    project: Path
    manifest: Path
    output: Path
    platforms: tuple[PlatformName, ...] = ("macos", "linux", "windows")
    architecture: str | None = None
    backend: Backend = Backend.AUTO
    invocation: str = "python -m tools.stationer"
    installer: bool = False


@final
class Stationer:
    """Dispatch uniform requests to local, Docker, VM or portable builders."""

    @staticmethod
    def build(*, request: BuildRequest) -> tuple[BuildResult, ...]:
        """Build a request and return uniform artifact records.

        Args:
            request: Backend-independent build request.

        Returns:
            One result per produced platform matrix cell.

        """
        configuration: BuildConfiguration = ManifestLoader.load(
            manifest=request.manifest,
            project_root=request.project,
            platforms=(
                ("linux",)
                if request.backend is Backend.PORTABLE
                else request.platforms
            ),
        )
        if request.backend is Backend.PORTABLE:
            return PortableBackend().build(
                request=PortableBuildRequest(
                    configuration=configuration,
                    manifest=request.manifest,
                    output=request.output,
                    selection=PortableSelection(
                        platforms=request.platforms,
                        architecture=request.architecture,
                    ),
                    invocation=request.invocation,
                    installer=request.installer,
                ),
            )
        display: ProgressDisplay = ProgressDisplay()
        architectures: tuple[str, ...] = (
            ("native",)
            if request.architecture is None
            else ("arm64", "amd64")
            if request.architecture == "all"
            else (request.architecture,)
        )
        return ReleaseBuilder(
            progress=display.update,
            backend=request.backend.value,
        ).build(
            configuration=configuration,
            output=request.output,
            platforms=request.platforms,
            invocation=request.invocation,
            macos_architectures=architectures,
        )
