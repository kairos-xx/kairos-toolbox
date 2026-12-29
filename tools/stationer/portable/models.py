"""Public immutable models used by Stationer portable backend."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


class Target(StrEnum):
    """Supported native build targets.

    Attributes:
        WINDOWS_X86_64: Windows on 64-bit x86.
        WINDOWS_ARM64: Windows on 64-bit ARM.
        LINUX_X86_64: Linux on 64-bit x86.
        LINUX_ARM64: Linux on 64-bit ARM.
        MACOS_UNIVERSAL2: macOS Universal 2 (arm64 + x86_64).

    """

    WINDOWS_X86_64 = "windows-x86_64"
    WINDOWS_ARM64 = "windows-arm64"
    LINUX_X86_64 = "linux-x86_64"
    LINUX_ARM64 = "linux-arm64"
    MACOS_UNIVERSAL2 = "macos-universal2"


class UpgradePolicy(StrEnum):
    """Persistent-resource upgrade policy.

    Attributes:
        PRESERVE: Never overwrite a materialized resource.
        REPLACE: Always overwrite a materialized resource.
        VERSIONED: Overwrite only when the application version changed.

    """

    PRESERVE = "preserve"
    REPLACE = "replace"
    VERSIONED = "versioned"


class ResourceMode(StrEnum):
    """Resource materialization policy.

    Attributes:
        TEMP: Extract for one run, then discard.
        CACHE: Extract into a shared cache location.
        PERSISTENT: Extract into a permanent per-application location.

    """

    TEMP = "temp"
    CACHE = "cache"
    PERSISTENT = "persistent"


class ResourceKind(StrEnum):
    """Resource semantic type.

    Attributes:
        PYZ: The Python zipapp the container runs.
        PRE_RUN: Hook executed before the PYZ.
        POST_RUN: Hook executed after the PYZ.
        SQLITE: Seeded persistent SQLite database.
        FILE: Arbitrary embedded file.
        ICON: Application icon image.
        BOOTSTRAP: Hook that provisions the runtime before the PYZ.

    """

    PYZ = "pyz"
    PRE_RUN = "pre_run"
    POST_RUN = "post_run"
    SQLITE = "sqlite"
    FILE = "file"
    ICON = "icon"
    BOOTSTRAP = "bootstrap"


@dataclass(frozen=True, slots=True, kw_only=True)
class ArgumentRouting:
    """Select native invocation arguments for each runtime stage.

    Selectors use ``*`` for all arguments, zero-based integers for positional
    arguments, and ``--name`` / ``--name=*`` for named options.

    Attributes:
        pre: Selectors routed to the pre-run hook.
        pyz: Selectors routed to the PYZ.
        post: Selectors routed to the post-run hook.

    """

    pre: tuple[str, ...] = ()
    pyz: tuple[str, ...] = ("*",)
    post: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class Resource:
    """Describe an arbitrary embedded resource.

    Attributes:
        name: Resource name inside the container.
        source: Local file embedded into the container.
        mode: Materialization policy.
        executable: Materialize with the executable bit.
        environment: Optional environment name restricting materialization.
        upgrade: Persistent-resource upgrade policy.

    """

    name: str
    source: Path
    mode: ResourceMode = ResourceMode.CACHE
    executable: bool = False
    environment: str | None = None
    upgrade: UpgradePolicy = UpgradePolicy.PRESERVE


@dataclass(frozen=True, slots=True, kw_only=True)
class SQLiteSeed:
    """Describe a persistent SQLite seed database.

    Attributes:
        name: Database name inside the container.
        source: Local database file embedded into the container.
        environment: Optional environment name restricting materialization.

    """

    name: str
    source: Path
    environment: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ContainerResource:
    """Describe one resource stored in a built container.

    Attributes:
        name: Resource name inside the container.
        kind: Resource semantic type.
        mode: Materialization policy.
        offset: Byte offset of the payload inside the container.
        size: Payload size in bytes.
        sha256: Hex-encoded payload digest.
        executable: Materialize with the executable bit.

    """

    name: str
    kind: ResourceKind
    mode: ResourceMode
    offset: int
    size: int
    sha256: str
    executable: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class BuildArtifact:
    """Describe one generated native artifact.

    Attributes:
        target: Build target the artifact serves.
        path: Generated file or app bundle.

    """

    target: Target
    path: Path


@dataclass(frozen=True, slots=True, kw_only=True)
class BuildResult:
    """Return all artifacts from one build.

    Attributes:
        artifacts: Generated artifacts, one per requested target.

    """

    artifacts: tuple[BuildArtifact, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class BuildOptions:
    """Immutable configuration for one native application build.

    Attributes:
        name: Application name used for artifacts and metadata.
        pyz: Python zipapp embedded and run by the container.
        version: Application version recorded in metadata.
        identifier: Bundle identifier recorded in metadata.
        icon: Optional canonical PNG icon.
        pre_run_windows: Optional hook run before the PYZ on Windows.
        pre_run_posix: Optional hook run before the PYZ on POSIX hosts.
        post_run_windows: Optional hook run after the PYZ on Windows.
        post_run_posix: Optional hook run after the PYZ on POSIX hosts.
        arguments: Runtime argument routing selectors.
        resources: Arbitrary embedded resources.
        sqlite: Persistent SQLite seed databases.
        sign_macos_identity: Optional codesign identity for macOS builds.
        sign_windows_certificate: Optional PKCS#12 certificate for Windows.
        sign_windows_password: Optional certificate password for Windows.
        installer: Whether to bundle the graphical installer flow.

    """

    name: str
    pyz: Path
    version: str = "1.0.0"
    identifier: str = "local.stationer.application"
    icon: Path | None = None
    pre_run_windows: Path | None = None
    pre_run_posix: Path | None = None
    post_run_windows: Path | None = None
    post_run_posix: Path | None = None
    arguments: ArgumentRouting = field(default_factory=ArgumentRouting)
    resources: tuple[Resource, ...] = ()
    sqlite: tuple[SQLiteSeed, ...] = ()
    sign_macos_identity: str | None = None
    sign_windows_certificate: Path | None = None
    sign_windows_password: str | None = None
    installer: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class PortableSelection:
    """Select the portable matrix cells an invocation covers.

    Attributes:
        platforms: Operating systems to build; empty means all.
        architecture: Optional CPU selector such as ``all`` or ``arm64``.

    """

    platforms: tuple[str, ...] = ()
    architecture: str | None = None
