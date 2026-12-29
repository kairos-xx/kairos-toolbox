"""Typed public models for QRpen."""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final, final

from qrpen.engine import ErrorCorrection


class OutputFormat(StrEnum):
    """Supported portable output formats.

    Attributes:
        txt: Plain UTF-8 text artifact.
        md: Markdown-fenced text artifact.
        hook: Framed QR plus session instruction.
        png: Lossless PNG image.
        svg: Responsive viewBox-only SVG.

    """

    txt = "txt"
    md = "md"
    hook = "hook"
    png = "png"
    svg = "svg"


class SizeUnit(StrEnum):
    """Units used by rendered dimensions.

    Attributes:
        characters: Terminal/text character cells.
        pixels: Raster pixels (PNG).
        viewport: SVG viewBox units.
        modules: Raw QR module count.

    """

    characters = "characters"
    pixels = "pixels"
    viewport = "viewport"
    modules = "modules"


@dataclass(frozen=True, slots=True, kw_only=True)
class QrSize:
    """Two-dimensional rendered size.

    Attributes:
        width: Rendered width.
        height: Rendered height.
        unit: Unit the dimensions are expressed in.

    """

    width: int
    height: int
    unit: SizeUnit


@dataclass(frozen=True, slots=True, kw_only=True)
class QrRequest:
    """Exact content to encode and optional companion instruction.

    Attributes:
        content: Text or URI to encode.
        instruction: Follow-up instruction for hook output.
        error_correction: QR error-correction level.

    """

    content: str
    instruction: str | None = None
    error_correction: ErrorCorrection = ErrorCorrection.medium


@dataclass(frozen=True, slots=True, kw_only=True)
class ExportOptions:
    """Portable-rendering options.

    Attributes:
        border: Quiet-zone width in QR modules.
        invert: Swap dark and light modules.
        ratio: Terminal cell height/width compensation.
        scale: PNG pixels per QR module.
        foreground: CSS color for dark modules.
        background: CSS color for the quiet zone.

    """

    border: int = 2
    invert: bool = False
    ratio: float = 2.6
    scale: int = 8
    foreground: str = "black"
    background: str = "white"


@dataclass(frozen=True, slots=True, kw_only=True)
class TerminalOptions:
    """Terminal-rendering options.

    Attributes:
        border: Quiet-zone width in QR modules.
        compact: Half-height cells via upper-half blocks.
        invert: Swap dark and light modules.
        ansi: Emit truecolor escape sequences.
        frame: Wrap the code in a box-drawing frame.
        frame_color: Frame CSS color.
        qr_foreground: Module CSS color.
        qr_background: Quiet-zone CSS color.

    """

    border: int = 2
    compact: bool = True
    invert: bool = False
    ansi: bool = True
    frame: bool = False
    frame_color: str = "blue"
    qr_foreground: str = "black"
    qr_background: str = "white"


@dataclass(frozen=True, slots=True, kw_only=True)
class QrArtifact:
    """Rendered content plus stable metadata.

    Attributes:
        content: Rendered text or binary payload.
        media_type: MIME type of the artifact.
        extension: Filename extension for the artifact.
        version: QR version used.
        module_count: QR module count per side.
        encoded_content: Source content that was encoded.
        instruction: Companion instruction, when set.
        size: Measured rendered dimensions.

    """

    content: str | bytes
    media_type: str
    extension: str
    version: int
    module_count: int
    encoded_content: str
    instruction: str | None
    size: QrSize


@dataclass(frozen=True, slots=True)
class ModeDefaults:
    """Per-mode option defaults, tuned independently per output mode.

    Attributes:
        export: Default export options for one mode.
        terminal: Default terminal options.

    """

    export: ExportOptions = field(default_factory=ExportOptions)
    terminal: TerminalOptions = field(default_factory=TerminalOptions)


@final
class Constants:
    """Group module-level constants.

    Attributes:
        mode_defaults: Grouped module constant.

    """

    mode_defaults: Final[dict[str, ModeDefaults]] = {
        name: ModeDefaults()
        for name in ("terminal", "txt", "md", "svg", "png", "hook")
    }
