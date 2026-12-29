# Copyright (c) 2026 Project contributors.
"""Exercise icon conversion, signing, diagnostics, and toolchains."""

from __future__ import annotations

from pathlib import Path
from subprocess import CompletedProcess
from typing import TYPE_CHECKING, Final, cast, final

from PIL import Image

from tools.stationer.portable.doctor import Doctor
from tools.stationer.portable.errors import ToolchainError
from tools.stationer.portable.icons import Icons
from tools.stationer.portable.signing import Signing
from tools.stationer.portable.toolchains import Toolchains, ToolchainStatus

from .helpers import check, expect

if TYPE_CHECKING:
    import pytest


@final
class Constants:
    """Group test constants.

    Attributes:
        icon_slices: Expected iconset PNG count.
        sign_calls: Expected signing subprocess invocations.
        target_count: Number of supported build targets.
        signing_pw: Deterministic test-only signing password.

    """

    icon_slices: Final[int] = 10
    sign_calls: Final[int] = 2
    target_count: Final[int] = 5
    signing_pw: Final[str] = "pw"


def _png(*, path: Path, size: tuple[int, int] = (256, 256)) -> Path:
    """Create a PNG of one size.

    Args:
        path: Destination.
        size: Pixel dimensions.

    Returns:
        The written path.

    """
    image: Image.Image = Image.new(mode="RGBA", size=size)
    image.save(fp=path)
    return path


def _no_tool(**_kwargs: object) -> str | None:
    """Report every tool as unavailable.

    Args:
        _kwargs: Ignored lookup keyword arguments.

    Returns:
        ``None`` for every tool.

    """
    return None


def _found_tool(**kwargs: object) -> str:
    """Resolve every requested tool below ``/bin``.

    Args:
        kwargs: Lookup keyword arguments including ``cmd``.

    Returns:
        The fabricated tool path.

    """
    return f"/bin/{kwargs['cmd']}"


def test_icon_validation_and_ico(tmp_path: Path) -> None:
    """PNG validation rejects bad artwork and creates ICO.

    Args:
        tmp_path: Scratch directory.

    """
    good: Path = _png(path=tmp_path / "good.png")
    destination: Path = tmp_path / "app.ico"
    expect(
        actual=Icons.ico(source=good, destination=destination),
        expected=destination,
    )
    check(
        condition=destination.is_file(),
        reason="the ICO should have been written",
    )
    raised: bool = False
    try:
        Icons.validate(source=tmp_path / "wrong.jpg")
    except ValueError:
        raised = True
    check(condition=raised, reason="non-PNG icons must be rejected")
    raised = False
    try:
        Icons.validate(
            source=_png(path=tmp_path / "small.png", size=(128, 128)),
        )
    except ValueError:
        raised = True
    check(condition=raised, reason="undersized icons must be rejected")
    raised = False
    try:
        Icons.validate(
            source=_png(path=tmp_path / "wide.png", size=(256, 300)),
        )
    except ValueError:
        raised = True
    check(condition=raised, reason="non-square icons must be rejected")


def test_icns_success_and_missing_tool(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """ICNS conversion uses iconutil and diagnoses absence.

    Args:
        monkeypatch: Fixture patching attributes.
        tmp_path: Scratch directory.

    """
    source: Path = _png(path=tmp_path / "icon.png", size=(1024, 1024))
    monkeypatch.setattr(
        target="tools.stationer.portable.icons.which",
        name=_no_tool,
    )
    raised: bool = False
    try:
        Icons.icns(
            source=source,
            destination=tmp_path / "x.icns",
            work=tmp_path,
        )
    except ToolchainError:
        raised = True
    check(condition=raised, reason="missing iconutil must raise")
    monkeypatch.setattr(
        target="tools.stationer.portable.icons.which",
        name=_found_tool,
    )
    calls: list[list[str]] = []

    def run_stub(**kwargs: object) -> CompletedProcess[list[str]]:
        """Record the iconutil invocation and succeed.

        Args:
            kwargs: Subprocess keyword arguments including ``args``.

        Returns:
            A successful completed process.

        """
        args: list[str] = cast(typ="list[str]", val=kwargs["args"])
        calls.append(args)
        return CompletedProcess(args=args, returncode=0)

    monkeypatch.setattr(
        target="tools.stationer.portable.icons.run",
        name=run_stub,
    )
    destination: Path = tmp_path / "x.icns"
    expect(
        actual=Icons.icns(
            source=source,
            destination=destination,
            work=tmp_path,
        ),
        expected=destination,
    )
    expect(
        actual=len(
            list(
                (tmp_path / "Stationer portable backend.iconset").glob(
                    pattern="*.png",
                ),
            ),
        ),
        expected=Constants.icon_slices,
    )
    check(condition=bool(calls), reason="iconutil should have been invoked")


def test_signing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Signing implementations cover tool failures and successful calls.

    Args:
        monkeypatch: Fixture patching attributes.
        tmp_path: Scratch directory.

    """
    monkeypatch.setattr(
        target="tools.stationer.portable.signing.which",
        name=_no_tool,
    )
    raised: bool = False
    try:
        Signing.macos(app=tmp_path / "A.app", identity="id")
    except ToolchainError:
        raised = True
    check(condition=raised, reason="missing codesign must raise")
    raised = False
    try:
        Signing.windows(
            executable=tmp_path / "a.exe",
            certificate=tmp_path / "c.p12",
        )
    except ToolchainError:
        raised = True
    check(condition=raised, reason="missing osslsigncode must raise")
    monkeypatch.setattr(
        target="tools.stationer.portable.signing.which",
        name=_found_tool,
    )
    calls: list[list[str]] = []

    def run_stub(**kwargs: object) -> CompletedProcess[list[str]]:
        """Record the invocation and write a signed output file.

        Args:
            kwargs: Subprocess keyword arguments including ``args``.

        Returns:
            A successful completed process.

        """
        args: list[str] = cast(typ="list[str]", val=kwargs["args"])
        calls.append(args)
        if "osslsigncode" in args[0]:
            signed: Path = Path(args[args.index("-out") + 1])
            signed.write_bytes(data=b"signed")
        return CompletedProcess(args=args, returncode=0)

    monkeypatch.setattr(
        target="tools.stationer.portable.signing.run",
        name=run_stub,
    )
    exe: Path = tmp_path / "a.exe"
    exe.write_bytes(data=b"old")
    Signing.macos(app=tmp_path / "A.app", identity="id")
    Signing.windows(
        executable=exe,
        certificate=tmp_path / "c.p12",
        password=Constants.signing_pw,
    )
    expect(actual=exe.read_bytes(), expected=b"signed")
    expect(actual=len(calls), expected=Constants.sign_calls)


def test_toolchains_and_doctor(monkeypatch: pytest.MonkeyPatch) -> None:
    """Toolchain discovery and doctor return complete status data.

    Args:
        monkeypatch: Fixture patching attributes.

    """
    monkeypatch.setattr(
        target="tools.stationer.portable.toolchains.which",
        name=_found_tool,
    )
    statuses: tuple[ToolchainStatus, ...] = Toolchains.statuses()
    expect(actual=len(statuses), expected=Constants.target_count)
    check(
        condition=bool(Doctor.report()["toolchains"]),
        reason="doctor should report toolchains",
    )
    monkeypatch.setattr(
        target="tools.stationer.portable.toolchains.which",
        name=_no_tool,
    )
    check(
        condition=not any(item.available for item in Toolchains.statuses()),
        reason="no toolchain should be available",
    )
