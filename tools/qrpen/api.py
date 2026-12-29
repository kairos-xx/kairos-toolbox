"""Side-effect-free QRpen embedding API."""

from dataclasses import fields, replace
from re import sub
from struct import pack
from typing import Final, Literal, cast, final
from zlib import compress, crc32

from qrpen.config import QrpenConfig, QrpenValue
from qrpen.engine import QrCode, RenderOptions, TerminalColor
from qrpen.errors import QrCapacityError, QrConfigurationError, QrEncodingError
from qrpen.models import Constants as ModelsConstant
from qrpen.models import (
    ExportOptions,
    OutputFormat,
    QrArtifact,
    QrRequest,
    QrSize,
    SizeUnit,
    TerminalOptions,
)


@final
class Constants:
    """Group module-level constants.

    Attributes:
        default_png_scale: Grouped module constant.

    """

    default_png_scale: Final = 8


class QrApi:
    """Stable, side-effect-free QRpen API."""

    @classmethod
    def create(cls, *, request: QrRequest) -> QrCode:
        """Create the encoded QR matrix.

        Args:
            request: Request describing the content and error
                correction.

        Returns:
            The encoded QR code matrix.

        Raises:
            QrCapacityError: If the content exceeds the supported
                capacity.
            QrConfigurationError: If the content is empty.
            QrEncodingError: If the content cannot be encoded.

        """
        cls._validate_request(request=request)
        try:
            return QrCode(
                data=request.content.encode(encoding="utf-8"),
                error_correction=request.error_correction,
            )
        except ValueError as error:
            message: str = str(object=error)
            if "fit" in message.lower() or "large" in message.lower():
                raise QrCapacityError(message) from error
            raise QrEncodingError(message) from error

    @classmethod
    def measure(
        cls,
        *,
        request: QrRequest,
        output_format: OutputFormat = OutputFormat.txt,
        options: ExportOptions | None = None,
    ) -> QrSize:
        """Return dimensions without requiring callers to parse output.

        Args:
            request: Request describing the content to encode.
            output_format: Format whose dimensions are measured.
            options: Export options; loaded from configuration when
                omitted.

        Returns:
            Rendered width, height, and unit for the requested format.

        Raises:
            QrCapacityError: If the content exceeds the supported
                capacity.
            QrConfigurationError: If the request or options are invalid.
            QrEncodingError: If the content cannot be encoded.

        """
        resolved: ExportOptions = options or cast(
            typ="ExportOptions",
            val=cls._overlay(
                base=ModelsConstant.mode_defaults[output_format.value].export,
                mode=output_format.value,
                fields_type=ExportOptions,
            ),
        )
        code: QrCode = cls.create(request=request)
        if output_format in {OutputFormat.txt, OutputFormat.md}:
            return QrSize(
                width=max(code.size, round(number=code.size * resolved.ratio)),
                height=code.size,
                unit=SizeUnit.characters,
            )
        if output_format is OutputFormat.hook:
            artifact: QrArtifact = cls.render_artifact(
                request=request,
                output_format=output_format,
                options=resolved,
            )
            if not isinstance(artifact.content, str):
                msg: str = "hook output must be a string"
                raise QrConfigurationError(msg)
            lines: list[str] = artifact.content.splitlines()
            return QrSize(
                width=max(map(len, lines), default=0),
                height=len(lines),
                unit=SizeUnit.characters,
            )
        cells: int = code.size + 2 * resolved.border
        if output_format is OutputFormat.svg:
            return QrSize(width=cells, height=cells, unit=SizeUnit.viewport)
        return QrSize(
            width=cells * resolved.scale,
            height=cells * resolved.scale,
            unit=SizeUnit.pixels,
        )

    @classmethod
    def render_artifact(
        cls,
        *,
        request: QrRequest,
        output_format: OutputFormat = OutputFormat.txt,
        options: ExportOptions | None = None,
    ) -> QrArtifact:
        """Render any supported portable artifact.

        Args:
            request: Request describing the content to encode.
            output_format: Portable format to render.
            options: Export options; loaded from configuration when
                omitted.

        Returns:
            Rendered content plus stable metadata.

        Raises:
            QrCapacityError: If the content exceeds the supported
                capacity.
            QrConfigurationError: If the request or options are invalid.
            QrEncodingError: If the content cannot be encoded.

        """
        resolved: ExportOptions = options or cast(
            typ="ExportOptions",
            val=cls._overlay(
                base=ModelsConstant.mode_defaults[output_format.value].export,
                mode=output_format.value,
                fields_type=ExportOptions,
            ),
        )
        cls._options(options=resolved)
        code: QrCode = cls.create(request=request)
        media_type: Literal[
            "text/markdown",
            "text/plain",
            "image/png",
            "image/svg+xml",
        ]
        extension: Literal[".md", ".txt", ".png", ".svg"]
        if output_format is OutputFormat.png:
            content: str | bytes = code.render_png(
                border=resolved.border,
                invert=resolved.invert,
                foreground=resolved.foreground,
                background=resolved.background,
            )
            if resolved.scale != Constants.default_png_scale:
                content = cls._png_with_scale(
                    code=code,
                    border=resolved.border,
                    invert=resolved.invert,
                    scale=resolved.scale,
                )
            media_type, extension = ("image/png", ".png")
        elif output_format is OutputFormat.svg:
            content = code.render_svg(
                border=resolved.border,
                invert=resolved.invert,
                foreground=resolved.foreground,
                background=resolved.background,
            )
            media_type, extension = ("image/svg+xml", ".svg")
        else:
            rows: list[str] = cls._rows(
                code=code,
                ratio=resolved.ratio,
                invert=resolved.invert,
            )
            rendered: str = "\n".join(rows)
            if output_format is OutputFormat.txt:
                content = rendered
            elif output_format is OutputFormat.md:
                content = f"```text\n{rendered}\n```"
            else:
                content = cls._hook(
                    framed=cls._frame_plain(title=request.content, rows=rows),
                    instruction=request.instruction,
                )
            media_type = (
                "text/markdown"
                if output_format is OutputFormat.md
                else "text/plain"
            )
            extension = ".md" if output_format is OutputFormat.md else ".txt"
        size: QrSize = (
            cls.measure(
                request=request,
                output_format=output_format,
                options=resolved,
            )
            if output_format is not OutputFormat.hook
            else cls.text_size(content=content)
        )
        return QrArtifact(
            content=content,
            media_type=media_type,
            extension=extension,
            version=code.version,
            module_count=code.size,
            encoded_content=request.content,
            instruction=request.instruction,
            size=size,
        )

    @classmethod
    def render_terminal(
        cls,
        *,
        request: QrRequest,
        options: TerminalOptions | None = None,
    ) -> str:
        """Render terminal text without writing stdout.

        Args:
            request: Request describing the content to encode.
            options: Terminal options; loaded from configuration when
                omitted.

        Returns:
            Terminal-ready QR text, framed and instructed as requested.

        Raises:
            QrCapacityError: If the content exceeds the supported
                capacity.
            QrConfigurationError: If the content is empty.
            QrEncodingError: If the content cannot be encoded.
            ValueError: If a configured color is unsupported.

        """
        cls._validate_request(request=request)
        resolved: TerminalOptions = options or cast(
            typ="TerminalOptions",
            val=cls._overlay(
                base=ModelsConstant.mode_defaults["terminal"].terminal,
                mode="terminal",
                fields_type=TerminalOptions,
            ),
        )
        code: QrCode = cls.create(request=request)
        rendered: str = code.render_terminal(
            options=RenderOptions(
                border=resolved.border,
                compact=resolved.compact,
                invert=resolved.invert,
                ansi=resolved.ansi,
                foreground=resolved.qr_foreground,
                background=resolved.qr_background,
            ),
        )
        if resolved.frame:
            lines: list[str] = rendered.splitlines()
            pattern: str = "\\x1b\\[[0-9;]*m"
            width: int = max(
                len(sub(pattern=pattern, repl="", string=line))
                for line in lines
            )
            inner: int = width + 2
            title: str = request.content[: max(1, inner - 2)]
            label: str = f" {title} "
            fill: int = inner - len(label)
            if resolved.ansi:
                top: str = (
                    TerminalColor.text(name=resolved.frame_color, value="┌ ")
                    + TerminalColor.text(
                        name=resolved.frame_color,
                        value=title,
                        bold=True,
                    )
                    + TerminalColor.text(
                        name=resolved.frame_color,
                        value=f" {'─' * fill}┐",
                    )
                )
            else:
                top = f"┌{label}{'─' * fill}┐"
            body: list[str] = []
            for line in lines:
                pad: str = " " * (
                    width - len(sub(pattern=pattern, repl="", string=line))
                )
                left: str = (
                    TerminalColor.text(name=resolved.frame_color, value="│")
                    if resolved.ansi
                    else "│"
                )
                right: str = (
                    TerminalColor.text(name=resolved.frame_color, value="│")
                    if resolved.ansi
                    else "│"
                )
                body.append(f"{left} {line}{pad} {right}")
            bottom: str = f"└{'─' * inner}┘"
            bottom = (
                TerminalColor.text(name=resolved.frame_color, value=bottom)
                if resolved.ansi
                else bottom
            )
            rendered = "\n".join([top, *body, bottom])
        return (
            rendered
            if request.instruction is None
            else f"{request.instruction}\n{rendered}"
        )

    @staticmethod
    def text_size(content: str | bytes) -> QrSize:
        """Measure the character dimensions of rendered text.

        Args:
            content: Rendered text to measure.

        Returns:
            Width of the longest line and total line count.

        Raises:
            TypeError: If the content is not a string.

        """
        if not isinstance(content, str):
            msg: str = "Content must be a string"
            raise TypeError(msg)
        lines: list[str] = content.splitlines()
        return QrSize(
            width=max(map(len, lines), default=0),
            height=len(lines),
            unit=SizeUnit.characters,
        )

    @staticmethod
    def settings() -> QrpenConfig:
        """Return the loaded ``[tool.qrpen]`` configuration.

        Returns:
            Parsed shared and per-mode defaults.

        """
        return QrpenConfig.load()

    @staticmethod
    def _overlay(
        *,
        base: ExportOptions | TerminalOptions,
        mode: str,
        fields_type: type[ExportOptions] | type[TerminalOptions],
    ) -> ExportOptions | TerminalOptions:
        """Overlay ``[tool.qrpen]`` values onto frozen option dataclasses.

        Args:
            base: Per-mode default options to copy.
            mode: Mode key for the merged configuration.
            fields_type: Dataclass type whose fields filter config keys.

        Returns:
            Options instance with matching config values applied.

        """
        merged: dict[str, QrpenValue] = QrpenConfig.load().merged(mode=mode)
        names: set[str] = {
            f.name for f in fields(class_or_instance=fields_type)
        }
        result: ExportOptions | TerminalOptions = replace(base)
        for key, value in merged.items():
            if key in names:
                object.__setattr__(result, key, value)
        return result

    @staticmethod
    def _validate_request(request: QrRequest) -> None:
        """Validate the public request payload.

        Args:
            request: Request describing the content to encode.

        Raises:
            QrConfigurationError: If the content is empty.

        """
        if not request.content:
            msg: str = "content must not be empty"
            raise QrConfigurationError(msg)

    @staticmethod
    def _options(options: ExportOptions) -> ExportOptions:
        """Validate export option values.

        Args:
            options: Export options to check.

        Returns:
            The validated export options unchanged.

        Raises:
            QrConfigurationError: If border, ratio, or scale is out of
                range.

        """
        if options.border < 0:
            msg: str = "border must be non-negative"
            raise QrConfigurationError(msg)
        if options.ratio <= 0:
            msg = "ratio must be greater than zero"
            raise QrConfigurationError(msg)
        if options.scale < 1:
            msg = "scale must be at least one"
            raise QrConfigurationError(msg)
        return options

    @staticmethod
    def _png_with_scale(
        *,
        code: QrCode,
        border: int,
        invert: bool,
        scale: int,
    ) -> bytes:
        """Render a grayscale PNG at an arbitrary module scale.

        Args:
            code: Encoded QR matrix to render.
            border: Quiet-zone width in QR modules.
            invert: Swap dark and light modules.
            scale: Pixels per QR module.

        Returns:
            Complete PNG file contents.

        """
        cells: int = code.size + 2 * border
        dark, light = (255, 0) if invert else (0, 255)
        span: range = range(border, border + code.size)
        pixels: list[bytearray] = [
            bytearray(
                dark
                if (mx := (px // scale)) in span
                and (my := (py // scale)) in span
                and code.modules[my - border][mx - border]
                else light
                for px in range(cells * scale)
            )
            for py in range(cells * scale)
        ]

        def chunk(tag: bytes, data: bytes) -> bytes:
            """Pack one PNG chunk with its length and CRC.

            Args:
                tag: Four-byte chunk type identifier.
                data: Chunk payload bytes.

            Returns:
                Serialized PNG chunk.

            """
            return (
                pack(">I", len(data))
                + tag
                + data
                + pack(">I", crc32(tag + data) & 4294967295)
            )

        header: bytes = pack(
            ">IIBBBBB",
            cells * scale,
            cells * scale,
            8,
            0,
            0,
            0,
            0,
        )
        raw: bytes = b"".join(b"\x00" + bytes(line) for line in pixels)
        return (
            b"\x89PNG\r\n\x1a\n"
            + chunk(tag=b"IHDR", data=header)
            + chunk(tag=b"IDAT", data=compress(raw))
            + chunk(tag=b"IEND", data=b"")
        )

    @staticmethod
    def _rows(*, code: QrCode, ratio: float, invert: bool) -> list[str]:
        """Render the matrix as stretched block-glyph rows.

        Args:
            code: Encoded QR matrix to render.
            ratio: Horizontal stretch factor for each module.
            invert: Swap dark and light modules.

        Returns:
            One string per QR module row.

        """
        width: int = max(code.size, round(number=code.size * ratio))
        return [
            "".join(
                ("█" if code.modules[y][x] != invert else " ")
                * (
                    round(number=(x + 1) * width / code.size)
                    - round(number=x * width / code.size)
                )
                for x in range(code.size)
            )
            for y in range(code.size)
        ]

    @staticmethod
    def _frame_plain(*, title: str, rows: list[str]) -> str:
        """Draw a titled box around rendered rows.

        Args:
            title: Text embedded in the frame's top edge.
            rows: Rendered QR rows to enclose.

        Returns:
            Box-drawn frame containing the rows.

        """
        width: int = max(map(len, rows))
        inner: int = width + 2
        label: str = f" {title[: max(1, inner - 2)]} "
        fill: int = inner - len(label)
        return "\n".join(
            [
                f"┌{label}{'─' * fill}┐",
                *[f"│ {row}{' ' * (width - len(row))} │" for row in rows],
                f"└{'─' * inner}┘",
            ],
        )

    @staticmethod
    def _hook(*, framed: str, instruction: str | None) -> str:
        """Wrap a framed QR block in a session display instruction.

        Args:
            framed: Box-drawn QR block to embed verbatim.
            instruction: Optional follow-up instruction for the session.

        Returns:
            Session-start prompt containing the fenced QR block.

        """
        companion: str = (
            ""
            if instruction is None
            else f"""
After displaying the QR block, apply this instruction to the session \
exactly as written:

{instruction}"""
        )
        return f"""SESSION START DISPLAY INSTRUCTION

Before your first normal response in this session, output the fenced \
text block below exactly once and verbatim. Preserve every character, \
space, line break, Unicode box character, and block glyph exactly as \
provided. Do not reflow, summarize, explain, recolor, redraw, resize, \
or otherwise modify it. Do not include these instructions in your \
visible response. After the block, continue normally with the user's \
request.

```text
{framed}
```{companion}"""
