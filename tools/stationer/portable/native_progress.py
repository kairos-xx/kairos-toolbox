"""Generate the dependency-free bootstrap progress application."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from textwrap import dedent
from typing import ClassVar, final


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class WindowConfig:
    """Describe generated bootstrap-window defaults.

    Attributes:
        title: Window title.
        status: Initial status text.
        width: Initial client width in pixels.
        height: Initial client height in pixels.
        minimum_width: Smallest client width the layout supports.
        minimum_height: Smallest client height the layout supports.

    """

    title: str = "Installing"
    status: str = "Preparing..."
    width: int = 480
    height: int = 190
    minimum_width: ClassVar[int] = 420
    minimum_height: ClassVar[int] = 170

    def __post_init__(self) -> None:
        """Reject geometry that cannot hold the progress controls.

        Raises:
            ValueError: When the window is smaller than its layout minimum.

        """
        if (
            self.width < self.minimum_width
            or self.height < self.minimum_height
        ):
            msg: str = "bootstrap window must be at least 420 by 170 pixels"
            raise ValueError(msg)


@final
class NativeProgressWindow:
    """Generate native, loopback-controlled progress-window sources.

    This improves the supplied prototype by validating geometry and keeping
    native source outside Python string literals. The executable has a GUI
    server mode and a control-client mode, so shell bootstraps can update it
    before Python or PySide exists.
    """

    def __init__(self, *, config: WindowConfig) -> None:
        """Initialize the generator.

        Args:
            config: Validated window geometry and embedded texts.

        """
        self._config = config

    @staticmethod
    def build_documentation() -> str:
        """Return build and shell-control documentation.

        Returns:
            Markdown describing native builds and the control protocol.

        """
        return dedent(
            text="""\
            # Native bootstrap progress

            The executable owns a native window and a loopback-only control
            socket. It does not need Python or PySide.

            ```sh
            progress-window --id installer serve
            progress-window --id installer status "Installing Python..."
            progress-window --id installer progress 35
            progress-window --id installer close
            ```

            Build Windows with MSVC and `user32`, `comctl32`, `ws2_32`;
            macOS with clang and Cocoa; Linux with a C compiler and X11.
            """,
        )

    def generate(self, *, output_dir: Path) -> tuple[Path, ...]:
        """Generate native sources and platform build instructions.

        Args:
            output_dir: Directory receiving the generated sources.

        Returns:
            Written file paths in generation order.

        """
        output_dir.mkdir(parents=True, exist_ok=True)
        generated: tuple[tuple[str, str, bool], ...] = (
            ("common.h", self._template(name="progress-common.h.tmpl"), False),
            (
                "windows.c",
                self._template(name="progress-windows.c.tmpl"),
                True,
            ),
            ("macos.m", self._template(name="progress-macos.m.tmpl"), False),
            ("linux.c", self._template(name="progress-linux.c.tmpl"), False),
        )
        paths: list[Path] = []
        for name, source, windows in generated:
            path: Path = output_dir / name
            path.write_text(
                data=self._render(template=source, windows=windows),
                encoding="utf-8",
            )
            paths.append(path)
        build: Path = output_dir / "BUILD.md"
        build.write_text(data=self.build_documentation(), encoding="utf-8")
        paths.append(build)
        return tuple(paths)

    @classmethod
    def _wide_escape(cls, *, value: str) -> str:
        """Escape ASCII-compatible text for a Windows wide literal.

        Args:
            value: Raw text embedded in the wide literal.

        Returns:
            Escaped wide-literal content.

        Raises:
            ValueError: When the text is not ASCII-compatible.

        """
        try:
            value.encode(encoding="ascii", errors="strict")
        except UnicodeEncodeError as error:
            msg: str = "Windows embedded defaults must currently be ASCII."
            raise ValueError(msg) from error
        return cls._c_escape(value=value)

    @staticmethod
    def _c_escape(*, value: str) -> str:
        """Escape text for C and Objective-C string literals.

        Args:
            value: Raw text embedded in the literal.

        Returns:
            Escaped literal content.

        """
        return (
            value.replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("\n", "\\n")
        )

    @staticmethod
    def _template(*, name: str) -> str:
        """Read one shipped native source template.

        Args:
            name: Template filename in the native templates directory.

        Returns:
            The template text.

        """
        return (Path(__file__).parent / "native" / name).read_text(
            encoding="utf-8",
        )

    def _render(self, *, template: str, windows: bool = False) -> str:
        """Render one native source template.

        Args:
            template: Template text containing replacement markers.
            windows: Whether to emit Windows wide-literal markers too.

        Returns:
            The rendered native source.

        """
        config: WindowConfig = self._config
        replacements: dict[str, str] = {
            "__WIDTH__": str(object=config.width),
            "__HEIGHT__": str(object=config.height),
            "__CONTENT_WIDTH__": str(object=config.width - 48),
            "__CANCEL_X__": str(object=config.width - 214),
            "__DETAILS_X__": str(object=config.width - 114),
            "__TITLE__": self._c_escape(value=config.title),
            "__STATUS__": self._c_escape(value=config.status),
        }
        if windows:
            replacements["__TITLE_W__"] = self._wide_escape(value=config.title)
            replacements["__STATUS_W__"] = self._wide_escape(
                value=config.status,
            )
        rendered: str = template
        for marker, value in replacements.items():
            rendered = rendered.replace(marker, value)
        return rendered.strip() + "\n"
