# Copyright (c) 2026 Project contributors.
"""QRpen: dependency-free QR generation for Python, prompts, and terminals."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from struct import pack
from typing import TYPE_CHECKING, Final, final
from zlib import compress, crc32

if TYPE_CHECKING:
    from collections.abc import Callable


@final
class Constants:
    """Group QR constants.

    Attributes:
        alphanumeric: QR alphanumeric-mode character table.
        export_scale: Default PNG pixels per module.
        finder_like_pattern: Finder-like pattern for penalty scoring.
        finder_quiet_run: Quiet-run length around finder patterns.
        format_generator: Format-info generator polynomial.
        format_mask: Format-info XOR mask.
        gf_primitive: Galois field primitive polynomial.
        max_version: Largest supported QR version.
        min_version: Smallest supported QR version.
        pad_bytes: Alternating ECC pad codewords.
        penalty_run_threshold: Run length before penalty scoring.
        terminal_colors: Supported ANSI foreground color names.
        text_width_denominator: Text-width correction denominator.
        text_width_numerator: Text-width correction numerator.
        timing_column: Timing-pattern column index.
        version_generator: Version-info generator polynomial.
        version_info_min_version: First version carrying version info.
        wide_count_min_version: First version with a 16-bit count field.

    """

    max_version: Final[int] = 13
    min_version: Final[int] = 1
    pad_bytes: Final[tuple[int, int]] = (0xEC, 0x11)
    gf_primitive: Final[int] = 0x11D
    format_generator: Final[int] = 0x537
    format_mask: Final[int] = 0x5412
    version_generator: Final[int] = 0x1F25
    alphanumeric: Final[str] = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"
    wide_count_min_version: Final[int] = 10
    version_info_min_version: Final[int] = 7
    timing_column: Final[int] = 6
    penalty_run_threshold: Final[int] = 5
    finder_quiet_run: Final[int] = 4
    export_scale: Final[int] = 8
    text_width_numerator: Final[int] = 13
    text_width_denominator: Final[int] = 5
    terminal_colors: Final[tuple[str, ...]] = (
        "default",
        "black",
        "red",
        "green",
        "yellow",
        "blue",
        "magenta",
        "cyan",
        "white",
        "bright-black",
        "bright-red",
        "bright-green",
        "bright-yellow",
        "bright-blue",
        "bright-magenta",
        "bright-cyan",
        "bright-white",
    )
    finder_like_pattern: Final[tuple[bool, ...]] = (
        True,
        False,
        True,
        True,
        True,
        False,
        True,
    )


@final
class TerminalColor:
    """Resolve CSS named colors and hexadecimal colors to ANSI truecolor.

    Attributes:
        named: CSS color name to RGB table.

    """

    named: Final[dict[str, tuple[int, int, int]]] = {
        "aliceblue": (240, 248, 255),
        "antiquewhite": (250, 235, 215),
        "aqua": (0, 255, 255),
        "aquamarine": (127, 255, 212),
        "azure": (240, 255, 255),
        "beige": (245, 245, 220),
        "bisque": (255, 228, 196),
        "black": (0, 0, 0),
        "blanchedalmond": (255, 235, 205),
        "blue": (0, 0, 255),
        "blueviolet": (138, 43, 226),
        "brown": (165, 42, 42),
        "burlywood": (222, 184, 135),
        "cadetblue": (95, 158, 160),
        "chartreuse": (127, 255, 0),
        "chocolate": (210, 105, 30),
        "coral": (255, 127, 80),
        "cornflowerblue": (100, 149, 237),
        "cornsilk": (255, 248, 220),
        "crimson": (220, 20, 60),
        "cyan": (0, 255, 255),
        "darkblue": (0, 0, 139),
        "darkcyan": (0, 139, 139),
        "darkgoldenrod": (184, 134, 11),
        "darkgray": (169, 169, 169),
        "darkgreen": (0, 100, 0),
        "darkgrey": (169, 169, 169),
        "darkkhaki": (189, 183, 107),
        "darkmagenta": (139, 0, 139),
        "darkolivegreen": (85, 107, 47),
        "darkorange": (255, 140, 0),
        "darkorchid": (153, 50, 204),
        "darkred": (139, 0, 0),
        "darksalmon": (233, 150, 122),
        "darkseagreen": (143, 188, 143),
        "darkslateblue": (72, 61, 139),
        "darkslategray": (47, 79, 79),
        "darkslategrey": (47, 79, 79),
        "darkturquoise": (0, 206, 209),
        "darkviolet": (148, 0, 211),
        "deeppink": (255, 20, 147),
        "deepskyblue": (0, 191, 255),
        "dimgray": (105, 105, 105),
        "dimgrey": (105, 105, 105),
        "dodgerblue": (30, 144, 255),
        "firebrick": (178, 34, 34),
        "floralwhite": (255, 250, 240),
        "forestgreen": (34, 139, 34),
        "fuchsia": (255, 0, 255),
        "gainsboro": (220, 220, 220),
        "ghostwhite": (248, 248, 255),
        "gold": (255, 215, 0),
        "goldenrod": (218, 165, 32),
        "gray": (128, 128, 128),
        "green": (0, 128, 0),
        "greenyellow": (173, 255, 47),
        "grey": (128, 128, 128),
        "honeydew": (240, 255, 240),
        "hotpink": (255, 105, 180),
        "indianred": (205, 92, 92),
        "indigo": (75, 0, 130),
        "ivory": (255, 255, 240),
        "khaki": (240, 230, 140),
        "lavender": (230, 230, 250),
        "lavenderblush": (255, 240, 245),
        "lawngreen": (124, 252, 0),
        "lemonchiffon": (255, 250, 205),
        "lightblue": (173, 216, 230),
        "lightcoral": (240, 128, 128),
        "lightcyan": (224, 255, 255),
        "lightgoldenrodyellow": (250, 250, 210),
        "lightgray": (211, 211, 211),
        "lightgreen": (144, 238, 144),
        "lightgrey": (211, 211, 211),
        "lightpink": (255, 182, 193),
        "lightsalmon": (255, 160, 122),
        "lightseagreen": (32, 178, 170),
        "lightskyblue": (135, 206, 250),
        "lightslategray": (119, 136, 153),
        "lightslategrey": (119, 136, 153),
        "lightsteelblue": (176, 196, 222),
        "lightyellow": (255, 255, 224),
        "lime": (0, 255, 0),
        "limegreen": (50, 205, 50),
        "linen": (250, 240, 230),
        "magenta": (255, 0, 255),
        "maroon": (128, 0, 0),
        "mediumaquamarine": (102, 205, 170),
        "mediumblue": (0, 0, 205),
        "mediumorchid": (186, 85, 211),
        "mediumpurple": (147, 112, 219),
        "mediumseagreen": (60, 179, 113),
        "mediumslateblue": (123, 104, 238),
        "mediumspringgreen": (0, 250, 154),
        "mediumturquoise": (72, 209, 204),
        "mediumvioletred": (199, 21, 133),
        "midnightblue": (25, 25, 112),
        "mintcream": (245, 255, 250),
        "mistyrose": (255, 228, 225),
        "moccasin": (255, 228, 181),
        "navajowhite": (255, 222, 173),
        "navy": (0, 0, 128),
        "oldlace": (253, 245, 230),
        "olive": (128, 128, 0),
        "olivedrab": (107, 142, 35),
        "orange": (255, 165, 0),
        "orangered": (255, 69, 0),
        "orchid": (218, 112, 214),
        "palegoldenrod": (238, 232, 170),
        "palegreen": (152, 251, 152),
        "paleturquoise": (175, 238, 238),
        "palevioletred": (219, 112, 147),
        "papayawhip": (255, 239, 213),
        "peachpuff": (255, 218, 185),
        "peru": (205, 133, 63),
        "pink": (255, 192, 203),
        "plum": (221, 160, 221),
        "powderblue": (176, 224, 230),
        "purple": (128, 0, 128),
        "rebeccapurple": (102, 51, 153),
        "red": (255, 0, 0),
        "rosybrown": (188, 143, 143),
        "royalblue": (65, 105, 225),
        "saddlebrown": (139, 69, 19),
        "salmon": (250, 128, 114),
        "sandybrown": (244, 164, 96),
        "seagreen": (46, 139, 87),
        "seashell": (255, 245, 238),
        "sienna": (160, 82, 45),
        "silver": (192, 192, 192),
        "skyblue": (135, 206, 235),
        "slateblue": (106, 90, 205),
        "slategray": (112, 128, 144),
        "slategrey": (112, 128, 144),
        "snow": (255, 250, 250),
        "springgreen": (0, 255, 127),
        "steelblue": (70, 130, 180),
        "tan": (210, 180, 140),
        "teal": (0, 128, 128),
        "thistle": (216, 191, 216),
        "tomato": (255, 99, 71),
        "turquoise": (64, 224, 208),
        "violet": (238, 130, 238),
        "wheat": (245, 222, 179),
        "white": (255, 255, 255),
        "whitesmoke": (245, 245, 245),
        "yellow": (255, 255, 0),
        "yellowgreen": (154, 205, 50),
    }

    @classmethod
    def foreground(cls, *, name: str) -> str:
        """Return an ANSI truecolor foreground sequence.

        Args:
            name: CSS color name, ``default``, or ``#RRGGBB``.

        Returns:
            ANSI foreground escape sequence.

        Raises:
            ValueError: If the color specification is unsupported.

        """
        if name.lower() == "default":
            return "\x1b[39m"
        red, green, blue = cls._rgb(name=name)
        return f"\x1b[38;2;{red};{green};{blue}m"

    @classmethod
    def background(cls, *, name: str) -> str:
        """Return an ANSI truecolor background sequence.

        Args:
            name: CSS color name, ``default``, or ``#RRGGBB``.

        Returns:
            ANSI background escape sequence.

        Raises:
            ValueError: If the color specification is unsupported.

        """
        if name.lower() == "default":
            return "\x1b[49m"
        red, green, blue = cls._rgb(name=name)
        return f"\x1b[48;2;{red};{green};{blue}m"

    @classmethod
    def text(cls, *, name: str, value: str, bold: bool = False) -> str:
        """Color terminal text.

        Args:
            name: CSS color name, ``default``, or ``#RRGGBB``.
            value: Text to color.
            bold: Whether to enable bold intensity.

        Returns:
            ANSI-colored text.

        Raises:
            ValueError: If the color specification is unsupported.

        """
        weight: str = "\x1b[1m" if bold else ""
        return f"{weight}{cls.foreground(name=name)}{value}\x1b[0m"

    @classmethod
    def hex(cls, *, name: str) -> str:
        """Resolve a CSS color name to a ``#rrggbb`` literal.

        Args:
            name: CSS color name, ``default``, or ``#RRGGBB``.

        Returns:
            The ``#rrggbb`` hex color string.

        """
        red, green, blue = cls._rgb(name=name)
        return f"#{red:02x}{green:02x}{blue:02x}"

    @classmethod
    def luminance(cls, *, name: str) -> int:
        """Resolve a CSS color name to a perceived grayscale byte.

        Args:
            name: CSS color name, ``default``, or ``#RRGGBB``.

        Returns:
            Luminance in the 0-255 range.

        """
        red, green, blue = cls._rgb(name=name)
        return round(number=red * 0.2126 + green * 0.7152 + blue * 0.0722)

    @classmethod
    def _rgb(cls, *, name: str) -> tuple[int, int, int]:
        """Resolve a CSS named or hexadecimal color to RGB.

        Args:
            name: CSS color name or ``#RRGGBB``.

        Returns:
            Red, green, and blue components.

        Raises:
            ValueError: If the color specification is unsupported.

        """
        normalized: str = name.lower()
        if normalized in cls.named:
            return cls.named[normalized]
        max_len: int = 7
        if (
            len(name) == max_len
            and name.startswith("#")
            and all(
                character in "0123456789abcdefABCDEF" for character in name[1:]
            )
        ):
            return (
                int(name[1:3], base=16),
                int(name[3:5], base=16),
                int(name[5:7], base=16),
            )
        msg: str = (
            f"unsupported terminal color: {name!r}; use a CSS color name, "
            "'default', or #RRGGBB"
        )
        raise ValueError(msg)


class ErrorCorrection(IntEnum):
    """QR error-correction levels.

    Attributes:
        low: Low redundancy.
        medium: Medium redundancy.
        quartile: Quartile redundancy.
        high: High redundancy.

    """

    low = 1
    medium = 0
    quartile = 3
    high = 2


@dataclass(frozen=True, slots=True, kw_only=True)
class BlockSpec:
    """Describe one Reed-Solomon block group.

    Attributes:
        count: Blocks in the group.
        total: Codewords per block.
        data: Data codewords per block.

    """

    count: int
    total: int
    data: int


@dataclass(frozen=True, slots=True, kw_only=True)
class RenderOptions:
    """Configure terminal QR rendering.

    Attributes:
        border: Quiet-zone width in QR modules.
        compact: Half-height cells via upper-half blocks.
        invert: Swap dark and light modules.
        ansi: Emit truecolor escape sequences.
        foreground: CSS color for dark modules.
        background: CSS color for the quiet zone.

    """

    border: int = 2
    compact: bool = True
    invert: bool = False
    ansi: bool = True
    foreground: str = "black"
    background: str = "white"


@dataclass(frozen=True, slots=True, kw_only=True)
class TerminalOptions:
    """Configure terminal QR rendering.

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


@dataclass(frozen=True)
class ExportOptions:
    """Configure QR file export.

    Attributes:
        border: Quiet-zone width in QR modules.
        invert: Swap dark and light modules.
        output_format: Default output format key.
        ratio: Terminal cell height/width compensation.

    """

    border: int = 2
    invert: bool = False
    output_format: str = "txt"
    ratio: float = 2.6


@final
class Tables:
    """Group QR capacity/block tables for versions 1 through 10.

    Attributes:
        blocks: ECC block structure per version and level.
        alignments: Alignment-pattern centers per version.

    """

    blocks: Final[dict[ErrorCorrection, tuple[tuple[BlockSpec, ...], ...]]] = {
        ErrorCorrection.low: (
            (BlockSpec(count=1, total=26, data=19),),
            (BlockSpec(count=1, total=44, data=34),),
            (BlockSpec(count=1, total=70, data=55),),
            (BlockSpec(count=1, total=100, data=80),),
            (BlockSpec(count=1, total=134, data=108),),
            (BlockSpec(count=2, total=86, data=68),),
            (BlockSpec(count=2, total=98, data=78),),
            (BlockSpec(count=2, total=121, data=97),),
            (
                BlockSpec(count=2, total=146, data=116),
                BlockSpec(count=1, total=147, data=117),
            ),
            (
                BlockSpec(count=2, total=86, data=68),
                BlockSpec(count=2, total=87, data=69),
            ),
            (BlockSpec(count=4, total=101, data=81),),
            (
                BlockSpec(count=2, total=116, data=92),
                BlockSpec(count=2, total=117, data=93),
            ),
            (BlockSpec(count=4, total=133, data=107),),
        ),
        ErrorCorrection.medium: (
            (BlockSpec(count=1, total=26, data=16),),
            (BlockSpec(count=1, total=44, data=28),),
            (BlockSpec(count=1, total=70, data=44),),
            (BlockSpec(count=2, total=50, data=32),),
            (BlockSpec(count=2, total=67, data=43),),
            (BlockSpec(count=4, total=43, data=27),),
            (BlockSpec(count=4, total=49, data=31),),
            (
                BlockSpec(count=2, total=60, data=38),
                BlockSpec(count=2, total=61, data=39),
            ),
            (
                BlockSpec(count=3, total=58, data=36),
                BlockSpec(count=2, total=59, data=37),
            ),
            (
                BlockSpec(count=4, total=69, data=43),
                BlockSpec(count=1, total=70, data=44),
            ),
            (
                BlockSpec(count=1, total=80, data=50),
                BlockSpec(count=4, total=81, data=51),
            ),
            (
                BlockSpec(count=6, total=58, data=36),
                BlockSpec(count=2, total=59, data=37),
            ),
            (
                BlockSpec(count=8, total=59, data=37),
                BlockSpec(count=1, total=60, data=38),
            ),
        ),
        ErrorCorrection.quartile: (
            (BlockSpec(count=1, total=26, data=13),),
            (BlockSpec(count=1, total=44, data=22),),
            (BlockSpec(count=2, total=35, data=17),),
            (BlockSpec(count=2, total=50, data=24),),
            (
                BlockSpec(count=2, total=33, data=15),
                BlockSpec(count=2, total=34, data=16),
            ),
            (BlockSpec(count=4, total=43, data=19),),
            (
                BlockSpec(count=2, total=32, data=14),
                BlockSpec(count=4, total=33, data=15),
            ),
            (
                BlockSpec(count=4, total=40, data=18),
                BlockSpec(count=2, total=41, data=19),
            ),
            (
                BlockSpec(count=4, total=36, data=16),
                BlockSpec(count=4, total=37, data=17),
            ),
            (
                BlockSpec(count=6, total=43, data=19),
                BlockSpec(count=2, total=44, data=20),
            ),
            (
                BlockSpec(count=4, total=50, data=22),
                BlockSpec(count=4, total=51, data=23),
            ),
            (
                BlockSpec(count=4, total=46, data=20),
                BlockSpec(count=6, total=47, data=21),
            ),
            (
                BlockSpec(count=8, total=44, data=20),
                BlockSpec(count=4, total=45, data=21),
            ),
        ),
        ErrorCorrection.high: (
            (BlockSpec(count=1, total=26, data=9),),
            (BlockSpec(count=1, total=44, data=16),),
            (BlockSpec(count=2, total=35, data=13),),
            (BlockSpec(count=4, total=25, data=9),),
            (
                BlockSpec(count=2, total=33, data=11),
                BlockSpec(count=2, total=34, data=12),
            ),
            (BlockSpec(count=4, total=43, data=15),),
            (
                BlockSpec(count=4, total=39, data=13),
                BlockSpec(count=1, total=40, data=14),
            ),
            (
                BlockSpec(count=4, total=40, data=14),
                BlockSpec(count=2, total=41, data=15),
            ),
            (
                BlockSpec(count=4, total=36, data=12),
                BlockSpec(count=4, total=37, data=13),
            ),
            (
                BlockSpec(count=6, total=43, data=15),
                BlockSpec(count=2, total=44, data=16),
            ),
            (
                BlockSpec(count=3, total=36, data=12),
                BlockSpec(count=8, total=37, data=13),
            ),
            (
                BlockSpec(count=7, total=42, data=14),
                BlockSpec(count=4, total=43, data=15),
            ),
            (
                BlockSpec(count=12, total=33, data=11),
                BlockSpec(count=4, total=34, data=12),
            ),
        ),
    }
    alignments: Final[tuple[tuple[int, ...], ...]] = (
        (),
        (6, 18),
        (6, 22),
        (6, 26),
        (6, 30),
        (6, 34),
        (6, 22, 38),
        (6, 24, 42),
        (6, 26, 46),
        (6, 28, 50),
        (6, 30, 54),
        (6, 32, 58),
        (6, 34, 62),
    )


@final
class Galois:
    """Perform QR Reed-Solomon arithmetic over GF(256).

    Attributes:
        exp: Exponentiation lookup table.
        log: Logarithm lookup table.
        initialized: Whether the tables were built.

    """

    exp: list[int] = [0] * 512
    log: list[int] = [0] * 256
    initialized: bool = False

    @classmethod
    def initialize(cls) -> None:
        """Initialize logarithm/exponent lookup tables.

        Fills the exponent and logarithm tables used by GF(256)
        multiplication; repeated calls are no-ops.

        """
        if cls.initialized:
            return
        value: int = 1
        for index in range(255):
            cls.exp[index] = value
            cls.log[value] = index
            value <<= 1
            if value & 0x100:
                value ^= Constants.gf_primitive
        for index in range(255, 512):
            cls.exp[index] = cls.exp[index - 255]
        cls.initialized = True

    @classmethod
    def multiply(cls, *, left: int, right: int) -> int:
        """Multiply two GF(256) values.

        Args:
            left: First multiplicand.
            right: Second multiplicand.

        Returns:
            Product inside the Galois field.

        """
        if left == 0 or right == 0:
            return 0
        cls.initialize()
        return cls.exp[cls.log[left] + cls.log[right]]

    @classmethod
    def generator(cls, *, degree: int) -> list[int]:
        """Build a Reed-Solomon generator polynomial.

        Args:
            degree: Number of error-correction codewords to support.

        Returns:
            Generator polynomial coefficients in GF(256).

        """
        polynomial: list[int] = [1]
        for index in range(degree):
            root: int = cls.exp[index] if cls.initialized else 0
            if not cls.initialized:
                cls.initialize()
                root = cls.exp[index]
            next_polynomial: list[int] = [0] * (len(polynomial) + 1)
            for position, coefficient in enumerate(iterable=polynomial):
                next_polynomial[position] ^= coefficient
                next_polynomial[position + 1] ^= cls.multiply(
                    left=coefficient,
                    right=root,
                )
            polynomial = next_polynomial
        return polynomial

    @classmethod
    def remainder(cls, *, data: list[int], degree: int) -> list[int]:
        """Return Reed-Solomon remainder bytes.

        Args:
            data: Data codewords to protect.
            degree: Number of error-correction codewords to produce.

        Returns:
            Error-correction remainder bytes for the data.

        """
        generator: list[int] = cls.generator(degree=degree)
        result: list[int] = [*data, *([0] * degree)]
        for index in range(len(data)):
            factor: int = result[index]
            if factor == 0:
                continue
            for offset, coefficient in enumerate(iterable=generator):
                result[index + offset] ^= cls.multiply(
                    left=coefficient,
                    right=factor,
                )
        return result[-degree:]


class BitBuffer:
    """Accumulate individual QR data bits."""

    def __init__(self) -> None:
        """Create an empty bit buffer.

        The buffer starts with no bits; appended values accumulate
        most-significant bit first.

        """
        self._bits: list[int] = []

    @property
    def length(self) -> int:
        """Return bit count.

        Returns:
            Number of bits accumulated so far.

        """
        return len(self._bits)

    @property
    def bits(self) -> tuple[int, ...]:
        """Return immutable bits.

        Returns:
            Accumulated bits as an immutable sequence.

        """
        return tuple(self._bits)

    def append(self, *, value: int, length: int) -> None:
        """Append the low ``length`` bits of an integer.

        Args:
            value: Integer whose low bits are appended.
            length: Number of low bits to append.

        """
        for shift in range(length - 1, -1, -1):
            self._bits.append((value >> shift) & 1)

    def append_bits(self, *, bits: tuple[int, ...]) -> None:
        """Append existing bits.

        Args:
            bits: Bits to append in order.

        """
        self._bits.extend(bits)

    def to_bytes(self) -> list[int]:
        """Pack bits into bytes.

        Returns:
            Accumulated bits grouped into whole bytes.

        Raises:
            ValueError: If the bit count is not byte aligned.

        """
        if self.length % 8:
            msg: str = "Bit buffer is not byte aligned."
            raise ValueError(msg)
        return [
            sum(
                self._bits[index + offset] << (7 - offset)
                for offset in range(8)
            )
            for index in range(0, self.length, 8)
        ]


class QrCode:
    """Generate a standards-compatible byte-mode QR matrix."""

    def __init__(
        self,
        *,
        data: bytes,
        error_correction: ErrorCorrection = ErrorCorrection.medium,
    ) -> None:
        """Encode data into a QR matrix.

        Chooses the smallest supported version that fits the payload,
        builds the codeword stream, and draws the masked matrix.

        Args:
            data: Byte payload to encode.
            error_correction: Error-correction level to apply.

        Raises:
            ValueError: If the data exceeds the supported capacity.

        """
        self._data: bytes = data
        self._error_correction: ErrorCorrection = error_correction
        self._version: int = self._choose_version()
        self._size: int = 17 + 4 * self._version
        self._modules: list[list[bool]] = []
        self._function: list[list[bool]] = []
        codewords: list[int] = self._make_codewords()
        self._build(codewords=codewords)

    @property
    def data(self) -> bytes:
        """Return the exact byte payload encoded into the QR matrix.

        Returns:
            Byte payload given at construction.

        """
        return self._data

    @property
    def version(self) -> int:
        """Return selected QR version.

        Returns:
            Smallest version number that fits the payload.

        """
        return self._version

    @property
    def size(self) -> int:
        """Return matrix side length.

        Returns:
            Width and height of the square module matrix.

        """
        return self._size

    @property
    def modules(self) -> tuple[tuple[bool, ...], ...]:
        """Return immutable QR modules.

        Returns:
            Module darkness values grouped by row.

        """
        return tuple(tuple(row) for row in self._modules)

    def render_terminal(self, *, options: RenderOptions) -> str:
        """Render the QR code in the terminal.

        ANSI mode paints terminal cell backgrounds, avoiding the visible
        seams that some fonts produce between adjacent block glyphs. Compact
        ANSI mode uses foreground/background colors with the upper-half block
        so each terminal row represents two QR module rows.

        Args:
            options: Rendering options such as quiet-zone width, compact
                two-row packing, inversion, ANSI mode, and module colors.

        Returns:
            Terminal-ready QR code text.

        Raises:
            ValueError: If the border is negative.

        """
        if options.border < 0:
            msg: str = "border must be non-negative."
            raise ValueError(msg)

        def module(*, x: int, y: int) -> bool:
            """Return whether a module is dark, honoring inversion.

            Args:
                x: Module column; outside the matrix counts as light.
                y: Module row; outside the matrix counts as light.

            Returns:
                Whether the module renders as dark.

            """
            if x < 0 or y < 0 or x >= self._size or y >= self._size:
                return False
            value: bool = self._modules[y][x]
            return not value if options.invert else value

        if not options.ansi:
            return self._render_blocks(
                module=module,
                border=options.border,
                compact=options.compact,
            )
        return self._render_ansi(
            module=module,
            border=options.border,
            compact=options.compact,
            foreground=options.foreground,
            background=options.background,
        )

    def render_svg(
        self,
        *,
        border: int = 2,
        invert: bool = False,
        foreground: str = "black",
        background: str = "white",
    ) -> str:
        """Render the QR code as a seamless SVG image.

        Args:
            border: Quiet-zone width in QR modules.
            invert: Swap dark and light modules.
            foreground: CSS color for dark modules.
            background: CSS color for the quiet zone.

        Returns:
            Standalone SVG document text.

        """
        cells: int = self._size + 2 * border
        dark: str = TerminalColor.hex(
            name=background if invert else foreground,
        )
        light: str = TerminalColor.hex(
            name=foreground if invert else background,
        )
        commands: str = " ".join(
            f"M{x + border} {y + border}h1v1h-1z"
            for y, row in enumerate(iterable=self._modules)
            for x, module_dark in enumerate(iterable=row)
            if module_dark
        )
        return "".join(
            (
                '<svg xmlns="http://www.w3.org/2000/svg" '
                f'viewBox="0 0 {cells} {cells}">',
                f'<rect width="{cells}" height="{cells}" fill="{light}"/>',
                f'<path fill="{dark}" d="{commands}"/>',
                "</svg>\n",
            ),
        )

    def render_png(
        self,
        *,
        border: int = 2,
        invert: bool = False,
        foreground: str = "black",
        background: str = "white",
    ) -> bytes:
        """Render the QR code as a seamless grayscale PNG image.

        Args:
            border: Quiet-zone width in QR modules.
            invert: Swap dark and light modules.
            foreground: CSS color for dark modules.
            background: CSS color for the quiet zone.

        Returns:
            Complete PNG file contents.

        """
        scale: int = Constants.export_scale
        cells: int = self._size + 2 * border
        dark_pixel: int = TerminalColor.luminance(
            name=background if invert else foreground,
        )
        light_pixel: int = TerminalColor.luminance(
            name=foreground if invert else background,
        )
        pixels: list[bytearray] = [
            bytearray([light_pixel]) * (cells * scale)
            for _ in range(cells * scale)
        ]
        for module_y, row in enumerate(iterable=self._modules):
            for module_x, module_dark in enumerate(iterable=row):
                if not module_dark:
                    continue
                pixel_x: int = (module_x + border) * scale
                pixel_y: int = (module_y + border) * scale
                for offset_y in range(scale):
                    pixels[pixel_y + offset_y][pixel_x : pixel_x + scale] = (
                        bytes([dark_pixel]) * scale
                    )
        signature: bytes = b"\x89PNG\r\n\x1a\n"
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
            signature
            + self._png_chunk(tag=b"IHDR", data=header)
            + self._png_chunk(tag=b"IDAT", data=compress(raw))
            + self._png_chunk(tag=b"IEND", data=b"")
        )

    @staticmethod
    def _png_chunk(*, tag: bytes, data: bytes) -> bytes:
        """Pack one PNG chunk with its length and CRC.

        Args:
            tag: Four-byte chunk type identifier.
            data: Chunk payload bytes.

        Returns:
            Serialized PNG chunk.

        """
        crc: int = crc32(tag + data) & 0xFFFFFFFF
        length: bytes = pack(">I", len(data))
        return length + tag + data + pack(">I", crc)

    @staticmethod
    def _count_bits(*, version: int) -> int:
        """Return the character-count indicator width for a version.

        Args:
            version: QR version being encoded.

        Returns:
            Number of bits in the byte-mode count indicator.

        """
        if version < Constants.wide_count_min_version:
            return 8
        return 16

    @staticmethod
    def _mask(*, mask: int, x: int, y: int) -> bool:
        """Evaluate a mask formula at one module position.

        Args:
            mask: Mask pattern index to evaluate.
            x: Module column.
            y: Module row.

        Returns:
            Whether the mask inverts the module.

        """
        formulas: tuple[bool, ...] = (
            (x + y) % 2 == 0,
            y % 2 == 0,
            x % 3 == 0,
            (x + y) % 3 == 0,
            (x // 3 + y // 2) % 2 == 0,
            x * y % 2 + x * y % 3 == 0,
            (x * y % 2 + x * y % 3) % 2 == 0,
            ((x + y) % 2 + x * y % 3) % 2 == 0,
        )
        return formulas[mask]

    @staticmethod
    def _run_penalty(*, line: list[bool]) -> int:
        """Score one row or column for same-color runs.

        Args:
            line: Ordered module colors to evaluate.

        Returns:
            Penalty contributed by this line.

        """
        penalty: int = 0
        run_color: bool = line[0]
        run_length: int = 1
        for color in line[1:]:
            if color == run_color:
                run_length += 1
                if run_length == Constants.penalty_run_threshold:
                    penalty += 3
                elif run_length > Constants.penalty_run_threshold:
                    penalty += 1
            else:
                run_color = color
                run_length = 1
        return penalty

    @staticmethod
    def _finder_like_penalty(*, line: list[bool]) -> int:
        """Score one row or column for finder-like patterns.

        Args:
            line: Ordered module colors to evaluate.

        Returns:
            Penalty contributed by this line.

        """
        penalty: int = 0
        pattern: tuple[bool, ...] = Constants.finder_like_pattern
        width: int = len(pattern)
        for index in range(len(line) - width + 1):
            if tuple(line[index : index + width]) != pattern:
                continue
            tail_start: int = index + width
            tail_end: int = tail_start + Constants.finder_quiet_run
            before: bool = index >= Constants.finder_quiet_run and not any(
                line[index - Constants.finder_quiet_run : index],
            )
            after: bool = tail_end <= len(line) and not any(
                line[tail_start:tail_end],
            )
            if before or after:
                penalty += 40
        return penalty

    def _render_ansi(
        self,
        *,
        module: Callable[..., bool],
        border: int,
        compact: bool,
        foreground: str,
        background: str,
    ) -> str:
        """Render using ANSI-painted terminal cells.

        Args:
            module: Callable returning whether a QR module is dark.
            border: Quiet-zone width in QR modules.
            compact: Render two QR module rows per terminal row.
            foreground: ANSI color name for dark QR modules.
            background: ANSI color name for light QR modules.

        Returns:
            ANSI terminal rendering.

        """
        dark_fg: str = TerminalColor.foreground(name=foreground)
        light_fg: str = TerminalColor.foreground(name=background)
        dark_bg: str = TerminalColor.background(name=foreground)
        light_bg: str = TerminalColor.background(name=background)
        reset: str = "\x1b[0m"
        x_start: int = -border
        x_end: int = self._size + border
        y_start: int = -border
        y_end: int = self._size + border
        if not compact:
            lines: list[str] = []
            for y in range(y_start, y_end):
                parts: list[str] = []
                previous: bool | None = None
                for x in range(x_start, x_end):
                    dark: bool = module(x=x, y=y)
                    if dark != previous:
                        parts.append(dark_bg if dark else light_bg)
                        previous = dark
                    parts.append("  ")
                parts.append(reset)
                lines.append("".join(parts))
            return "\n".join(lines)
        lines = []
        y: int = y_start
        while y < y_end:
            parts = []
            for x in range(x_start, x_end):
                top: bool = module(x=x, y=y)
                bottom: bool = module(x=x, y=y + 1) if y + 1 < y_end else False
                foreground = light_fg if not top else dark_fg
                background = dark_bg if bottom else light_bg
                parts.extend((foreground, background, "▀"))
            parts.append(reset)
            lines.append("".join(parts))
            y += 2
        return "\n".join(lines)

    def _render_blocks(
        self,
        *,
        module: Callable[..., bool],
        border: int,
        compact: bool,
    ) -> str:
        """Render using block glyphs only, without ANSI colors.

        Args:
            module: Callable returning whether a QR module is dark.
            border: Quiet-zone width in QR modules.
            compact: Render two QR module rows per terminal row.

        Returns:
            Block-glyph terminal rendering.

        """
        x_start: int = -border
        x_end: int = self._size + border
        y_start: int = -border
        y_end: int = self._size + border
        if not compact:
            return "\n".join(
                "".join(
                    "██" if module(x=x, y=y) else "  "
                    for x in range(x_start, x_end)
                )
                for y in range(y_start, y_end)
            )
        lines: list[str] = []
        y: int = y_start
        while y < y_end:
            characters: list[str] = []
            for x in range(x_start, x_end):
                top: bool = module(x=x, y=y)
                bottom: bool = module(x=x, y=y + 1) if y + 1 < y_end else False
                if top and bottom:
                    character: str = "█"
                elif top:
                    character = "▀"
                elif bottom:
                    character = "▄"
                else:
                    character = " "
                characters.append(character)
            lines.append("".join(characters))
            y += 2
        return "\n".join(lines)

    def _choose_version(self) -> int:
        """Pick the smallest QR version that fits the payload.

        Returns:
            Selected QR version number.

        Raises:
            ValueError: If the data exceeds the supported capacity.

        """
        for version in range(Constants.min_version, Constants.max_version + 1):
            capacity: int = self._data_capacity(version=version)
            required: int = (
                4 + self._count_bits(version=version) + len(self._data) * 8
            )
            if required <= capacity * 8:
                return version
        msg: str = (
            "Input is too long for this dependency-free encoder "
            f"(maximum supported QR version: {Constants.max_version})."
        )
        raise ValueError(msg)

    def _data_capacity(self, *, version: int) -> int:
        """Return the data codeword capacity of a version.

        Args:
            version: QR version to measure.

        Returns:
            Number of data codewords available at this error-correction
            level.

        """
        return sum(
            spec.count * spec.data
            for spec in Tables.blocks[self._error_correction][version - 1]
        )

    def _make_codewords(self) -> list[int]:
        """Build the final interleaved codeword stream.

        Returns:
            Data and error-correction codewords ready for placement.

        """
        data_bytes: list[int] = self._data_bytes()
        return self._interleave(data_bytes=data_bytes)

    def _data_bytes(self) -> list[int]:
        """Build the padded data codeword sequence.

        Returns:
            Mode indicator, count, payload, terminator, and pad bytes.

        """
        data_capacity: int = self._data_capacity(version=self._version)
        buffer: BitBuffer = BitBuffer()
        buffer.append(value=0b0100, length=4)
        buffer.append(
            value=len(self._data),
            length=self._count_bits(version=self._version),
        )
        for value in self._data:
            buffer.append(value=value, length=8)
        capacity_bits: int = data_capacity * 8
        buffer.append(value=0, length=min(4, capacity_bits - buffer.length))
        while buffer.length % 8:
            buffer.append(value=0, length=1)
        data_bytes: list[int] = buffer.to_bytes()
        pad_index: int = 0
        while len(data_bytes) < data_capacity:
            data_bytes.append(Constants.pad_bytes[pad_index % 2])
            pad_index += 1
        return data_bytes

    def _interleave(self, *, data_bytes: list[int]) -> list[int]:
        """Split data into blocks, attach ECC, and interleave.

        Args:
            data_bytes: Padded data codewords to distribute.

        Returns:
            Interleaved data and error-correction codewords.

        """
        data_blocks: list[list[int]] = []
        ecc_blocks: list[list[int]] = []
        cursor: int = 0
        specs: tuple[BlockSpec, ...] = Tables.blocks[self._error_correction][
            self._version - 1
        ]
        for spec in specs:
            for _ in range(spec.count):
                block: list[int] = data_bytes[cursor : cursor + spec.data]
                cursor += spec.data
                data_blocks.append(block)
                ecc_blocks.append(
                    Galois.remainder(
                        data=block,
                        degree=spec.total - spec.data,
                    ),
                )
        result: list[int] = []
        max_data: int = max(len(block) for block in data_blocks)
        for index in range(max_data):
            result.extend(
                block[index] for block in data_blocks if index < len(block)
            )
        max_ecc: int = max(len(block) for block in ecc_blocks)
        for index in range(max_ecc):
            result.extend(
                block[index] for block in ecc_blocks if index < len(block)
            )
        return result

    def _build(self, *, codewords: list[int]) -> None:
        """Draw every mask candidate and keep the best matrix.

        Args:
            codewords: Interleaved data and ECC codewords to place.

        Raises:
            RuntimeError: If no mask candidate was evaluated.

        """
        best_modules: list[list[bool]] | None = None
        best_penalty: int | None = None
        for mask in range(8):
            self._modules = [[False] * self._size for _ in range(self._size)]
            self._function = [[False] * self._size for _ in range(self._size)]
            self._draw_function_patterns(mask=mask)
            self._draw_codewords(codewords=codewords, mask=mask)
            penalty: int = self._penalty()
            if best_penalty is None or penalty < best_penalty:
                best_penalty = penalty
                best_modules = [row[:] for row in self._modules]
        if best_modules is None:
            msg: str = "Unable to select QR mask."
            raise RuntimeError(msg)
        self._modules = best_modules

    def _set_function(self, *, x: int, y: int, dark: bool) -> None:
        """Mark a module as a fixed function-pattern cell.

        Args:
            x: Module column to set.
            y: Module row to set.
            dark: Whether the module is dark.

        """
        if 0 <= x < self._size and 0 <= y < self._size:
            self._modules[y][x] = dark
            self._function[y][x] = True

    def _draw_function_patterns(self, *, mask: int) -> None:
        """Draw timing, finder, alignment, and metadata patterns.

        Args:
            mask: Mask pattern index encoded into the format bits.

        """
        for index in range(self._size):
            self._set_function(x=6, y=index, dark=index % 2 == 0)
            self._set_function(x=index, y=6, dark=index % 2 == 0)
        self._draw_finder(center_x=3, center_y=3)
        self._draw_finder(center_x=self._size - 4, center_y=3)
        self._draw_finder(center_x=3, center_y=self._size - 4)
        positions: tuple[int, ...] = Tables.alignments[self._version - 1]
        for center_y in positions:
            for center_x in positions:
                if self._function[center_y][center_x]:
                    continue
                self._draw_alignment(center_x=center_x, center_y=center_y)
        self._draw_format_bits(mask=mask)
        if self._version >= Constants.version_info_min_version:
            self._draw_version_bits()

    def _draw_finder(self, *, center_x: int, center_y: int) -> None:
        """Draw one finder pattern with its separator ring.

        Args:
            center_x: Column of the finder pattern's center.
            center_y: Row of the finder pattern's center.

        """
        for delta_y in range(-4, 5):
            for delta_x in range(-4, 5):
                distance: int = max(abs(delta_x), abs(delta_y))
                self._set_function(
                    x=center_x + delta_x,
                    y=center_y + delta_y,
                    dark=distance not in {2, 4},
                )

    def _draw_alignment(self, *, center_x: int, center_y: int) -> None:
        """Draw one alignment pattern centered on a module.

        Args:
            center_x: Column of the alignment pattern's center.
            center_y: Row of the alignment pattern's center.

        """
        for delta_y in range(-2, 3):
            for delta_x in range(-2, 3):
                self._set_function(
                    x=center_x + delta_x,
                    y=center_y + delta_y,
                    dark=max(abs(delta_x), abs(delta_y)) != 1,
                )

    def _draw_format_bits(self, *, mask: int) -> None:
        """Draw the two copies of the masked format information.

        Args:
            mask: Mask pattern index encoded into the format bits.

        """
        data: int = (int(self._error_correction) << 3) | mask
        remainder: int = data << 10
        for shift in range(14, 9, -1):
            if (remainder >> shift) & 1:
                remainder ^= Constants.format_generator << (shift - 10)
        bits: int = ((data << 10) | remainder) ^ Constants.format_mask
        for index in range(6):
            self._set_function(x=8, y=index, dark=((bits >> index) & 1) != 0)
        self._set_function(x=8, y=7, dark=((bits >> 6) & 1) != 0)
        self._set_function(x=8, y=8, dark=((bits >> 7) & 1) != 0)
        self._set_function(x=7, y=8, dark=((bits >> 8) & 1) != 0)
        for index in range(9, 15):
            self._set_function(
                x=14 - index,
                y=8,
                dark=((bits >> index) & 1) != 0,
            )
        for index in range(8):
            self._set_function(
                x=self._size - 1 - index,
                y=8,
                dark=((bits >> index) & 1) != 0,
            )
        for index in range(8, 15):
            self._set_function(
                x=8,
                y=self._size - 15 + index,
                dark=((bits >> index) & 1) != 0,
            )
        self._set_function(x=8, y=self._size - 8, dark=True)

    def _draw_version_bits(self) -> None:
        """Draw the two copies of the version information.

        Only versions seven and above carry version information.

        """
        remainder: int = self._version << 12
        for shift in range(17, 11, -1):
            if (remainder >> shift) & 1:
                remainder ^= Constants.version_generator << (shift - 12)
        bits: int = (self._version << 12) | remainder
        for index in range(18):
            dark: bool = ((bits >> index) & 1) != 0
            x: int = self._size - 11 + index % 3
            y: int = index // 3
            self._set_function(x=x, y=y, dark=dark)
            self._set_function(x=y, y=x, dark=dark)

    def _draw_codewords(self, *, codewords: list[int], mask: int) -> None:
        """Place codeword bits in the zigzag data region.

        Args:
            codewords: Interleaved data and ECC codewords to place.
            mask: Mask pattern index applied to data modules.

        """
        bits: tuple[int, ...] = tuple(
            (value >> shift) & 1
            for value in codewords
            for shift in range(7, -1, -1)
        )
        bit_index: int = 0
        right: int = self._size - 1
        upward: bool = True
        while right >= 1:
            if right == Constants.timing_column:
                right -= 1
            rows: range = (
                range(self._size - 1, -1, -1) if upward else range(self._size)
            )
            for y in rows:
                for x in (right, right - 1):
                    if self._function[y][x]:
                        continue
                    bit: bool = (
                        bool(bits[bit_index])
                        if bit_index < len(bits)
                        else False
                    )
                    if self._mask(mask=mask, x=x, y=y):
                        bit = not bit
                    self._modules[y][x] = bit
                    bit_index += 1
            upward = not upward
            right -= 2

    def _penalty(self) -> int:
        """Score the current matrix against all penalty rules.

        Returns:
            Total penalty score; lower is better.

        """
        return (
            self._penalty_runs()
            + self._penalty_squares()
            + self._penalty_finder_like()
            + self._penalty_balance()
        )

    def _columns(self) -> list[list[bool]]:
        """Return the matrix transposed into columns.

        Returns:
            Module values grouped by column instead of row.

        """
        return [
            [self._modules[y][x] for y in range(self._size)]
            for x in range(self._size)
        ]

    def _penalty_runs(self) -> int:
        """Score same-color runs of five or more modules.

        Returns:
            Penalty from long runs across rows and columns.

        """
        penalty: int = sum(
            self._run_penalty(line=row) for row in self._modules
        )
        penalty += sum(
            self._run_penalty(line=column) for column in self._columns()
        )
        return penalty

    def _penalty_squares(self) -> int:
        """Score same-color 2x2 module blocks.

        Returns:
            Penalty from every same-color square in the matrix.

        """
        penalty: int = 0
        for y in range(self._size - 1):
            for x in range(self._size - 1):
                color: bool = self._modules[y][x]
                if (
                    self._modules[y][x + 1] == color
                    and self._modules[y + 1][x] == color
                    and self._modules[y + 1][x + 1] == color
                ):
                    penalty += 3
        return penalty

    def _penalty_finder_like(self) -> int:
        """Score finder-like patterns flanked by a quiet run.

        Returns:
            Penalty from finder-like rows and columns.

        """
        penalty: int = sum(
            self._finder_like_penalty(line=row) for row in self._modules
        )
        penalty += sum(
            self._finder_like_penalty(line=column)
            for column in self._columns()
        )
        return penalty

    def _penalty_balance(self) -> int:
        """Score deviation from an even dark/light balance.

        Returns:
            Penalty proportional to the dark-module imbalance.

        """
        dark_count: int = sum(
            1 for row in self._modules for module in row if module
        )
        total: int = self._size * self._size
        return abs(dark_count * 20 - total * 10) // total * 10
