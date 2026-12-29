# Copyright (c) 2026 Project contributors.
"""Tests for the persienne native QR popup tool."""

from __future__ import annotations

from dataclasses import replace
from importlib import import_module
from runpy import run_module
from subprocess import CompletedProcess
from typing import TYPE_CHECKING, ClassVar, Final, cast, final

import pytest

from examples.tools.persienne.run import demo_arguments, demo_config
from tests.tools.stationer.helpers import check, expect
from tools.persienne import core as n

if TYPE_CHECKING:
    from argparse import ArgumentParser
    from collections.abc import Callable
    from pathlib import Path


@final
class Constants:
    """Group module-level constants.

    Attributes:
        qr_base64: Grouped module constant.
        exit_ok: Grouped module constant.
        exit_error: Grouped module constant.
        window_width: Grouped module constant.
        window_height: Grouped module constant.
        screen_width: Grouped module constant.
        screen_height: Grouped module constant.
        subsample_factor: Grouped module constant.
        after_ms: Grouped module constant.
        margin: Grouped module constant.
        corner_margin: Grouped module constant.
        image_width: Grouped module constant.
        image_height: Grouped module constant.
        small_image: Grouped module constant.
        link_count: Grouped module constant.
        events_per_link: Grouped module constant.
        demo_argv: Grouped module constant.

    """

    qr_base64: Final[str] = "aGVsbG8="
    exit_ok: Final[int] = 0
    exit_error: Final[int] = 2
    window_width: Final[int] = 360
    window_height: Final[int] = 420
    screen_width: Final[int] = 1920
    screen_height: Final[int] = 1080
    subsample_factor: Final[int] = 3
    after_ms: Final[int] = 2500
    margin: Final[int] = 20
    corner_margin: Final[int] = 7
    image_width: Final[int] = 400
    image_height: Final[int] = 200
    small_image: Final[int] = 10
    link_count: Final[int] = 2
    events_per_link: Final[int] = 3
    demo_argv: Final[list[str]] = list(demo_arguments(config=demo_config()))


def cfg() -> n.PopupConfig:
    """Return the baseline popup configuration.

    Returns:
        Complete configuration used by most tests.

    """
    return n.PopupConfig(
        title="T",
        message="M",
        uri="arrow://x",
        short_url="https://x",
        qr_base64=Constants.qr_base64,
        first_link=n.Link(label="A", uri="arrow://a"),
        second_link=n.Link(label="B", uri="https://b"),
        corner=n.Corner.BOTTOM_RIGHT,
        margin=Constants.margin,
        timeout_seconds=2.5,
        always_on_top=True,
        borderless=True,
        width=Constants.window_width,
        qr_size=190,
    )


def _powershell_which(*, cmd: str) -> str | None:
    """Report PowerShell as the only resolved executable.

    Args:
        cmd: Executable name looked up on ``PATH``.

    Returns:
        The fake PowerShell path or ``None``.

    """
    return "/pwsh" if cmd == "powershell.exe" else None


def _osascript_which(*, cmd: str) -> str | None:
    """Report osascript as resolved.

    Args:
        cmd: Executable name looked up on ``PATH``.

    Returns:
        The fake osascript path.

    """
    _ = cmd
    return "/usr/bin/osascript"


def _linux_which(*, cmd: str) -> str | None:
    """Resolve ``sh`` and ``yad`` for the Linux backend.

    Args:
        cmd: Executable name looked up on ``PATH``.

    Returns:
        The fake tool path or ``None``.

    """
    if cmd == "sh":
        return "/bin/sh"
    if cmd == "yad":
        return "/usr/bin/yad"
    return None


def _no_executable(*, cmd: str) -> str | None:
    """Report every executable as missing.

    Args:
        cmd: Executable name looked up on ``PATH``.

    Returns:
        Always ``None``.

    """
    _ = cmd
    return None


def _native_script(*, filename: str) -> str:
    """Return a fixed native script body.

    Args:
        filename: Requested resource filename.

    Returns:
        The fixed script body.

    """
    _ = filename
    return "SCRIPT"


def _completed_ok(**kwargs: object) -> CompletedProcess[str]:
    """Return a successful empty subprocess result.

    Args:
        kwargs: Subprocess keyword arguments.

    Returns:
        Successful completed process.

    """
    _ = kwargs
    return CompletedProcess(args=[], returncode=0, stdout="", stderr="")


def _completed_bad(**kwargs: object) -> CompletedProcess[str]:
    """Return a failed subprocess result with stderr text.

    Args:
        kwargs: Subprocess keyword arguments.

    Returns:
        Failed completed process.

    """
    _ = kwargs
    return CompletedProcess(args=[], returncode=1, stdout="", stderr="bad")


def _completed_quiet_fail(**kwargs: object) -> CompletedProcess[str]:
    """Return a failed subprocess result without stderr text.

    Args:
        kwargs: Subprocess keyword arguments.

    Returns:
        Failed completed process.

    """
    _ = kwargs
    return CompletedProcess(args=[], returncode=1, stdout="", stderr="")


def _completed_oops(**kwargs: object) -> CompletedProcess[str]:
    """Return a failed subprocess result for the Linux backend.

    Args:
        kwargs: Subprocess keyword arguments.

    Returns:
        Failed completed process.

    """
    _ = kwargs
    return CompletedProcess(args=[], returncode=9, stdout="", stderr="oops")


def _completed_links(**kwargs: object) -> CompletedProcess[str]:
    """Return a successful result reporting two links.

    Args:
        kwargs: Subprocess keyword arguments.

    Returns:
        Completed process whose stdout lists two URIs.

    """
    _ = kwargs
    return CompletedProcess(
        args=[],
        returncode=0,
        stdout="arrow://a\n\nhttps://b\n",
        stderr="",
    )


def _recorded_open_uri(opened: list[str]) -> Callable[..., bool]:
    """Return an ``open_uri`` replacement recording opened URIs.

    Args:
        opened: List receiving every opened URI.

    Returns:
        Stub compatible with ``webbrowser.open``.

    """

    def open_uri(**kwargs: object) -> bool:
        """Record the opened URI.

        Args:
            kwargs: ``webbrowser.open`` keyword arguments.

        Returns:
            Always ``True``.

        """
        opened.append(str(object=kwargs["url"]))
        return True

    return open_uri


class FakePopup:
    """Record popup construction and run calls.

    Attributes:
        calls: Run invocations shared across fake instances.
        config: Configuration received at construction.

    """

    calls: ClassVar[list[str]] = []

    def __init__(self, *, config: n.PopupConfig) -> None:
        """Store the received configuration.

        Args:
            config: Popup configuration handed to the backend.

        """
        self.config: n.PopupConfig = config

    def run(self) -> None:
        """Record one run invocation."""
        self.calls.append("run")


@final
class FailingPopup(FakePopup):
    """Simulate a native backend failure."""

    def run(self) -> None:
        """Raise a native backend error.

        Raises:
            n.NativeBackendError: Always.

        """
        msg: str = "native failed"
        raise n.NativeBackendError(msg)


@final
class DisplaylessPopup(FakePopup):
    """Simulate a Tk display initialization failure."""

    def run(self) -> None:
        """Raise the Tk display error.

        Raises:
            RuntimeError: Always.

        """
        msg: str = "no display"
        raise RuntimeError(msg)


class FakeWidget:
    """Stand in for a packed Tk widget.

    Attributes:
        instances: Every widget constructed during the test.
        args: Recorded positional constructor arguments.
        kwargs: Recorded keyword constructor options.
        bindings: Event bindings by Tk sequence.
        pack_options: Recorded ``pack`` options.
        packed: Whether ``pack`` ran.
        focused: Whether the widget received focus.

    """

    instances: ClassVar[list[FakeWidget]] = []

    def __init__(self, *args: object, **kwargs: object) -> None:
        """Record constructor arguments and register the widget.

        Args:
            args: Positional Tk arguments.
            kwargs: Keyword Tk options.

        """
        self.args: tuple[object, ...] = args
        self.kwargs: dict[str, object] = dict(kwargs)
        self.bindings: dict[str, Callable[..., object]] = {}
        self.pack_options: dict[str, object] = {}
        self.packed: bool = False
        self.focused: bool = False
        FakeWidget.instances.append(self)

    def pack(self, **kwargs: object) -> None:
        """Record packing options.

        Args:
            kwargs: Pack options.

        """
        self.pack_options = dict(kwargs)
        self.packed = True

    def bind(self, *, sequence: str, func: Callable[..., object]) -> None:
        """Record an event binding.

        Args:
            sequence: Tk event sequence.
            func: Bound callback.

        """
        self.bindings[sequence] = func

    def focus_set(self) -> None:
        """Record keyboard focus."""
        self.focused = True


@final
class FakeRoot(FakeWidget):
    """Stand in for the Tk root window.

    Attributes:
        geometries: Requested geometry strings.
        attribute_calls: Recorded window-manager attribute calls.
        window_title: Recorded window title.
        redirected: Recorded borderless flag.
        resizable_options: Recorded resizable options.
        withdrawn: Whether the window was withdrawn.
        idletasks: Count of ``update_idletasks`` calls.
        destroyed: Whether ``destroy`` ran.
        exists: Whether ``winfo_exists`` reports true.
        deiconified: Whether the window was deiconified.
        lifted: Whether the window was lifted.
        looped: Whether the event loop ran.
        after_value: Recorded ``after`` delay.
        window_width: Reported window width.
        window_height: Reported window height.
        screen_width: Reported screen width.
        screen_height: Reported screen height.

    """

    def __init__(self) -> None:
        """Initialize recorded window state."""
        super().__init__()
        self.geometries: list[str] = []
        self.attribute_calls: list[tuple[object, ...]] = []
        self.window_title: str = ""
        self.redirected: bool = False
        self.resizable_options: dict[str, object] = {}
        self.withdrawn: bool = False
        self.idletasks: int = 0
        self.destroyed: bool = False
        self.exists: bool = True
        self.deiconified: bool = False
        self.lifted: bool = False
        self.looped: bool = False
        self.after_value: int | None = None
        self.window_width: int = Constants.window_width
        self.window_height: int = Constants.window_height
        self.screen_width: int = Constants.screen_width
        self.screen_height: int = Constants.screen_height

    def withdraw(self) -> None:
        """Record window withdrawal."""
        self.withdrawn = True

    def title(self, **kwargs: object) -> None:
        """Record the window title.

        Args:
            kwargs: Title options.

        """
        self.window_title = str(object=kwargs.get("string"))

    def resizable(self, **kwargs: object) -> None:
        """Record resizable flags.

        Args:
            kwargs: Resizable options.

        """
        self.resizable_options = dict(kwargs)

    def attributes(self, *args: object) -> None:
        """Record window-manager attributes.

        Args:
            args: Attribute option pairs.

        """
        self.attribute_calls.append(tuple(args))

    def overrideredirect(self, **kwargs: object) -> None:
        """Record borderless mode.

        Args:
            kwargs: Redirect options.

        """
        self.redirected = bool(kwargs.get("boolean"))

    def update_idletasks(self) -> None:
        """Record idle-task processing."""
        self.idletasks += 1

    def winfo_reqheight(self) -> int:
        """Report the requested window height.

        Returns:
            Recorded requested height.

        """
        return self.window_height

    def geometry(self, **kwargs: object) -> None:
        """Record the requested geometry.

        Args:
            kwargs: ``newGeometry`` keyword.

        """
        self.geometries.append(str(object=kwargs["newGeometry"]))

    def winfo_width(self) -> int:
        """Report the window width.

        Returns:
            Recorded window width.

        """
        return self.window_width

    def winfo_height(self) -> int:
        """Report the window height.

        Returns:
            Recorded window height.

        """
        return self.window_height

    def winfo_screenwidth(self) -> int:
        """Report the screen width.

        Returns:
            Recorded screen width.

        """
        return self.screen_width

    def winfo_screenheight(self) -> int:
        """Report the screen height.

        Returns:
            Recorded screen height.

        """
        return self.screen_height

    def after(self, **kwargs: object) -> None:
        """Record the auto-close delay.

        Args:
            kwargs: ``ms`` and ``func`` keywords.

        """
        self.after_value = cast(typ="int", val=kwargs["ms"])

    def winfo_exists(self) -> bool:
        """Report whether the window exists.

        Returns:
            Recorded existence flag.

        """
        return self.exists

    def destroy(self) -> None:
        """Record window destruction."""
        self.destroyed = True
        self.exists = False

    def deiconify(self) -> None:
        """Record window deiconification."""
        self.deiconified = True

    def lift(self) -> None:
        """Record window lifting."""
        self.lifted = True

    def mainloop(self) -> None:
        """Record the event loop running."""
        self.looped = True


@final
class FakeImage:
    """Stand in for a decoded ``PhotoImage``.

    Attributes:
        factor: Recorded subsample factor.

    """

    def __init__(self, *, width: int, height: int) -> None:
        """Store image dimensions.

        Args:
            width: Image width.
            height: Image height.

        """
        self._width: int = width
        self._height: int = height
        self.factor: int | None = None

    def width(self) -> int:
        """Return the image width.

        Returns:
            Stored width.

        """
        return self._width

    def height(self) -> int:
        """Return the image height.

        Returns:
            Stored height.

        """
        return self._height

    def subsample(self, **kwargs: object) -> FakeImage:
        """Record the subsample factor and return self.

        Args:
            kwargs: ``x`` and ``y`` factors.

        Returns:
            This image.

        """
        self.factor = cast(typ="int", val=kwargs["x"])
        return self


def _patch_tk(
    monkeypatch: pytest.MonkeyPatch,
    *,
    root: FakeRoot,
    image: FakeImage,
) -> None:
    """Patch every Tk symbol used by ``QrPopup``.

    Args:
        monkeypatch: Attribute patching fixture.
        root: Fake root returned by ``Tk``.
        image: Fake image returned by ``PhotoImage``.

    """

    def fake_tk() -> FakeRoot:
        """Return the prepared fake root.

        Returns:
            The fake root.

        """
        return root

    def photo_image(**kwargs: object) -> FakeImage:
        """Return the prepared fake image.

        Args:
            kwargs: ``PhotoImage`` options.

        Returns:
            The fake image.

        """
        _ = kwargs
        return image

    monkeypatch.setattr(target=n, name="Tk", value=fake_tk)
    monkeypatch.setattr(target=n, name="PhotoImage", value=photo_image)
    monkeypatch.setattr(target=n, name="Frame", value=FakeWidget)
    monkeypatch.setattr(target=n, name="Label", value=FakeWidget)
    monkeypatch.setattr(target=n, name="Button", value=FakeWidget)


def test_resource_loading_and_missing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Native resource loading reads files and reports misses.

    Args:
        monkeypatch: Attribute patching fixture.
        tmp_path: Scratch directory for the fake resource tree.

    """
    monkeypatch.setattr(
        target=n.Constants,
        name="resource_directory",
        value=tmp_path,
    )
    (tmp_path / "x").write_text(data="ok", encoding="utf-8")
    load_script: Callable[..., str] = vars(n)["_load_native_script"]
    expect(actual=load_script(filename="x"), expected="ok")
    with pytest.raises(
        expected_exception=n.NativeBackendError,
        match="Unable to load",
    ):
        load_script(filename="missing")


def test_native_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """The native environment carries every popup setting.

    Args:
        monkeypatch: Attribute patching fixture.

    """
    monkeypatch.setattr(target=n, name="environ", value={"KEEP": "yes"})
    environment_of: Callable[..., dict[str, str]] = vars(n)[
        "_native_environment"
    ]
    env: dict[str, str] = environment_of(config=cfg())
    expect(actual=env["KEEP"], expected="yes")
    expect(actual=env["POP_TITLE"], expected="T")
    expect(actual=env["POP_QR"], expected=Constants.qr_base64)
    expect(actual=env["POP_TIMEOUT"], expected="2.5")
    expect(actual=env["POP_TOPMOST"], expected="1")
    expect(actual=env["POP_BORDERLESS"], expected="1")


def test_uri_and_numbers() -> None:
    """URI and positive-number validators accept and reject."""
    uri_of: Callable[..., str] = vars(n)["_uri"]
    positive_int: Callable[..., int] = vars(n)["_positive_int"]
    positive_float: Callable[..., float] = vars(n)["_positive_float"]
    expect(actual=uri_of(value="arrow://x", name="x"), expected="arrow://x")
    expect(actual=positive_int("2"), expected=2)
    expect(actual=positive_float("2.5"), expected=2.5)
    with pytest.raises(
        expected_exception=n.PopupArgumentError,
        match="absolute URI",
    ):
        uri_of(value="relative", name="x")
    with pytest.raises(
        expected_exception=n.PopupArgumentError,
        match="greater than zero",
    ):
        positive_int("0")
    with pytest.raises(
        expected_exception=n.PopupArgumentError,
        match="greater than zero",
    ):
        positive_float("-1")


def test_parser_help_and_demo(capsys: pytest.CaptureFixture[str]) -> None:
    """``--help`` documents backends; demo args build a config.

    Args:
        capsys: Output capture fixture.

    """
    parser: ArgumentParser = n.build_parser()
    with pytest.raises(expected_exception=SystemExit) as raised:
        parser.parse_args(args=["--help"])
    expect(actual=raised.value.code, expected=Constants.exit_ok)
    out: str = capsys.readouterr().out
    check(condition="BACKEND ORDER" in out, reason="help lists backend order")
    check(condition="RESOURCE LAYOUT" in out, reason="help lists resources")
    check(condition="--force-tk" in out, reason="help documents --force-tk")
    demo: n.PopupConfig = n.config_from_args(
        args=parser.parse_args(args=list(Constants.demo_argv)),
    )
    expect(actual=demo.title, expected="Connect device")
    check(
        condition=demo.corner is n.Corner.BOTTOM_RIGHT,
        reason="demo defaults to the bottom-right corner",
    )
    check(
        condition=demo.qr_base64.startswith("iVBOR"),
        reason="demo embeds a PNG QR image",
    )


def test_config_full_and_file(tmp_path: Path) -> None:
    """Full CLI parsing honors every override and QR file input.

    Args:
        tmp_path: Scratch directory for the QR input file.

    """
    parser: ArgumentParser = n.build_parser()
    common: list[str] = [
        "--title",
        "T",
        "--message",
        "M",
        "--uri",
        "arrow://x",
        "--short-url",
        "https://x",
    ]
    parsed: n.PopupConfig = n.config_from_args(
        args=parser.parse_args(
            args=[
                *common,
                "--qr-base64",
                Constants.qr_base64,
                "--link-1",
                "custom://1",
                "--link-1-label",
                "One",
                "--link-2",
                "https://2",
                "--link-2-label",
                "Two",
                "--corner",
                "top-left",
                "--margin",
                "3",
                "--width",
                "300",
                "--qr-size",
                "100",
                "--timeout",
                "4",
                "--window-frame",
                "--not-always-on-top",
            ],
        ),
    )
    expect(
        actual=parsed.first_link,
        expected=n.Link(label="One", uri="custom://1"),
    )
    expect(
        actual=parsed.second_link,
        expected=n.Link(label="Two", uri="https://2"),
    )
    check(
        condition=parsed.corner is n.Corner.TOP_LEFT,
        reason="--corner selects the popup corner",
    )
    check(condition=not parsed.borderless, reason="--window-frame is honored")
    check(
        condition=not parsed.always_on_top,
        reason="--not-always-on-top is honored",
    )
    qr: Path = tmp_path / "qr.txt"
    qr.write_text(data=Constants.qr_base64, encoding="utf-8")
    parsed = n.config_from_args(
        args=parser.parse_args(
            args=[*common, "--qr-base64-file", str(object=qr)],
        ),
    )
    expect(actual=parsed.qr_base64, expected=Constants.qr_base64)


def test_config_missing() -> None:
    """Missing required arguments raise ``PopupArgumentError``."""
    parser: ArgumentParser = n.build_parser()
    with pytest.raises(
        expected_exception=n.PopupArgumentError,
        match="Missing required",
    ):
        n.config_from_args(args=parser.parse_args(args=[]))
    with pytest.raises(
        expected_exception=n.PopupArgumentError,
        match="qr-base64",
    ):
        n.config_from_args(
            args=parser.parse_args(
                args=[
                    "--title",
                    "T",
                    "--message",
                    "M",
                    "--uri",
                    "x://y",
                    "--short-url",
                    "https://x",
                ],
            ),
        )


def test_windows_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Windows backend resolves PowerShell and reports errors.

    Args:
        monkeypatch: Attribute patching fixture.

    """
    monkeypatch.setattr(target=n, name="which", value=_powershell_which)
    backend: n.WindowsNativePopup = n.WindowsNativePopup(config=cfg())
    monkeypatch.setattr(
        target=n,
        name="_load_native_script",
        value=_native_script,
    )
    monkeypatch.setattr(target=n, name="run", value=_completed_ok)
    backend.run()
    monkeypatch.setattr(target=n, name="run", value=_completed_bad)
    with pytest.raises(expected_exception=n.NativeBackendError, match="bad"):
        backend.run()
    monkeypatch.setattr(target=n, name="which", value=_no_executable)
    with pytest.raises(
        expected_exception=n.NativeBackendError,
        match="PowerShell",
    ):
        n.WindowsNativePopup(config=cfg())


def test_macos_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    """The macOS backend resolves osascript and reports errors.

    Args:
        monkeypatch: Attribute patching fixture.

    """
    monkeypatch.setattr(target=n, name="which", value=_osascript_which)
    backend: n.MacOSNativePopup = n.MacOSNativePopup(config=cfg())
    monkeypatch.setattr(
        target=n,
        name="_load_native_script",
        value=_native_script,
    )
    monkeypatch.setattr(target=n, name="run", value=_completed_ok)
    backend.run()
    monkeypatch.setattr(target=n, name="run", value=_completed_quiet_fail)
    with pytest.raises(
        expected_exception=n.NativeBackendError,
        match="AppKit",
    ):
        backend.run()
    monkeypatch.setattr(target=n, name="which", value=_no_executable)
    with pytest.raises(
        expected_exception=n.NativeBackendError,
        match="osascript",
    ):
        n.MacOSNativePopup(config=cfg())


def test_linux_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Linux backend resolves tools and opens reported links.

    Args:
        monkeypatch: Attribute patching fixture.

    """
    monkeypatch.setattr(target=n, name="which", value=_linux_which)
    backend: n.LinuxNativePopup = n.LinuxNativePopup(config=cfg())
    monkeypatch.setattr(
        target=n,
        name="_load_native_script",
        value=_native_script,
    )
    opened: list[str] = []
    monkeypatch.setattr(
        target=n,
        name="open_uri",
        value=_recorded_open_uri(opened=opened),
    )
    monkeypatch.setattr(target=n, name="run", value=_completed_links)
    backend.run()
    expect(actual=opened, expected=["arrow://a", "https://b"])
    monkeypatch.setattr(target=n, name="run", value=_completed_oops)
    with pytest.raises(expected_exception=n.NativeBackendError, match="oops"):
        backend.run()
    monkeypatch.setattr(target=n, name="which", value=_no_executable)
    with pytest.raises(
        expected_exception=n.NativeBackendError,
        match="requires sh and YAD",
    ):
        n.LinuxNativePopup(config=cfg())


def test_tk_static_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Base64 decoding and link opening cover data URIs and errors.

    Args:
        monkeypatch: Attribute patching fixture.

    """
    decode: Callable[..., bytes] = vars(n.QrPopup)["_decode_base64"]
    expect(actual=decode(value=Constants.qr_base64), expected=b"hello")
    expect(
        actual=decode(value="data:image/png;base64,aGVsbG8="),
        expected=b"hello",
    )
    with pytest.raises(expected_exception=n.PopupArgumentError, match="empty"):
        decode(value="")
    with pytest.raises(
        expected_exception=n.PopupArgumentError,
        match="valid base64",
    ):
        decode(value="!")
    opened: list[str] = []
    monkeypatch.setattr(
        target=n,
        name="open_uri",
        value=_recorded_open_uri(opened=opened),
    )
    open_link: Callable[..., None] = vars(n.QrPopup)["_open_link"]
    open_link(uri="arrow://x")
    expect(actual=opened, expected=["arrow://x"])


def test_main_force_tk(monkeypatch: pytest.MonkeyPatch) -> None:
    """``--force-tk`` bypasses native detection entirely.

    Args:
        monkeypatch: Attribute patching fixture.

    """
    FakePopup.calls.clear()
    monkeypatch.setattr(target=n, name="QrPopup", value=FakePopup)
    monkeypatch.setattr(
        target="sys.argv",
        name=["persienne", *Constants.demo_argv, "--force-tk"],
    )
    n.main()
    expect(actual=FakePopup.calls, expected=["run"])


def test_main_native_success_and_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Linux native success and failure both reach a working popup.

    Args:
        monkeypatch: Attribute patching fixture.

    """
    FakePopup.calls.clear()
    monkeypatch.setattr(target=n, name="platform", value="linux")
    monkeypatch.setattr(target=n, name="LinuxNativePopup", value=FakePopup)
    monkeypatch.setattr(target=n, name="QrPopup", value=FakePopup)
    monkeypatch.setattr(
        target="sys.argv",
        name=["persienne", *Constants.demo_argv],
    )
    n.main()
    expect(actual=FakePopup.calls, expected=["run"])
    FakePopup.calls.clear()
    monkeypatch.setattr(target=n, name="LinuxNativePopup", value=FailingPopup)
    n.main()
    expect(actual=FakePopup.calls, expected=["run"])


@pytest.mark.parametrize(
    ("platform_name", "backend_name"),
    [
        ("win32", "WindowsNativePopup"),
        ("darwin", "MacOSNativePopup"),
        ("linux", "LinuxNativePopup"),
        ("freebsd", "QrPopup"),
    ],
)
def test_main_backend_selection(
    monkeypatch: pytest.MonkeyPatch,
    platform_name: str,
    backend_name: str,
) -> None:
    """Each platform selects its strongest backend or Tk directly.

    Args:
        monkeypatch: Attribute patching fixture.
        platform_name: Simulated ``sys.platform``.
        backend_name: Module attribute receiving the recording fake.

    """
    FakePopup.calls.clear()
    monkeypatch.setattr(target=n, name="platform", value=platform_name)
    for name in (
        "WindowsNativePopup",
        "MacOSNativePopup",
        "LinuxNativePopup",
        "QrPopup",
    ):
        monkeypatch.setattr(
            target=n,
            name=name,
            value=FakePopup if name == backend_name else FailingPopup,
        )
    monkeypatch.setattr(
        target="sys.argv",
        name=["persienne", *Constants.demo_argv],
    )
    n.main()
    expect(actual=FakePopup.calls, expected=["run"])


def test_main_tk_failure_exits(monkeypatch: pytest.MonkeyPatch) -> None:
    """A Tk failure becomes an argparse-style error exit.

    Args:
        monkeypatch: Attribute patching fixture.

    """
    FakePopup.calls.clear()
    monkeypatch.setattr(target=n, name="QrPopup", value=DisplaylessPopup)
    monkeypatch.setattr(
        target="sys.argv",
        name=["persienne", *Constants.demo_argv, "--force-tk"],
    )
    with pytest.raises(expected_exception=SystemExit) as raised:
        n.main()
    expect(actual=raised.value.code, expected=Constants.exit_error)


def test_module_entrypoint(monkeypatch: pytest.MonkeyPatch) -> None:
    """``python -m tools.persienne`` delegates to ``main``.

    Args:
        monkeypatch: Attribute patching fixture.

    """
    FakePopup.calls.clear()
    monkeypatch.setattr(target=n, name="QrPopup", value=FakePopup)
    monkeypatch.setattr(
        target="sys.argv",
        name=["persienne", *Constants.demo_argv, "--force-tk"],
    )
    run_module(mod_name="tools.persienne", run_name="__main__")
    expect(actual=FakePopup.calls, expected=["run"])
    _ = import_module(name="tools.persienne.__main__")


def test_tk_popup_headless(monkeypatch: pytest.MonkeyPatch) -> None:
    """Headless construction builds, positions, runs, and closes.

    Args:
        monkeypatch: Attribute patching fixture.

    """
    FakeWidget.instances.clear()
    root: FakeRoot = FakeRoot()
    image: FakeImage = FakeImage(
        width=Constants.image_width,
        height=Constants.image_height,
    )
    _patch_tk(monkeypatch=monkeypatch, root=root, image=image)
    popup: n.QrPopup = n.QrPopup(config=cfg())
    expect(actual=image.factor, expected=Constants.subsample_factor)
    expect(actual=root.geometries[-1], expected="+1540+640")
    expect(actual=root.after_value, expected=Constants.after_ms)
    popup.run()
    check(condition=root.deiconified, reason="run deiconifies the window")
    check(condition=root.lifted, reason="run lifts the window")
    check(condition=root.looped, reason="run starts the mainloop")
    popup.close()
    check(condition=root.destroyed, reason="close destroys the window")
    popup.close()
    check(condition=root.destroyed, reason="close is idempotent")


def test_tk_links_open(monkeypatch: pytest.MonkeyPatch) -> None:
    """Link widgets open their URIs for pointer and key events.

    Args:
        monkeypatch: Attribute patching fixture.

    """
    FakeWidget.instances.clear()
    root: FakeRoot = FakeRoot()
    _patch_tk(
        monkeypatch=monkeypatch,
        root=root,
        image=FakeImage(
            width=Constants.small_image,
            height=Constants.small_image,
        ),
    )
    _ = n.QrPopup(config=cfg())
    link_widgets: list[FakeWidget] = [
        widget
        for widget in FakeWidget.instances
        if widget.kwargs.get("cursor") == "hand2"
    ]
    expect(actual=len(link_widgets), expected=Constants.link_count)
    opened: list[str] = []
    monkeypatch.setattr(
        target=n,
        name="open_uri",
        value=_recorded_open_uri(opened=opened),
    )
    for widget in link_widgets:
        for sequence in ("<Button-1>", "<Return>", "<space>"):
            callback: Callable[..., object] = widget.bindings[sequence]
            callback(None)
    expect(
        actual=opened,
        expected=["arrow://a"] * Constants.events_per_link
        + ["https://b"] * Constants.events_per_link,
    )


def test_tk_image_small_and_bad(monkeypatch: pytest.MonkeyPatch) -> None:
    """Small images are kept; undecodable data raises an error.

    Args:
        monkeypatch: Attribute patching fixture.

    """
    root: FakeRoot = FakeRoot()
    image: FakeImage = FakeImage(
        width=Constants.small_image,
        height=Constants.small_image,
    )
    _patch_tk(monkeypatch=monkeypatch, root=root, image=image)
    popup: n.QrPopup = n.QrPopup(config=cfg())
    small: FakeImage = FakeImage(
        width=Constants.small_image,
        height=Constants.small_image,
    )

    def small_image(**kwargs: object) -> FakeImage:
        """Return the prepared small image.

        Args:
            kwargs: ``PhotoImage`` options.

        Returns:
            The small fake image.

        """
        _ = kwargs
        return small

    def bad_image(**kwargs: object) -> FakeImage:
        """Raise a Tk decode error.

        Args:
            kwargs: ``PhotoImage`` options.

        Returns:
            Never returns.

        Raises:
            n.TclError: Always.

        """
        _ = kwargs
        msg: str = "bad"
        raise n.TclError(msg)

    monkeypatch.setattr(target=n, name="PhotoImage", value=small_image)
    load_image: Callable[..., FakeImage] = vars(n.QrPopup)["_load_qr_image"]
    expect(
        actual=load_image(popup, base64_image=Constants.qr_base64),
        expected=small,
    )
    monkeypatch.setattr(target=n, name="PhotoImage", value=bad_image)
    with pytest.raises(
        expected_exception=n.PopupArgumentError,
        match="not an image",
    ):
        load_image(popup, base64_image=Constants.qr_base64)


def test_tk_init_and_build_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """Display and build failures propagate with cleanup.

    Args:
        monkeypatch: Attribute patching fixture.

    """
    root: FakeRoot = FakeRoot()

    def bad_tk() -> FakeRoot:
        """Raise a display initialization error.

        Returns:
            Never returns.

        Raises:
            n.TclError: Always.

        """
        msg: str = "display"
        raise n.TclError(msg)

    def fake_tk() -> FakeRoot:
        """Return the prepared fake root.

        Returns:
            The fake root.

        """
        return root

    def bad_image_load(self: n.QrPopup, **kwargs: object) -> FakeImage:
        """Raise a QR decode error during build.

        Args:
            self: Popup under construction.
            kwargs: ``_load_qr_image`` keywords.

        Returns:
            Never returns.

        Raises:
            n.PopupArgumentError: Always.

        """
        _ = (self, kwargs)
        msg: str = "bad"
        raise n.PopupArgumentError(msg)

    monkeypatch.setattr(target=n, name="Tk", value=bad_tk)
    with pytest.raises(
        expected_exception=RuntimeError,
        match="graphical display",
    ):
        n.QrPopup(config=cfg())
    monkeypatch.setattr(target=n, name="Tk", value=fake_tk)
    monkeypatch.setattr(
        target=n.QrPopup,
        name="_load_qr_image",
        value=bad_image_load,
    )
    with pytest.raises(expected_exception=n.PopupArgumentError, match="bad"):
        n.QrPopup(config=cfg())
    check(condition=root.destroyed, reason="build failure destroys the root")


def test_tk_position_top_left(monkeypatch: pytest.MonkeyPatch) -> None:
    """``TOP_LEFT`` places the popup at the margin offset.

    Args:
        monkeypatch: Attribute patching fixture.

    """
    FakeWidget.instances.clear()
    root: FakeRoot = FakeRoot()
    _patch_tk(
        monkeypatch=monkeypatch,
        root=root,
        image=FakeImage(
            width=Constants.small_image,
            height=Constants.small_image,
        ),
    )
    _ = n.QrPopup(
        config=replace(
            cfg(),
            corner=n.Corner.TOP_LEFT,
            margin=Constants.corner_margin,
            timeout_seconds=None,
            always_on_top=False,
            borderless=False,
        ),
    )
    expect(actual=root.geometries[-1], expected="+7+7")


def test_main_validation_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """Missing arguments exit with an argparse error status.

    Args:
        monkeypatch: Attribute patching fixture.

    """
    monkeypatch.setattr(target="sys.argv", name=["persienne"])
    with pytest.raises(expected_exception=SystemExit) as raised:
        n.main()
    expect(actual=raised.value.code, expected=Constants.exit_error)
