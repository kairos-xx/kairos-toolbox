"""Native artifact builder."""

from __future__ import annotations

from pathlib import Path
from plistlib import dump
from shutil import which
from subprocess import run
from sys import platform
from tempfile import TemporaryDirectory
from typing import final

from tools.stationer.portable.errors import ToolchainError
from tools.stationer.portable.format import Format
from tools.stationer.portable.icons import Icons
from tools.stationer.portable.models import (
    BuildArtifact,
    BuildOptions,
    BuildResult,
    ResourceKind,
    ResourceMode,
    Target,
)
from tools.stationer.portable.native_progress import (
    NativeProgressWindow,
    WindowConfig,
)
from tools.stationer.portable.signing import Signing
from tools.stationer.portable.toolchains import Toolchains


@final
class Builder:
    """Build Stationer portable backend native artifacts."""

    def __init__(self, *, options: BuildOptions) -> None:
        """Initialize a build.

        Args:
            options: Immutable build configuration.

        """
        self.options: BuildOptions = options
        self._progress_windows: dict[Target, Path] = {}

    @staticmethod
    def selector_literal(*, selectors: tuple[str, ...]) -> str:
        """Encode selectors as an escaped C string.

        Args:
            selectors: Argument routing selectors.

        Returns:
            The quoted, escaped C string literal.

        """
        joined: str = "\x1f".join(selectors)
        escaped: str = (
            joined.replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("\x1f", "\\x1f")
        )
        return f'"{escaped}"'

    @staticmethod
    def require(*, names: tuple[str, ...]) -> str:
        """Resolve the first available executable.

        Args:
            names: Executable names in preference order.

        Returns:
            The resolved executable path.

        Raises:
            ToolchainError: When none of the names resolves.

        """
        resolved: str | None = next(
            (path for name in names if (path := which(cmd=name)) is not None),
            None,
        )
        if resolved is None:
            resolved = Toolchains.provision(names=names)
        if resolved is None:
            msg: str = f"Required tool unavailable: {' or '.join(names)}"
            raise ToolchainError(msg)
        return resolved

    def build(
        self,
        *,
        targets: tuple[Target, ...],
        output: Path,
    ) -> BuildResult:
        """Build every requested target.

        Args:
            targets: Targets to build.
            output: Artifact output directory.

        Returns:
            The generated artifacts.

        """
        self.validate()
        output.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix="stationer-portable-") as raw:
            work: Path = Path(raw)
            source: Path = self._specialized_source(work=work)
            artifacts: tuple[BuildArtifact, ...] = tuple(
                BuildArtifact(
                    target=target,
                    path=self.target(
                        target=target,
                        output=output,
                        source=source,
                        work=work,
                    ),
                )
                for target in targets
            )
        return BuildResult(artifacts=artifacts)

    def validate(self) -> None:
        """Validate application inputs.

        Raises:
            FileNotFoundError: When the configured PYZ does not exist.

        """
        if not self.options.pyz.is_file():
            raise FileNotFoundError(self.options.pyz)
        if self.options.icon is not None:
            Icons.validate(source=self.options.icon)

    def embedded(
        self,
        *,
        target: Target,
    ) -> tuple[tuple[str, ResourceKind, ResourceMode, Path, bool], ...]:
        """Build the resource list for one target.

        Args:
            target: Build target the resources serve.

        Returns:
            ``(name, kind, mode, source, executable)`` resource tuples.

        """
        options: BuildOptions = self.options
        entries: list[tuple[str, ResourceKind, ResourceMode, Path, bool]] = [
            (
                "application.pyz",
                ResourceKind.PYZ,
                ResourceMode.CACHE,
                options.pyz,
                False,
            ),
        ]
        windows: bool = target in (Target.WINDOWS_X86_64, Target.WINDOWS_ARM64)
        hook: Path | None = (
            options.pre_run_windows if windows else options.pre_run_posix
        )
        if hook is not None:
            entries.append(
                (
                    "pre-run.cmd" if windows else "pre-run.sh",
                    ResourceKind.PRE_RUN,
                    ResourceMode.TEMP,
                    hook,
                    True,
                ),
            )
        post_hook: Path | None = (
            options.post_run_windows if windows else options.post_run_posix
        )
        if post_hook is not None:
            entries.append(
                (
                    "post-run.cmd" if windows else "post-run.sh",
                    ResourceKind.POST_RUN,
                    ResourceMode.TEMP,
                    post_hook,
                    True,
                ),
            )
        entries.extend(
            (
                seed.name,
                ResourceKind.SQLITE,
                ResourceMode.PERSISTENT,
                seed.source,
                False,
            )
            for seed in options.sqlite
        )
        entries.extend(
            (
                resource.name,
                ResourceKind.FILE,
                resource.mode,
                resource.source,
                resource.executable,
            )
            for resource in options.resources
        )
        if options.icon is not None and target in (
            Target.LINUX_X86_64,
            Target.LINUX_ARM64,
        ):
            entries.append(
                (
                    "icon.png",
                    ResourceKind.ICON,
                    ResourceMode.CACHE,
                    options.icon,
                    False,
                ),
            )
        if (progress := self._progress_windows.get(target)) is not None:
            entries.append(
                (
                    "progress-window.exe"
                    if target in (Target.WINDOWS_X86_64, Target.WINDOWS_ARM64)
                    else "progress-window",
                    ResourceKind.BOOTSTRAP,
                    ResourceMode.TEMP,
                    progress,
                    True,
                ),
            )
        return tuple(entries)

    def target(
        self,
        *,
        target: Target,
        output: Path,
        source: Path,
        work: Path,
    ) -> Path:
        """Build one target.

        Args:
            target: Build target.
            output: Artifact output directory.
            source: Specialized launcher source.
            work: Scratch build directory.

        Returns:
            The generated artifact.

        """
        if self.options.installer:
            self._progress_windows[target] = self._build_progress_window(
                target=target,
                work=work,
            )
        if target in (Target.WINDOWS_X86_64, Target.WINDOWS_ARM64):
            return self.windows(
                target=target,
                output=output,
                source=source,
                work=work,
            )
        if target in (Target.LINUX_X86_64, Target.LINUX_ARM64):
            return self.linux(target=target, output=output, source=source)
        return self.macos(output=output, source=source, work=work)

    def windows(
        self,
        *,
        target: Target,
        output: Path,
        source: Path,
        work: Path,
    ) -> Path:
        """Build Windows PE.

        Args:
            target: Windows build target.
            output: Artifact output directory.
            source: Specialized launcher source.
            work: Scratch build directory.

        Returns:
            The generated executable.

        """
        options: BuildOptions = self.options
        prefix: str = (
            "x86_64-w64-mingw32"
            if target is Target.WINDOWS_X86_64
            else "aarch64-w64-mingw32"
        )
        compiler: str = self.require(names=(f"{prefix}-gcc",))
        directory: Path = output / target.value
        directory.mkdir(parents=True, exist_ok=True)
        artifact: Path = directory / f"{options.name}.exe"
        command: list[str] = [compiler, "-Os", "-s", str(object=source)]
        if options.icon is not None:
            ico: Path = Icons.ico(
                source=options.icon,
                destination=work / "application.ico",
            )
            rc: Path = work / "application.rc"
            res: Path = work / "application.res"
            rc.write_text(
                data=f'1 ICON "{ico.as_posix()}"\n',
                encoding="utf-8",
            )
            run(
                args=[
                    self.require(names=(f"{prefix}-windres",)),
                    str(object=rc),
                    "-O",
                    "coff",
                    "-o",
                    str(object=res),
                ],
                check=True,
            )
            command.append(str(object=res))
        command.extend(("-o", str(object=artifact)))
        run(args=command, check=True)
        Format.append(
            path=artifact,
            resources=self.embedded(target=target),
            metadata={
                "name": options.name,
                "version": options.version,
                "identifier": options.identifier,
                "target": target.value,
            },
        )
        if options.sign_windows_certificate is not None:
            Signing.windows(
                executable=artifact,
                certificate=options.sign_windows_certificate,
                password=options.sign_windows_password,
            )
        return artifact

    def linux(self, *, target: Target, output: Path, source: Path) -> Path:
        """Build Linux ELF.

        Args:
            target: Linux build target.
            output: Artifact output directory.
            source: Specialized launcher source.

        Returns:
            The generated executable.

        """
        options: BuildOptions = self.options
        names: tuple[str, ...] = (
            ("x86_64-linux-musl-gcc", "x86_64-linux-gnu-gcc")
            if target is Target.LINUX_X86_64
            else ("aarch64-linux-musl-gcc", "aarch64-linux-gnu-gcc")
        )
        compiler: str = self.require(names=names)
        directory: Path = output / target.value
        directory.mkdir(parents=True, exist_ok=True)
        artifact: Path = directory / options.name
        command: list[str] = [compiler, "-Os", "-s"]
        if "musl" in Path(compiler).name:
            command.append("-static")
        command.extend((str(object=source), "-o", str(object=artifact)))
        run(args=command, check=True)
        Format.append(
            path=artifact,
            resources=self.embedded(target=target),
            metadata={
                "name": options.name,
                "version": options.version,
                "identifier": options.identifier,
                "target": target.value,
            },
        )
        artifact.chmod(mode=0o755)
        return artifact

    def macos(self, *, output: Path, source: Path, work: Path) -> Path:
        """Build Universal 2 macOS application.

        Args:
            output: Artifact output directory.
            source: Specialized launcher source.
            work: Scratch build directory.

        Returns:
            The generated app bundle.

        Raises:
            ToolchainError: When the host is not macOS.

        """
        options: BuildOptions = self.options
        if platform != "darwin":
            msg: str = "macOS target requires macOS."
            raise ToolchainError(msg)
        clang: str = self.require(names=("clang",))
        lipo: str = self.require(names=("lipo",))
        slices: list[Path] = []
        for architecture in ("arm64", "x86_64"):
            binary: Path = work / f"launcher-{architecture}"
            run(
                args=[
                    clang,
                    "-Os",
                    "-arch",
                    architecture,
                    str(object=source),
                    "-o",
                    str(object=binary),
                ],
                check=True,
            )
            slices.append(binary)
        app: Path = (
            output / Target.MACOS_UNIVERSAL2.value / f"{options.name}.app"
        )
        macos: Path = app / "Contents" / "MacOS"
        resources: Path = app / "Contents" / "Resources"
        macos.mkdir(parents=True, exist_ok=True)
        resources.mkdir(parents=True, exist_ok=True)
        executable: Path = macos / options.name
        run(
            args=[
                lipo,
                "-create",
                *(str(object=item) for item in slices),
                "-output",
                str(object=executable),
            ],
            check=True,
        )
        Format.append(
            path=executable,
            resources=self.embedded(target=Target.MACOS_UNIVERSAL2),
            metadata={
                "name": options.name,
                "version": options.version,
                "identifier": options.identifier,
                "target": Target.MACOS_UNIVERSAL2.value,
            },
        )
        executable.chmod(mode=0o755)
        icon_name: str | None = None
        if options.icon is not None:
            icon_name = f"{options.name}.icns"
            Icons.icns(
                source=options.icon,
                destination=resources / icon_name,
                work=work,
            )
        metadata: dict[str, str] = {
            "CFBundleDisplayName": options.name,
            "CFBundleExecutable": options.name,
            "CFBundleIdentifier": options.identifier,
            "CFBundleName": options.name,
            "CFBundlePackageType": "APPL",
            "CFBundleShortVersionString": options.version,
            "CFBundleVersion": options.version,
        }
        if icon_name is not None:
            metadata["CFBundleIconFile"] = icon_name
        with (app / "Contents" / "Info.plist").open(mode="wb") as stream:
            dump(value=metadata, fp=stream, sort_keys=True)
        if options.sign_macos_identity is not None:
            Signing.macos(app=app, identity=options.sign_macos_identity)
        return app

    def _build_progress_window(self, *, target: Target, work: Path) -> Path:
        """Compile the dependency-free UI shown before PySide is ready.

        Args:
            target: Native target selecting the toolchain and source.
            work: Build scratch directory receiving generated sources.

        Returns:
            Path of the compiled progress-window executable.

        """
        source_dir: Path = work / f"progress-{target.value}"
        _ = NativeProgressWindow(
            config=WindowConfig(
                title=f"Install {self.options.name}",
                status="Preparing the installer...",
            ),
        ).generate(output_dir=source_dir)
        artifact: Path = source_dir / (
            "progress-window.exe"
            if target in (Target.WINDOWS_X86_64, Target.WINDOWS_ARM64)
            else "progress-window"
        )
        if target in (Target.WINDOWS_X86_64, Target.WINDOWS_ARM64):
            prefix: str = (
                "x86_64-w64-mingw32"
                if target is Target.WINDOWS_X86_64
                else "aarch64-w64-mingw32"
            )
            command: list[str] = [
                self.require(names=(f"{prefix}-gcc",)),
                "-Os",
                "-mwindows",
                str(object=source_dir / "windows.c"),
                "-lcomctl32",
                "-lws2_32",
                "-o",
                str(object=artifact),
            ]
        elif target in (Target.LINUX_X86_64, Target.LINUX_ARM64):
            names: tuple[str, ...] = (
                ("x86_64-linux-musl-gcc", "x86_64-linux-gnu-gcc")
                if target is Target.LINUX_X86_64
                else ("aarch64-linux-musl-gcc", "aarch64-linux-gnu-gcc")
            )
            command = [
                self.require(names=names),
                "-Os",
                str(object=source_dir / "linux.c"),
                "-lX11",
                "-lpthread",
                "-o",
                str(object=artifact),
            ]
        else:
            command = [
                self.require(names=("clang",)),
                "-Os",
                "-arch",
                "arm64",
                "-arch",
                "x86_64",
                "-framework",
                "Cocoa",
                str(object=source_dir / "macos.m"),
                "-o",
                str(object=artifact),
            ]
        run(args=command, check=True)
        return artifact

    def _specialized_source(self, *, work: Path) -> Path:
        """Specialize the native launcher template with app metadata.

        Args:
            work: Scratch build directory.

        Returns:
            The specialized launcher source.

        """
        template: Path = Path(__file__).parent / "native" / "launcher.c"
        source: Path = work / "launcher.c"
        application_name: str = self.options.name.replace(
            "\\",
            "\\\\",
        ).replace('"', '\\"')
        native: str = template.read_text(encoding="utf-8")
        replacements: dict[str, str] = {
            "__STATIONER_APP_NAME__": application_name,
            "__STATIONER_ARGS_PRE__": self.selector_literal(
                selectors=self.options.arguments.pre,
            ),
            "__STATIONER_ARGS_PYZ__": self.selector_literal(
                selectors=self.options.arguments.pyz,
            ),
            "__STATIONER_ARGS_POST__": self.selector_literal(
                selectors=self.options.arguments.post,
            ),
            "__STATIONER_INSTALLER_MODE__": (
                "1" if self.options.installer else "0"
            ),
        }
        for key, value in replacements.items():
            native = native.replace(key, value)
        source.write_text(data=native, encoding="utf-8")
        return source
