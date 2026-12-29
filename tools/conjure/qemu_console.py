"""Drive a QEMU guest's keyboard, pointer and screen through QMP.

Installers that cannot be automated by answer files, such as the macOS
installer, are driven the way a person would: look at the screen, press keys,
click. This module wraps the three QMP commands that do that: ``send-key``,
``input-send-event`` (absolute pointer position and buttons) and
``screendump``. Absolute events need an absolute pointing device in the guest,
such as ``usb-tablet``.
"""

from __future__ import annotations

from time import sleep
from typing import TYPE_CHECKING, Final, Protocol, final

from tools.conjure.errors import QemuRunnerError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from tools.conjure.qemu_snapshot import JsonValue


class ConsoleError(QemuRunnerError):
    """Raised when text or coordinates cannot be sent to the guest."""


class CommandChannel(Protocol):
    """Run QMP commands; satisfied by ``QmpClient``."""

    def execute(
        self,
        *,
        command: str,
        arguments: Mapping[str, JsonValue] | None = None,
    ) -> JsonValue:
        """Run one QMP command.

        Args:
            command: QMP command name.
            arguments: Command arguments, if any.

        Returns:
            The command's ``return`` value.

        """
        ...


@final
class Constants:
    """Fixed values of the QMP input protocol.

    Attributes:
        abs_max: Largest absolute pointer coordinate QEMU accepts.
        hold_ms: How long each key is held down.
        letters: Lower-case letters, each its own key code.
        digits: Digits, each its own key code.
        plain: Punctuation typed without Shift, mapped to key codes.
        shifted: Characters typed with Shift, mapped to their base key code.

    """

    abs_max: Final[int] = 0x7FFF
    hold_ms: Final[int] = 80
    letters: Final[str] = "abcdefghijklmnopqrstuvwxyz"
    digits: Final[str] = "0123456789"
    plain: Final[dict[str, str]] = {
        " ": "spc",
        "\n": "ret",
        "\t": "tab",
        "-": "minus",
        "=": "equal",
        "[": "bracket_left",
        "]": "bracket_right",
        "\\": "backslash",
        ";": "semicolon",
        "'": "apostrophe",
        "`": "grave_accent",
        ",": "comma",
        ".": "dot",
        "/": "slash",
    }
    shifted: Final[dict[str, str]] = {
        "!": "1",
        "@": "2",
        "#": "3",
        "$": "4",
        "%": "5",
        "^": "6",
        "&": "7",
        "*": "8",
        "(": "9",
        ")": "0",
        "_": "minus",
        "+": "equal",
        "{": "bracket_left",
        "}": "bracket_right",
        "|": "backslash",
        ":": "semicolon",
        '"': "apostrophe",
        "~": "grave_accent",
        "<": "comma",
        ">": "dot",
        "?": "slash",
    }


class GuestConsole:
    """Send input to a guest and capture its screen.

    The console does not own the QMP connection; whoever opened the channel
    closes it.
    """

    def __init__(
        self,
        *,
        channel: CommandChannel,
        width: int,
        height: int,
        pause: Callable[[float], None] = sleep,
    ) -> None:
        """Create a console for one guest display.

        Args:
            channel: Open QMP command channel.
            width: Guest display width in pixels.
            height: Guest display height in pixels.
            pause: Sleep function, injectable so tests do not wait.

        Raises:
            ConsoleError: When the display size is not positive.

        """
        if width <= 0 or height <= 0:
            msg: str = "The guest display size must be positive"
            raise ConsoleError(msg)
        self._channel: Final[CommandChannel] = channel
        self._width: Final[int] = width
        self._height: Final[int] = height
        self._pause: Final[Callable[[float], None]] = pause

    def screenshot(self, *, path: Path) -> None:
        """Save the current screen as a PNG file.

        Args:
            path: Destination file.

        """
        _ = self._channel.execute(
            command="screendump",
            arguments={"filename": str(object=path), "format": "png"},
        )

    def press(self, *, keys: tuple[str, ...]) -> None:
        """Press keys together as one chord, then release them.

        Args:
            keys: QEMU key codes such as ``("ctrl", "f2")`` or ``("ret",)``.

        """
        _ = self._channel.execute(
            command="send-key",
            arguments={
                "keys": [{"type": "qcode", "data": key} for key in keys],
                "hold-time": Constants.hold_ms,
            },
        )
        self._pause(Constants.hold_ms / 1000)

    def type_text(self, *, text: str) -> None:
        """Type text one character at a time.

        Args:
            text: Characters to type; a newline presses Return.

        Raises:
            ConsoleError: When a character has no key mapping. Nothing is sent
                for the text in that case.

        """
        strokes: list[tuple[str, ...]] = [
            self._stroke(character=character) for character in text
        ]
        for stroke in strokes:
            self.press(keys=stroke)

    def click(self, *, x: int, y: int) -> None:
        """Move the absolute pointer to a screen position and click.

        Args:
            x: Horizontal pixel, counted from the left.
            y: Vertical pixel, counted from the top.

        Raises:
            ConsoleError: When the position lies outside the display.

        """
        if not (0 <= x < self._width and 0 <= y < self._height):
            msg: str = (
                f"Position ({x}, {y}) is outside the "
                f"{self._width}x{self._height} display"
            )
            raise ConsoleError(msg)
        self._send_events(
            events=[
                self._axis(axis="x", pixel=x, size=self._width),
                self._axis(axis="y", pixel=y, size=self._height),
            ],
        )
        self._pause(0.2)
        for down in (True, False):
            self._send_events(
                events=[
                    {"type": "btn", "data": {"down": down, "button": "left"}},
                ],
            )
            self._pause(0.1)

    @staticmethod
    def _axis(*, axis: str, pixel: int, size: int) -> JsonValue:
        """Build one absolute-axis event.

        Args:
            axis: ``x`` or ``y``.
            pixel: Pixel position on that axis.
            size: Display extent on that axis, in pixels.

        Returns:
            The QMP event placing the pointer on that axis.

        """
        return {
            "type": "abs",
            "data": {
                "axis": axis,
                "value": pixel * Constants.abs_max // (size - 1)
                if size > 1
                else 0,
            },
        }

    @staticmethod
    def _stroke(*, character: str) -> tuple[str, ...]:
        """Map one character to the keys that type it.

        Args:
            character: Character to type.

        Returns:
            Key codes, with ``shift`` first when the character needs it.

        Raises:
            ConsoleError: When no key produces the character.

        """
        if character in Constants.letters or character in Constants.digits:
            return (character,)
        if character.isascii() and character.isupper():
            return ("shift", character.lower())
        if character in Constants.plain:
            return (Constants.plain[character],)
        if character in Constants.shifted:
            return ("shift", Constants.shifted[character])
        msg: str = f"No key types the character {character!r}"
        raise ConsoleError(msg)

    def _send_events(self, *, events: list[JsonValue]) -> None:
        """Deliver input events to the guest.

        Args:
            events: QMP input events.

        """
        _ = self._channel.execute(
            command="input-send-event",
            arguments={"events": events},
        )
