"""Display a compact cross-platform QR-code popup from the command line.

The module uses Python's standard-library Tk binding and delegates URI
opening to the operating system. It requires no PyPI packages. The Python
distribution must include Tk support.
"""

from __future__ import annotations

from argparse import Action as ArgparseAction
from argparse import ArgumentParser, Namespace
from base64 import b64decode
from binascii import Error as BinasciiError
from dataclasses import dataclass
from enum import StrEnum
from os import environ
from pathlib import Path
from shutil import which
from subprocess import CompletedProcess, run
from sys import platform
from textwrap import dedent
from tkinter import (
    BOTH,
    CENTER,
    FLAT,
    LEFT,
    NORMAL,
    TOP,
    Button,
    Frame,
    Label,
    PhotoImage,
    TclError,
    Tk,
)
from typing import TYPE_CHECKING, Final, final
from urllib.parse import urlparse
from webbrowser import open as open_uri

if TYPE_CHECKING:
    from collections.abc import Callable


class Corner(StrEnum):
    """Supported popup screen corners.

    Attributes:
        TOP_LEFT: Top-left screen corner.
        TOP_RIGHT: Top-right screen corner.
        BOTTOM_LEFT: Bottom-left screen corner.
        BOTTOM_RIGHT: Bottom-right screen corner.

    """

    TOP_LEFT = "top-left"
    TOP_RIGHT = "top-right"
    BOTTOM_LEFT = "bottom-left"
    BOTTOM_RIGHT = "bottom-right"


@dataclass(frozen=True, slots=True, kw_only=True)
class Link:
    """Describe one clickable popup link.

    Attributes:
        label: Human-readable link text.
        uri: URI opened when the link is activated.

    """

    label: str
    uri: str


@dataclass(frozen=True, slots=True, kw_only=True)
class PopupConfig:
    """Immutable popup configuration.

    Attributes:
        title: Small heading displayed inside the popup.
        message: Explanatory message displayed below the QR code.
        uri: Primary URI displayed as the first clickable link.
        short_url: Shortened URL displayed as the second clickable link.
        qr_base64: Base64-encoded PNG/GIF QR image.
        first_link: First clickable action.
        second_link: Second clickable action.
        corner: Screen corner receiving the popup.
        margin: Distance in logical pixels from screen edges.
        timeout_seconds: Optional automatic-close delay.
        always_on_top: Whether the popup stays above ordinary windows.
        borderless: Whether all window-manager chrome is removed.
        width: Fixed popup width in logical pixels.
        qr_size: Maximum QR display size in logical pixels.

    """

    title: str
    message: str
    uri: str
    short_url: str
    qr_base64: str
    first_link: Link
    second_link: Link
    corner: Corner
    margin: int
    timeout_seconds: float | None
    always_on_top: bool
    borderless: bool
    width: int
    qr_size: int


class PopupArgumentError(ValueError):
    """Raised when popup input cannot satisfy the UI contract."""


class NativeBackendError(RuntimeError):
    """Raised when an OS-native popup backend cannot run."""


@final
class Constants:
    """Group module-level constants.

    Attributes:
        resource_directory: Grouped module constant.

    """

    resource_directory: Final[Path] = (
        Path(__file__).resolve().with_name(name="templates")
    )


def _load_native_script(*, filename: str) -> str:
    """Load one platform-native popup resource.

    Args:
        filename: Resource filename relative to the native resource directory.

    Returns:
        UTF-8 script source.

    Raises:
        NativeBackendError: If the resource cannot be read.

    """
    try:
        return (Constants.resource_directory / filename).read_text(
            encoding="utf-8",
        )
    except OSError as error:
        msg: str = (
            f"Unable to load native popup resource {filename!r}: {error}"
        )
        raise NativeBackendError(msg) from error


class WindowsNativePopup:
    """Render a borderless native Windows WPF popup."""

    def __init__(self, *, config: PopupConfig) -> None:
        """Initialize the native Windows backend.

        Args:
            config: Popup configuration.

        Raises:
            NativeBackendError: If Windows PowerShell is unavailable.

        """
        self._config: PopupConfig = config
        self._powershell: str = next(
            (
                item
                for name in ("powershell.exe", "powershell")
                if (item := which(cmd=name)) is not None
            ),
            "",
        )
        if not self._powershell:
            msg: str = "Windows PowerShell is unavailable."
            raise NativeBackendError(msg)

    def run(self) -> None:
        """Run the WPF popup.

        Raises:
            NativeBackendError: If WPF fails.

        """
        result: CompletedProcess[str] = run(
            args=[
                self._powershell,
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                _load_native_script(filename="windows.tps1"),
            ],
            check=False,
            capture_output=True,
            text=True,
            env=_native_environment(config=self._config),
        )
        if result.returncode != 0:
            raise NativeBackendError(
                result.stderr.strip() or "Native Windows WPF popup failed.",
            )


class MacOSNativePopup:
    """Render a native AppKit popup through macOS JavaScript for Automation."""

    def __init__(self, *, config: PopupConfig) -> None:
        """Initialize the AppKit backend.

        Args:
            config: Popup configuration.

        Raises:
            NativeBackendError: If osascript is unavailable.

        """
        self._config: PopupConfig = config
        if which(cmd="osascript") is None:
            msg: str = "macOS osascript is unavailable."
            raise NativeBackendError(msg)

    def run(self) -> None:
        """Run the AppKit popup.

        Raises:
            NativeBackendError: If AppKit/JXA fails.

        """
        result: CompletedProcess[str] = run(
            args=[
                "/usr/bin/osascript",
                "-l",
                "JavaScript",
                "-e",
                _load_native_script(filename="macos.tjs"),
            ],
            check=False,
            capture_output=True,
            text=True,
            env=_native_environment(config=self._config),
        )
        if result.returncode != 0:
            raise NativeBackendError(
                result.stderr.strip() or "Native macOS AppKit popup failed.",
            )


class LinuxNativePopup:
    """Run the external native GTK/YAD backend."""

    def __init__(self, *, config: PopupConfig) -> None:
        """Initialize the Linux backend.

        Args:
            config: Popup configuration.

        Raises:
            NativeBackendError: If POSIX sh or YAD is unavailable.

        """
        self._config: PopupConfig = config
        self._shell: str = which(cmd="sh") or ""
        if not self._shell or which(cmd="yad") is None:
            msg: str = "The Linux native backend requires sh and YAD."
            raise NativeBackendError(msg)

    def run(self) -> None:
        """Run linux.tsh and open links reported by it.

        Raises:
            NativeBackendError: If the resource exits unsuccessfully.

        """
        result: CompletedProcess[str] = run(
            args=[
                self._shell,
                "-c",
                _load_native_script(filename="linux.tsh"),
            ],
            check=False,
            capture_output=True,
            text=True,
            env=_native_environment(config=self._config),
        )
        if result.returncode != 0:
            raise NativeBackendError(
                result.stderr.strip()
                or (
                    f"Linux native popup failed with exit code "
                    f"{result.returncode}."
                ),
            )
        for uri in (line.strip() for line in result.stdout.splitlines()):
            if uri:
                open_uri(url=uri, new=2, autoraise=True)


def _native_environment(*, config: PopupConfig) -> dict[str, str]:
    """Build environment variables consumed by native helper runtimes.

    Args:
        config: Popup configuration.

    Returns:
        Child-process environment.

    """
    environment: dict[str, str] = dict(environ)
    environment.update(
        {
            "POP_TITLE": config.title,
            "POP_MESSAGE": config.message,
            "POP_QR": config.qr_base64.split(sep=",", maxsplit=1)[-1],
            "POP_LINK1": config.first_link.uri,
            "POP_LINK1_LABEL": config.first_link.label,
            "POP_LINK2": config.second_link.uri,
            "POP_LINK2_LABEL": config.second_link.label,
            "POP_WIDTH": str(object=config.width),
            "POP_QR_SIZE": str(object=config.qr_size),
            "POP_MARGIN": str(object=config.margin),
            "POP_CORNER": config.corner.value,
            "POP_TIMEOUT": str(object=config.timeout_seconds or 0),
            "POP_TOPMOST": "1" if config.always_on_top else "0",
            "POP_BORDERLESS": "1" if config.borderless else "0",
        },
    )
    return environment


class QrPopup:
    """Render and own one fixed-size corner QR popup."""

    _PADDING: Final[int] = 18
    _LINK_CURSOR: Final[str] = "hand2"

    def __init__(self, *, config: PopupConfig) -> None:
        """Initialize the popup.

        Args:
            config: Validated immutable popup configuration.

        Raises:
            PopupArgumentError: If the QR image cannot be decoded or loaded.
            RuntimeError: If a graphical Tk display cannot be initialized.

        """
        self._config: PopupConfig = config
        try:
            self._root: Tk = Tk()
        except TclError as error:
            msg: str = (
                "Unable to initialize a graphical display. The Python "
                "installation must include Tk support and a desktop "
                "session must be available."
            )
            raise RuntimeError(msg) from error
        self._root.withdraw()
        try:
            self._qr_image: PhotoImage = self._load_qr_image(
                base64_image=config.qr_base64,
            )
            self._build()
        except Exception:
            self._root.destroy()
            raise

    def close(self) -> None:
        """Close the popup."""
        if self._root.winfo_exists():
            self._root.destroy()

    def run(self) -> None:
        """Show the popup and run its event loop."""
        self._root.deiconify()
        lift: Callable[[], None] = object.__getattribute__(self._root, "lift")
        lift()
        self._root.mainloop()

    @staticmethod
    def _decode_base64(*, value: str) -> bytes:
        """Decode strict base64, accepting an optional data-URI prefix.

        Args:
            value: Raw base64 or a base64 data URI.

        Returns:
            Decoded image bytes.

        Raises:
            PopupArgumentError: If the value is empty or malformed.

        """
        payload: str = (
            value.split(sep=",", maxsplit=1)[1]
            if value.startswith("data:") and "," in value
            else value
        )
        if not (normalized := "".join(payload.split())):
            msg: str = "QR image base64 must not be empty."
            raise PopupArgumentError(msg)
        try:
            return b64decode(s=normalized, validate=True)
        except (BinasciiError, ValueError) as error:
            msg = "QR image is not valid base64."
            raise PopupArgumentError(msg) from error

    @staticmethod
    def _open_link(*, uri: str) -> None:
        """Open a link with the operating-system registered handler.

        Args:
            uri: URI to open.

        """
        open_uri(url=uri, new=2, autoraise=True)

    def _load_qr_image(self, *, base64_image: str) -> PhotoImage:
        """Create a Tk image from encoded QR bytes.

        Args:
            base64_image: Base64-encoded PNG or GIF data.

        Returns:
            Loaded and size-limited image.

        Raises:
            PopupArgumentError: If Tk cannot decode the supplied image.

        """
        try:
            image: PhotoImage = PhotoImage(
                data=self._decode_base64(value=base64_image),
            )
        except TclError as error:
            msg: str = (
                "QR data decoded successfully but is not an image "
                "supported by Tk. PNG is recommended."
            )
            raise PopupArgumentError(msg) from error
        if (
            largest_dimension := max(image.width(), image.height())
        ) > self._config.qr_size:
            factor: int = max(
                1,
                (largest_dimension + self._config.qr_size - 1)
                // self._config.qr_size,
            )
            subsample: Callable[..., PhotoImage] = object.__getattribute__(
                image,
                "subsample",
            )
            return subsample(x=factor, y=factor)
        return image

    def _build(self) -> None:
        """Build the complete popup widget tree."""
        config: PopupConfig = self._config
        self._root.title(string=config.title)
        self._root.resizable(width=False, height=False)
        attributes: Callable[..., object] = object.__getattribute__(
            self._root,
            "attributes",
        )
        _ = attributes("-topmost", config.always_on_top)
        if config.borderless:
            self._root.overrideredirect(boolean=True)
        container: Frame = Frame(
            master=self._root,
            padx=self._PADDING,
            pady=self._PADDING,
        )
        container.pack(fill=BOTH, expand=True)
        title: Label = Label(
            master=container,
            text=config.title,
            anchor="w",
            justify=LEFT,
            font=("TkDefaultFont", 11, "bold"),
        )
        title.pack(side=TOP, fill="x", pady=(0, 10))
        qr: Label = Label(
            master=container,
            image=self._qr_image,
            anchor=CENTER,
        )
        qr.pack(side=TOP, pady=(0, 10))
        message: Label = Label(
            master=container,
            text=config.message,
            anchor=CENTER,
            justify=CENTER,
            wraplength=max(120, config.width - 2 * self._PADDING),
        )
        message.pack(side=TOP, fill="x", pady=(0, 10))
        links: Frame = Frame(master=container)
        links.pack(side=TOP, fill="x", pady=(0, 12))
        self._add_link(parent=links, link=config.first_link)
        self._add_link(parent=links, link=config.second_link)
        close: Button = Button(
            master=container,
            text="Close",
            command=self.close,
            default=NORMAL,
            relief=FLAT if config.borderless else "raised",
            padx=18,
        )
        close.pack(side=TOP)
        close.focus_set()
        self._root.bind(sequence="<Escape>", func=lambda _event: self.close())
        self._root.bind(sequence="<Return>", func=lambda _event: self.close())
        self._root.update_idletasks()
        requested_height: int = self._root.winfo_reqheight()
        self._root.geometry(newGeometry=f"{config.width}x{requested_height}")
        self._root.update_idletasks()
        self._position()
        if config.timeout_seconds is not None:
            self._root.after(
                ms=int(config.timeout_seconds * 1000),
                func=self.close,
            )

    def _add_link(self, *, parent: Frame, link: Link) -> None:
        """Add one keyboard- and pointer-activatable link.

        Args:
            parent: Parent link row.
            link: Link specification.

        """
        widget: Label = Label(
            master=parent,
            text=link.label,
            cursor=self._LINK_CURSOR,
            fg="#0067c0",
            padx=8,
            takefocus=True,
        )
        widget.pack(side=TOP, expand=True)
        widget.bind(
            sequence="<Button-1>",
            func=lambda _event, uri=link.uri: self._open_link(uri=uri),
        )
        widget.bind(
            sequence="<Return>",
            func=lambda _event, uri=link.uri: self._open_link(uri=uri),
        )
        widget.bind(
            sequence="<space>",
            func=lambda _event, uri=link.uri: self._open_link(uri=uri),
        )

    def _position(self) -> None:
        """Position the popup in the configured screen corner."""
        config: PopupConfig = self._config
        width: int = self._root.winfo_width()
        height: int = self._root.winfo_height()
        screen_width: int = self._root.winfo_screenwidth()
        screen_height: int = self._root.winfo_screenheight()
        x: int = (
            config.margin
            if config.corner in {Corner.TOP_LEFT, Corner.BOTTOM_LEFT}
            else screen_width - width - config.margin
        )
        y: int = (
            config.margin
            if config.corner in {Corner.TOP_LEFT, Corner.TOP_RIGHT}
            else screen_height - height - config.margin
        )
        self._root.geometry(newGeometry=f"+{max(0, x)}+{max(0, y)}")


def _uri(*, value: str, name: str) -> str:
    """Validate a URI supplied by the CLI.

    Args:
        value: Candidate URI.
        name: Argument name used in diagnostics.

    Returns:
        Validated URI.

    Raises:
        PopupArgumentError: If the URI has no scheme.

    """
    if not urlparse(url=value).scheme:
        msg: str = f"{name} must be an absolute URI with a scheme: {value!r}."
        raise PopupArgumentError(msg)
    return value


def _positive_int(value: str, /) -> int:
    """Parse a strictly positive integer.

    Args:
        value: CLI value.

    Returns:
        Parsed positive integer.

    Raises:
        PopupArgumentError: If the value is not positive.

    """
    if (parsed := int(value)) <= 0:
        msg: str = "Value must be greater than zero."
        raise PopupArgumentError(msg)
    return parsed


def _positive_float(value: str, /) -> float:
    """Parse a strictly positive floating-point value.

    Args:
        value: CLI value.

    Returns:
        Parsed positive value.

    Raises:
        PopupArgumentError: If the value is not positive.

    """
    if (parsed := float(value)) <= 0.0:
        msg: str = "Value must be greater than zero."
        raise PopupArgumentError(msg)
    return parsed


def build_parser() -> ArgumentParser:
    """Build the complete self-documenting command-line parser.

    Returns:
        Configured parser.

    """
    parser: ArgumentParser = ArgumentParser(
        prog="python -m tools.persienne",
        description=(
            "Display a compact QR popup using the strongest "
            "available OS-native backend, with Tkinter strictly as "
            "the final fallback."
        ),
        epilog=(
            dedent(
                text=(
                    "    BACKEND ORDER\n"
                    "      Windows : WPF via"
                    " native_popup_resources/windows.tps1 -> Tkinter\n"
                    "      macOS   : AppKit/JXA via"
                    " native_popup_resources/macos.tjs -> Tkinter\n"
                    "      Linux   : GTK/YAD via"
                    " native_popup_resources/linux.tsh -> Tkinter\n"
                    "\n"
                    "    CONTENT CONTRACT\n"
                    "      The popup contains one internal title, one QR"
                    " image, one message, exactly two\n"
                    "      clickable links, and one Close button. --uri and"
                    " --short-url are displayed as\n"
                    "      the two links unless their labels or targets are"
                    " overridden.\n"
                    "\n"
                    "    QR INPUT\n"
                    "      Use exactly one of --qr-base64 or --qr-base64-file."
                    " Raw base64 and\n"
                    "      data:image/...;base64,... are accepted."
                    " --qr-base64-file is recommended for\n"
                    "      large images because shells impose command-line"
                    " length limits.\n"
                    "\n"
                    "    WINDOW BEHAVIOR\n"
                    "      The default is borderless, fixed-size,"
                    " always-on-top, bottom-right, with a\n"
                    "      20 px margin. --window-frame restores OS chrome."
                    " --not-always-on-top disables\n"
                    "      topmost behavior. Absolute placement on Wayland can"
                    " be compositor-controlled.\n"
                    "\n"
                    "    FALLBACKS\n"
                    "      Native backend initialization/runtime failure falls"
                    " through to Tkinter.\n"
                    "      --force-tk bypasses native backends intentionally."
                    " Tk requires a Python build\n"
                    "      with Tk support and an active graphical desktop"
                    " session.\n"
                    "\n"
                    "    EXAMPLES\n"
                    '      python -m tools.persienne --title "Connect"'
                    ' --message "Scan or open a link."     --uri'
                    ' "arrow://session/v1/45a264" --short-url'
                    ' "https://example.com/a8K3x"     --qr-base64-file'
                    " qr.txt --timeout 120\n"
                    '      python -m tools.persienne --title "Login"'
                    ' --message "Authenticate."     --uri'
                    ' "arrow://login/abc" --short-url'
                    ' "https://example.com/abc"     --qr-base64 "$QR"'
                    " --corner top-right --margin 24 --width 400 --qr-size"
                    " 220\n"
                    "\n"
                    "    RESOURCE LAYOUT\n"
                    "      tools/persienne/templates/windows.tps1\n"
                    "      tools/persienne/templates/macos.tjs\n"
                    "      tools/persienne/templates/linux.tsh\n"
                    "\n"
                    "    EXIT/ERROR BEHAVIOR\n"
                    "      Argument and validation errors are reported by"
                    " argparse and exit with status 2.\n"
                    "      A native backend failure is recoverable and causes"
                    " Tk fallback. If Tk also\n"
                    "      cannot initialize, the command terminates with an"
                    " argparse-style error.\n"
                    "    "
                ),
            )
        ),
        formatter_class=__import__("argparse").RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--title",
        metavar="TEXT",
        help="Small heading inside the popup; required.",
    )
    parser.add_argument(
        "--message",
        metavar="TEXT",
        help="Message below the QR image; required.",
    )
    parser.add_argument(
        "--uri",
        metavar="URI",
        help="Displayed primary URI and default first-link target; required.",
    )
    parser.add_argument(
        "--short-url",
        metavar="URL",
        help=(
            "Displayed shortened URL and default second-link target; required."
        ),
    )
    qr_group: Callable[..., ArgparseAction] = (
        parser.add_mutually_exclusive_group().add_argument
    )
    _ = qr_group(
        "--qr-base64",
        metavar="BASE64",
        help="QR image as raw base64 or a base64 data URI.",
    )
    _ = qr_group(
        "--qr-base64-file",
        type=Path,
        metavar="PATH",
        help="UTF-8 file containing QR base64; recommended for large images.",
    )
    parser.add_argument(
        "--link-1",
        metavar="URI",
        help="Override first link target; default: --uri.",
    )
    parser.add_argument(
        "--link-1-label",
        metavar="TEXT",
        help="Override first displayed link caption; default: --uri.",
    )
    parser.add_argument(
        "--link-2",
        metavar="URI",
        help="Override second link target; default: --short-url.",
    )
    parser.add_argument(
        "--link-2-label",
        metavar="TEXT",
        help="Override second displayed link caption; default: --short-url.",
    )
    parser.add_argument(
        "--corner",
        choices=tuple(corner.value for corner in Corner),
        default=Corner.BOTTOM_RIGHT.value,
        help="Popup corner; default: %(default)s.",
    )
    parser.add_argument(
        "--margin",
        type=_positive_int,
        default=20,
        metavar="PX",
        help="Positive edge margin in logical pixels; default: %(default)s.",
    )
    parser.add_argument(
        "--width",
        type=_positive_int,
        default=360,
        metavar="PX",
        help="Positive fixed popup width; default: %(default)s.",
    )
    parser.add_argument(
        "--qr-size",
        type=_positive_int,
        default=190,
        metavar="PX",
        help="Positive maximum QR dimension; default: %(default)s.",
    )
    parser.add_argument(
        "--timeout",
        type=_positive_float,
        metavar="SECONDS",
        help="Positive auto-close delay; omit to remain open.",
    )
    parser.add_argument(
        "--window-frame",
        action="store_true",
        help=(
            "Restore normal OS window chrome; default is borderless/non"
            "-resizable."
        ),
    )
    parser.add_argument(
        "--not-always-on-top",
        action="store_true",
        help="Disable the default always-on-top behavior.",
    )
    parser.add_argument(
        "--force-tk",
        action="store_true",
        help="Bypass native backend detection and use Tkinter directly.",
    )
    return parser


def config_from_args(*, args: Namespace) -> PopupConfig:
    """Convert parsed CLI arguments into validated popup configuration.

    Args:
        args: Parsed CLI namespace.

    Returns:
        Validated popup configuration.

    Raises:
        PopupArgumentError: If a required URI cannot be inferred or image
            input fails.
        OSError: If the QR base64 file cannot be read.

    """
    required: dict[str, str | None] = {
        "--title": args.title,
        "--message": args.message,
        "--uri": args.uri,
        "--short-url": args.short_url,
    }
    if missing := [name for name, value in required.items() if value is None]:
        raise PopupArgumentError(
            "Missing required arguments: " + ", ".join(missing) + ".",
        )
    if args.qr_base64 is None and args.qr_base64_file is None:
        msg: str = "One of --qr-base64 or --qr-base64-file is required."
        raise PopupArgumentError(msg)
    qr_base64_value: str | None = args.qr_base64
    qr_base64_file: Path | None = args.qr_base64_file
    qr_base64: str = (
        qr_base64_value
        if qr_base64_value is not None
        else qr_base64_file.read_text(encoding="utf-8")
        if qr_base64_file is not None
        else ""
    )
    message: str = args.message
    uri: str = _uri(value=args.uri, name="--uri")
    short_url: str = _uri(value=args.short_url, name="--short-url")
    first_target: str = _uri(
        value=args.link_1 if args.link_1 is not None else uri,
        name="--link-1",
    )
    second_target: str = _uri(
        value=args.link_2 if args.link_2 is not None else short_url,
        name="--link-2",
    )
    return PopupConfig(
        title=args.title,
        message=message,
        uri=uri,
        short_url=short_url,
        qr_base64=qr_base64,
        first_link=Link(
            label=args.link_1_label if args.link_1_label is not None else uri,
            uri=first_target,
        ),
        second_link=Link(
            label=args.link_2_label
            if args.link_2_label is not None
            else short_url,
            uri=second_target,
        ),
        corner=Corner(args.corner),
        margin=args.margin,
        timeout_seconds=args.timeout,
        always_on_top=not args.not_always_on_top,
        borderless=not args.window_frame,
        width=args.width,
        qr_size=args.qr_size,
    )


def main() -> None:
    """Run the command-line popup application."""
    parser: ArgumentParser = build_parser()
    try:
        args: Namespace = parser.parse_args()
        config: PopupConfig = config_from_args(args=args)
        if not args.force_tk:
            backend: (
                type[WindowsNativePopup | MacOSNativePopup | LinuxNativePopup]
                | None
            ) = (
                WindowsNativePopup
                if platform == "win32"
                else MacOSNativePopup
                if platform == "darwin"
                else LinuxNativePopup
                if platform.startswith("linux")
                else None
            )
            if backend is not None:
                try:
                    backend(config=config).run()
                except NativeBackendError:
                    pass
                else:
                    return
        QrPopup(config=config).run()
    except (OSError, PopupArgumentError, RuntimeError) as error:
        parser.error(message=str(object=error))
