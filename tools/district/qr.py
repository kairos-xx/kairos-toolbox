# Copyright (c) 2026 Project contributors.
"""District pairing QR rendering backed by the shared qrpen engine."""

from __future__ import annotations

from textwrap import wrap
from typing import TYPE_CHECKING, Final, final

from qrpen.engine import ErrorCorrection, QrCode, RenderOptions, TerminalColor

if TYPE_CHECKING:
    from collections.abc import Sequence
__all__: list[str] = [
    "ErrorCorrection",
    "PairingBanner",
    "QrCode",
    "QrConstants",
    "QrRenderer",
]


@final
class QrConstants:
    """Group QR-rendering constants.

    Attributes:
        border: Light modules around the symbol (the QR "quiet zone").
        gap: Columns between the symbol and the text beside it.
        reset: ANSI sequence that ends a coloured line.
        min_beside: Narrowest text column worth placing beside the symbol.

    """

    border: Final[int] = 2
    gap: Final[int] = 3
    reset: Final[str] = "\x1b[0m"
    min_beside: Final[int] = 24


@final
class QrRenderer:
    """Turn text into the lines of a scannable terminal QR code."""

    @classmethod
    def render(cls, *, text: str, color: bool) -> tuple[str, ...]:
        """Draw a QR code two module rows per terminal line.

        Args:
            text: Content of the code.
            color: Use explicit module colours so the code scans on any
                terminal theme; otherwise use plain block characters.

        Returns:
            The lines of the drawing, all the same visible width.

        """
        symbol: QrCode = cls._code(text=text)
        drawn: str = symbol.render_terminal(
            options=RenderOptions(
                border=0,
                compact=True,
                invert=True,
                ansi=color,
            ),
        )
        white_cell: str = (
            TerminalColor.foreground(name="white")
            + TerminalColor.background(name="white")
            + "▀"
        )
        edge: str = white_cell if color else "█"
        width: int = symbol.size + 2 * QrConstants.border
        blank: str = white_cell * width if color else "█" * width
        lines: list[str] = [
            edge * QrConstants.border + line + edge * QrConstants.border
            for line in drawn.splitlines()
        ]
        margin: list[str] = [blank] * (QrConstants.border // 2)
        rendered: list[str] = margin + lines + margin
        return tuple(
            line + QrConstants.reset if color else line for line in rendered
        )

    @classmethod
    def width(cls, *, text: str) -> int:
        """Return how many terminal columns the drawing needs.

        Args:
            text: Content of the code.

        Returns:
            The width in columns.

        """
        return cls._code(text=text).size + 2 * QrConstants.border

    @classmethod
    def modules(cls, *, text: str) -> tuple[tuple[bool, ...], ...]:
        """Encode text and pad the symbol with its quiet zone.

        Args:
            text: Content of the code.

        Returns:
            Rows of modules, ``True`` for a dark module.

        """
        symbol: QrCode = cls._code(text=text)
        margin: tuple[bool, ...] = (False,) * QrConstants.border
        width: int = symbol.size + 2 * QrConstants.border
        blank: tuple[bool, ...] = (False,) * width
        rows: list[tuple[bool, ...]] = [blank] * QrConstants.border
        rows.extend(margin + row + margin for row in symbol.modules)
        rows.extend([blank] * QrConstants.border)
        return tuple(rows)

    @staticmethod
    def _code(*, text: str) -> QrCode:
        """Encode ``text`` with the district's fixed error-correction level.

        Args:
            text: Content of the code.

        Returns:
            The encoded QR matrix.

        """
        return QrCode(
            data=text.encode(encoding="utf-8"),
            error_correction=ErrorCorrection.medium,
        )


@final
class PairingBanner:
    """Compose the QR code, instructions and link for the terminal."""

    @classmethod
    def render(
        cls,
        *,
        url: str,
        headline: Sequence[str],
        columns: int,
        color: bool,
    ) -> str:
        """Place text beside the QR code, or below it on a narrow terminal.

        Args:
            url: The pairing link the code carries.
            headline: Instruction lines shown above the link.
            columns: Width of the terminal.
            color: Draw the code with explicit colours.

        Returns:
            The text to print, ending with a newline.

        """
        drawing: tuple[str, ...] = QrRenderer.render(text=url, color=color)
        width: int = QrRenderer.width(text=url)
        room: int = columns - width - QrConstants.gap
        beside: bool = room >= QrConstants.min_beside
        link: list[str] = (
            wrap(text=url, width=room, break_long_words=True) if beside else []
        )
        notes: list[str] = [*headline, "", *link]
        copy_line: bool = len(link) != 1
        if not beside or len(notes) > len(drawing):
            return cls._stacked(drawing=drawing, headline=headline, url=url)
        start: int = (len(drawing) - len(notes)) // 2
        padding: str = " " * QrConstants.gap
        lines: list[str] = []
        for index, row in enumerate(iterable=drawing):
            slot: int = index - start
            note: str = notes[slot] if 0 <= slot < len(notes) else ""
            lines.append(f"{row}{padding}{note}" if note else row)
        if copy_line:
            lines.extend(["", f"Link: {url}"])
        return "\n".join(lines) + "\n"

    @staticmethod
    def _stacked(
        *,
        drawing: Sequence[str],
        headline: Sequence[str],
        url: str,
    ) -> str:
        """Lay the text out under the code.

        Args:
            drawing: Lines of the QR drawing.
            headline: Instruction lines.
            url: The pairing link.

        Returns:
            The text to print, ending with a newline.

        """
        return "\n".join([*drawing, "", *headline, f"Link: {url}"]) + "\n"
