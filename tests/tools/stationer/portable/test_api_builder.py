# Copyright (c) 2026 Project contributors.
"""Exercise the internal portable launcher builder."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from subprocess import CompletedProcess
from typing import TYPE_CHECKING, Final, cast, final

from tools.stationer.portable.builder import Builder
from tools.stationer.portable.errors import ToolchainError
from tools.stationer.portable.models import (
    ArgumentRouting,
    BuildOptions,
    BuildResult,
    Resource,
    ResourceKind,
    ResourceMode,
    SQLiteSeed,
    Target,
)

from .helpers import check, expect

if TYPE_CHECKING:
    import pytest


@final
class Constants:
    """Group test constants.

    Attributes:
        appended: Containers assembled by the platform builders.
        signed: Signing invocations expected.
        artifacts: Artifacts produced by the top-level build.
        compilations: Compiler, windres, and lipo invocations expected.

    """

    appended: Final[int] = 3
    signed: Final[int] = 2
    artifacts: Final[int] = 2
    compilations: Final[int] = 6


def _options(
    tmp_path: Path,
    *,
    icon: Path | None = None,
    sign_windows_certificate: Path | None = None,
    sign_macos_identity: str | None = None,
) -> BuildOptions:
    """Build shared options backed by scratch files.

    Args:
        tmp_path: Scratch directory.
        icon: Optional icon source.
        sign_windows_certificate: Optional signing certificate.
        sign_macos_identity: Optional signing identity.

    Returns:
        The build options.

    """
    pyz: Path = tmp_path / "app.pyz"
    pyz.write_bytes(data=b"pyz")
    pre: Path = tmp_path / "pre.sh"
    post: Path = tmp_path / "post.sh"
    db: Path = tmp_path / "seed.db"
    data: Path = tmp_path / "data.txt"
    for path in (pre, post, db, data):
        path.write_text(data=path.name, encoding="utf-8")
    return BuildOptions(
        name='A"B\\C',
        pyz=pyz,
        version="1.2.3",
        identifier="example.app",
        icon=icon,
        pre_run_windows=pre,
        pre_run_posix=pre,
        post_run_windows=post,
        post_run_posix=post,
        arguments=ArgumentRouting(
            pre=("0", "--config=*"),
            pyz=("*",),
            post=("1",),
        ),
        resources=(
            Resource(
                name="data.txt",
                source=data,
                mode=ResourceMode.PERSISTENT,
                executable=True,
            ),
        ),
        sqlite=(SQLiteSeed(name="seed.db", source=db),),
        sign_windows_certificate=sign_windows_certificate,
        sign_macos_identity=sign_macos_identity,
    )


def test_builder_validation_and_resources(tmp_path: Path) -> None:
    """Builder validates inputs and emits target-specific resources.

    Args:
        tmp_path: Scratch directory.

    """
    builder: Builder = Builder(options=_options(tmp_path=tmp_path))
    builder.validate()
    missing: Path = tmp_path / "missing.pyz"
    bad: Builder = Builder(
        options=replace(_options(tmp_path=tmp_path), pyz=missing),
    )
    raised: bool = False
    try:
        bad.validate()
    except FileNotFoundError:
        raised = True
    check(condition=raised, reason="a missing PYZ must fail validation")
    windows: tuple[tuple[str, ResourceKind, ResourceMode, Path, bool], ...] = (
        builder.embedded(target=Target.WINDOWS_X86_64)
    )
    linux: tuple[tuple[str, ResourceKind, ResourceMode, Path, bool], ...] = (
        builder.embedded(target=Target.LINUX_X86_64)
    )
    check(
        condition=any(item[1] is ResourceKind.PRE_RUN for item in windows),
        reason="windows builds should embed the pre-run hook",
    )
    check(
        condition=any(item[1] is ResourceKind.POST_RUN for item in linux),
        reason="linux builds should embed the post-run hook",
    )
    check(
        condition=any(item[1] is ResourceKind.SQLITE for item in linux),
        reason="linux builds should embed the SQLite seed",
    )
    check(
        condition=any(item[1] is ResourceKind.FILE for item in linux),
        reason="linux builds should embed regular files",
    )
    check(
        condition=bool(Builder.selector_literal(selectors=("a", 'b"c'))),
        reason="selector literals should not be empty",
    )


def test_builder_require_and_dispatch(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Tool lookup and target dispatch cover success and failure.

    Args:
        monkeypatch: Fixture patching attributes.
        tmp_path: Scratch directory.

    """
    builder: Builder = Builder(options=_options(tmp_path=tmp_path))

    def which_stub(*, cmd: str) -> str | None:
        """Resolve only the tool named ``yes``.

        Args:
            cmd: Tool name to resolve.

        Returns:
            The fabricated path, or ``None`` when unknown.

        """
        return "/bin/tool" if cmd == "yes" else None

    monkeypatch.setattr(
        target="tools.stationer.portable.builder.which",
        name=which_stub,
    )
    expect(actual=Builder.require(names=("no", "yes")), expected="/bin/tool")
    raised: bool = False
    try:
        Builder.require(names=("no",))
    except ToolchainError:
        raised = True
    check(condition=raised, reason="missing tools must raise")

    def windows_stub(**_kwargs: object) -> Path:
        """Return the fabricated Windows artifact path.

        Args:
            _kwargs: Ignored builder keyword arguments.

        Returns:
            The fabricated artifact path.

        """
        return tmp_path / "win"

    def linux_stub(**_kwargs: object) -> Path:
        """Return the fabricated Linux artifact path.

        Args:
            _kwargs: Ignored builder keyword arguments.

        Returns:
            The fabricated artifact path.

        """
        return tmp_path / "linux"

    def macos_stub(**_kwargs: object) -> Path:
        """Return the fabricated macOS bundle path.

        Args:
            _kwargs: Ignored builder keyword arguments.

        Returns:
            The fabricated bundle path.

        """
        return tmp_path / "mac"

    monkeypatch.setattr(target=builder, name="windows", value=windows_stub)
    monkeypatch.setattr(target=builder, name="linux", value=linux_stub)
    monkeypatch.setattr(target=builder, name="macos", value=macos_stub)
    expect(
        actual=builder.target(
            target=Target.WINDOWS_X86_64,
            output=tmp_path,
            source=tmp_path / "s",
            work=tmp_path,
        ).name,
        expected="win",
    )
    expect(
        actual=builder.target(
            target=Target.LINUX_ARM64,
            output=tmp_path,
            source=tmp_path / "s",
            work=tmp_path,
        ).name,
        expected="linux",
    )
    expect(
        actual=builder.target(
            target=Target.MACOS_UNIVERSAL2,
            output=tmp_path,
            source=tmp_path / "s",
            work=tmp_path,
        ).name,
        expected="mac",
    )


def test_builder_platform_builders(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Platform builders execute compiler, format, icon, and signing paths.

    Args:
        monkeypatch: Fixture patching attributes.
        tmp_path: Scratch directory.

    """
    icon: Path = tmp_path / "icon.png"
    icon.write_bytes(data=b"icon")
    builder: Builder = Builder(
        options=_options(
            tmp_path=tmp_path,
            icon=icon,
            sign_windows_certificate=tmp_path / "cert.p12",
            sign_macos_identity="Developer ID",
        ),
    )

    def require_stub(*, names: tuple[str, ...]) -> str:
        """Resolve the first requested tool below ``/tools``.

        Args:
            names: Tool names in preference order.

        Returns:
            The fabricated tool path.

        """
        return f"/tools/{names[0]}"

    monkeypatch.setattr(target=builder, name="require", value=require_stub)
    compiled: list[list[str]] = []

    def run_stub(**kwargs: object) -> CompletedProcess[list[str]]:
        """Record the invocation and write the requested output.

        Args:
            kwargs: Subprocess keyword arguments including ``args``.

        Returns:
            A successful completed process.

        """
        args: list[str] = cast(typ="list[str]", val=kwargs["args"])
        compiled.append(args)
        for flag in ("-o", "-output"):
            if flag in args:
                destination: Path = Path(args[args.index(flag) + 1])
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(data=b"native")
        return CompletedProcess(args=args, returncode=0)

    monkeypatch.setattr(
        target="tools.stationer.portable.builder.run",
        name=run_stub,
    )
    appended: list[Path] = []

    def append_stub(**kwargs: object) -> None:
        """Record the container path instead of appending.

        Args:
            kwargs: Format.append keyword arguments including ``path``.

        """
        appended.append(cast(typ="Path", val=kwargs["path"]))

    monkeypatch.setattr(
        target="tools.stationer.portable.builder.Format.append",
        name=append_stub,
    )

    def ico_stub(**kwargs: object) -> Path:
        """Return the requested ICO destination.

        Args:
            kwargs: Icons.ico keyword arguments including ``destination``.

        Returns:
            The destination path.

        """
        return cast(typ="Path", val=kwargs["destination"])

    monkeypatch.setattr(
        target="tools.stationer.portable.builder.Icons.ico",
        name=ico_stub,
    )

    def icns_stub(**kwargs: object) -> Path:
        """Return the requested ICNS destination.

        Args:
            kwargs: Icons.icns keyword arguments including ``destination``.

        Returns:
            The destination path.

        """
        return cast(typ="Path", val=kwargs["destination"])

    monkeypatch.setattr(
        target="tools.stationer.portable.builder.Icons.icns",
        name=icns_stub,
    )
    signed: list[Path] = []

    def windows_sign_stub(**kwargs: object) -> None:
        """Record the Windows signing request.

        Args:
            kwargs: Signing.windows keyword arguments.

        """
        signed.append(cast(typ="Path", val=kwargs["executable"]))

    monkeypatch.setattr(
        target="tools.stationer.portable.builder.Signing.windows",
        name=windows_sign_stub,
    )

    def macos_sign_stub(**kwargs: object) -> None:
        """Record the macOS signing request.

        Args:
            kwargs: Signing.macos keyword arguments.

        """
        signed.append(cast(typ="Path", val=kwargs["app"]))

    monkeypatch.setattr(
        target="tools.stationer.portable.builder.Signing.macos",
        name=macos_sign_stub,
    )
    monkeypatch.setattr(
        target="tools.stationer.portable.builder.platform",
        name="darwin",
    )
    win: Path = builder.windows(
        target=Target.WINDOWS_X86_64,
        output=tmp_path / "out",
        source=tmp_path / "s.c",
        work=tmp_path,
    )
    expect(actual=win.suffix, expected=".exe")
    linux_artifact: Path = builder.linux(
        target=Target.LINUX_X86_64,
        output=tmp_path / "out",
        source=tmp_path / "s.c",
    )
    expect(actual=linux_artifact.name, expected=builder.options.name)
    app: Path = builder.macos(
        output=tmp_path / "out",
        source=tmp_path / "s.c",
        work=tmp_path,
    )
    expect(actual=app.suffix, expected=".app")
    check(
        condition=(app / "Contents" / "Info.plist").is_file(),
        reason="the bundle should contain an Info.plist",
    )
    expect(actual=len(appended), expected=Constants.appended)
    expect(actual=len(signed), expected=Constants.signed)
    expect(actual=len(compiled), expected=Constants.compilations)


def test_macos_rejects_other_hosts(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """MacOS builds cannot run on non-macOS hosts.

    Args:
        monkeypatch: Fixture patching attributes.
        tmp_path: Scratch directory.

    """
    builder: Builder = Builder(options=_options(tmp_path=tmp_path))
    monkeypatch.setattr(
        target="tools.stationer.portable.builder.platform",
        name="linux",
    )
    raised: bool = False
    try:
        builder.macos(output=tmp_path, source=tmp_path / "x.c", work=tmp_path)
    except ToolchainError:
        raised = True
    check(condition=raised, reason="non-macOS hosts must be rejected")


def test_builder_build_and_icon_validation(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Top-level build creates artifacts and validates configured icons.

    Args:
        monkeypatch: Fixture patching attributes.
        tmp_path: Scratch directory.

    """
    icon: Path = tmp_path / "icon.png"
    icon.write_bytes(data=b"x")
    builder: Builder = Builder(options=_options(tmp_path=tmp_path, icon=icon))
    validated: list[Path] = []

    def validate_stub(**kwargs: object) -> None:
        """Record the validated icon source.

        Args:
            kwargs: Icons.validate keyword arguments.

        """
        validated.append(cast(typ="Path", val=kwargs["source"]))

    monkeypatch.setattr(
        target="tools.stationer.portable.builder.Icons.validate",
        name=validate_stub,
    )

    def target_stub(**kwargs: object) -> Path:
        """Return a fabricated per-target artifact path.

        Args:
            kwargs: Builder.target keyword arguments.

        Returns:
            The fabricated artifact path.

        """
        output: Path = cast(typ="Path", val=kwargs["output"])
        target: Target = cast(typ="Target", val=kwargs["target"])
        return output / target.value / "artifact"

    monkeypatch.setattr(target=builder, name="target", value=target_stub)
    result: BuildResult = builder.build(
        targets=(Target.LINUX_X86_64, Target.LINUX_ARM64),
        output=tmp_path / "dist",
    )
    expect(actual=len(result.artifacts), expected=Constants.artifacts)
    expect(actual=validated, expected=[icon])


def test_embedded_icon_and_arm_variants(tmp_path: Path) -> None:
    """Linux icons and ARM platform naming branches are represented.

    Args:
        tmp_path: Scratch directory.

    """
    icon: Path = tmp_path / "icon.png"
    icon.write_bytes(data=b"x")
    builder: Builder = Builder(options=_options(tmp_path=tmp_path, icon=icon))
    linux: tuple[tuple[str, ResourceKind, ResourceMode, Path, bool], ...] = (
        builder.embedded(target=Target.LINUX_ARM64)
    )
    check(
        condition=any(item[1] is ResourceKind.ICON for item in linux),
        reason="linux builds should embed the icon",
    )
