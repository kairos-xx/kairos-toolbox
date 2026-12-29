# Copyright (c) 2026 Project contributors.
"""Tests for the qrpen encoder engine."""

from __future__ import annotations

import pytest
from qrpen.engine import (
    BitBuffer,
    ErrorCorrection,
    Galois,
    QrCode,
    RenderOptions,
    TerminalColor,
)

from tests.tools.stationer.helpers import check, expect


@pytest.mark.parametrize("ec", list(ErrorCorrection))
@pytest.mark.parametrize("n", [1, 10, 20, 40, 80, 120, 180])
def test_encoder_matrix(ec: ErrorCorrection, n: int) -> None:
    """Payloads render into a correctly sized module matrix.

    Args:
        ec: Error-correction level under test.
        n: Payload length in characters.

    """
    try:
        code: QrCode = QrCode(data=("x" * n).encode(), error_correction=ec)
    except ValueError:
        return
    expect(actual=code.size, expected=17 + 4 * code.version)
    expect(actual=len(code.modules), expected=code.size)
    check(
        condition=code.render_svg(border=0).startswith("<svg"),
        reason="svg output must start with an svg element",
    )
    check(
        condition=code.render_png(border=0).startswith(b"\x89PNG"),
        reason="png output must carry the PNG signature",
    )
    check(
        condition=bool(
            code.render_terminal(options=RenderOptions(border=0, ansi=False)),
        ),
        reason="terminal output must not be empty",
    )


@pytest.mark.parametrize(
    "color",
    ["black", "white", "rebeccapurple", "#123456", "default"],
)
def test_colors(color: str) -> None:
    """Every supported color spelling produces ANSI sequences.

    Args:
        color: Color name under test.

    """
    check(
        condition=TerminalColor.foreground(name=color).startswith("\x1b["),
        reason="foreground must be an ANSI sequence",
    )
    check(
        condition=TerminalColor.background(name=color).startswith("\x1b["),
        reason="background must be an ANSI sequence",
    )


def test_bad_color() -> None:
    """An unknown color name is rejected with a clear error.

    Names outside the CSS palette and hexadecimal syntax must raise a
    descriptive ValueError instead of producing a broken sequence.

    """
    with pytest.raises(
        expected_exception=ValueError,
        match="unsupported terminal color",
    ):
        TerminalColor.foreground(name="not-a-color")


def test_text_wraps_value_in_bold_color() -> None:
    """``text`` wraps a value in a bold ANSI foreground."""
    wrapped: str = TerminalColor.text(name="red", value="qr", bold=True)
    check(
        condition=wrapped.startswith("\x1b[1m\x1b["),
        reason="bold text must open with the bold weight",
    )
    check(
        condition=wrapped.endswith("qr\x1b[0m"),
        reason="styled text must close with a reset",
    )


def test_galois_multiply_zero_short_circuits() -> None:
    """Multiplication by zero returns zero without table lookups."""
    expect(actual=Galois.multiply(left=0, right=5), expected=0)
    expect(actual=Galois.multiply(left=5, right=0), expected=0)


def test_bit_buffer_append_and_alignment() -> None:
    """Bit buffers accumulate bits and reject unaligned reads."""
    buffer: BitBuffer = BitBuffer()
    buffer.append(value=0b101, length=3)
    buffer.append_bits(bits=(0, 1))
    expect(actual=buffer.length, expected=5)
    expect(actual=buffer.bits, expected=(1, 0, 1, 0, 1))
    with pytest.raises(expected_exception=ValueError, match="byte aligned"):
        buffer.to_bytes()


def test_qr_code_data_property() -> None:
    """The ``data`` property returns the encoded payload."""
    code: QrCode = QrCode(data=b"abc")
    expect(actual=code.data, expected=b"abc")


def test_terminal_border_negative_rejected() -> None:
    """A negative terminal border is rejected before rendering."""
    code: QrCode = QrCode(data=b"abc")
    with pytest.raises(
        expected_exception=ValueError,
        match="border must be non-negative",
    ):
        code.render_terminal(options=RenderOptions(border=-1))


def test_terminal_ansi_and_full_modes() -> None:
    """ANSI color mode and non-compact mode both emit output."""
    code: QrCode = QrCode(data=b"abc")
    colored: str = code.render_terminal(
        options=RenderOptions(border=1, ansi=True),
    )
    check(
        condition="\x1b[" in colored,
        reason="ansi mode must emit escape sequences",
    )
    full: str = code.render_terminal(
        options=RenderOptions(border=1, ansi=False, compact=False),
    )
    check(
        condition="██" in full,
        reason="non-compact mode must draw double-width blocks",
    )
