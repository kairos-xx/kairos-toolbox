"""Tests for driving a guest's keyboard, pointer and screen over QMP."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tools.conjure.qemu_console import ConsoleError, Constants, GuestConsole

from .helpers import check, expect

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from tools.conjure.qemu_snapshot import JsonValue


class RecordingChannel:
    """Record every QMP command instead of sending it.

    Attributes:
        calls: Commands in the order they were issued.

    """

    def __init__(self) -> None:
        """Start with no recorded commands."""
        self.calls: list[tuple[str, Mapping[str, JsonValue]]] = []

    def execute(
        self,
        *,
        command: str,
        arguments: Mapping[str, JsonValue] | None = None,
    ) -> JsonValue:
        """Record one command.

        Args:
            command: QMP command name.
            arguments: Command arguments, if any.

        Returns:
            Always ``None``.

        """
        self.calls.append((command, arguments or {}))
        return None


def _console(
    *,
    channel: RecordingChannel,
    pauses: list[float] | None = None,
) -> GuestConsole:
    """Create a console over a recording channel.

    Args:
        channel: Channel that records commands.
        pauses: Optional capture of the requested pauses.

    Returns:
        A 1280x800 console that never really sleeps.

    """
    sink: list[float] = [] if pauses is None else pauses
    return GuestConsole(
        channel=channel,
        width=1280,
        height=800,
        pause=sink.append,
    )


def _keys(*, call: tuple[str, Mapping[str, JsonValue]]) -> list[str]:
    """Extract the key codes from one recorded ``send-key`` command.

    Args:
        call: Recorded command.

    Returns:
        The key codes in the order they were pressed.

    """
    keys: JsonValue = call[1]["keys"]
    check(condition=isinstance(keys, list), reason="keys must be a list")
    return [
        str(object=key["data"])
        for key in (keys if isinstance(keys, list) else [])
        if isinstance(key, dict)
    ]


def test_screenshot_asks_qemu_for_a_png(tmp_path: Path) -> None:
    """The screen is saved through ``screendump`` as PNG.

    Args:
        tmp_path: Isolated workspace.

    """
    channel: RecordingChannel = RecordingChannel()
    _console(channel=channel).screenshot(path=tmp_path / "screen.png")
    expect(
        actual=channel.calls,
        expected=[
            (
                "screendump",
                {
                    "filename": str(object=tmp_path / "screen.png"),
                    "format": "png",
                },
            ),
        ],
    )


def test_chords_press_all_keys_in_one_command() -> None:
    """A chord is one ``send-key`` so the keys are held together."""
    channel: RecordingChannel = RecordingChannel()
    _console(channel=channel).press(keys=("ctrl", "f2"))
    expect(actual=len(channel.calls), expected=1)
    expect(actual=channel.calls[0][0], expected="send-key")
    expect(actual=_keys(call=channel.calls[0]), expected=["ctrl", "f2"])
    expect(actual=channel.calls[0][1]["hold-time"], expected=Constants.hold_ms)


@pytest.mark.parametrize(
    argnames=("text", "strokes"),
    argvalues=[
        ("ab", [["a"], ["b"]]),
        ("A", [["shift", "a"]]),
        ("7", [["7"]]),
        (" ", [["spc"]]),
        ("\n", [["ret"]]),
        ("/", [["slash"]]),
        ("?", [["shift", "slash"]]),
        ("_", [["shift", "minus"]]),
        ("|", [["shift", "backslash"]]),
        ('"', [["shift", "apostrophe"]]),
        ("$", [["shift", "4"]]),
    ],
)
def test_text_is_typed_with_the_right_keys(
    text: str,
    strokes: list[list[str]],
) -> None:
    """Letters, digits and punctuation map to key codes with Shift as needed.

    Args:
        text: Text to type.
        strokes: Expected key chords, in order.

    """
    channel: RecordingChannel = RecordingChannel()
    _console(channel=channel).type_text(text=text)
    expect(
        actual=[_keys(call=call) for call in channel.calls],
        expected=strokes,
    )


def test_untypeable_text_sends_nothing() -> None:
    """A character without a key fails before any keystroke is sent."""
    channel: RecordingChannel = RecordingChannel()
    with pytest.raises(expected_exception=ConsoleError, match="'é'"):
        _console(channel=channel).type_text(text="abé")
    expect(actual=channel.calls, expected=[])


def test_every_ascii_printable_character_can_be_typed() -> None:
    """Shell commands only use ASCII, and every printable character maps."""
    channel: RecordingChannel = RecordingChannel()
    console: GuestConsole = _console(channel=channel)
    printable: str = "".join(chr(code) for code in range(32, 127))
    console.type_text(text=printable)
    expect(actual=len(channel.calls), expected=len(printable))


def test_click_places_the_pointer_then_presses_and_releases() -> None:
    """A click is absolute position, button down, button up, in that order."""
    channel: RecordingChannel = RecordingChannel()
    _console(channel=channel).click(x=0, y=799)
    commands: list[str] = [command for command, _ in channel.calls]
    expect(actual=commands, expected=["input-send-event"] * 3)
    position: JsonValue = channel.calls[0][1]["events"]
    expect(
        actual=position,
        expected=[
            {"type": "abs", "data": {"axis": "x", "value": 0}},
            {"type": "abs", "data": {"axis": "y", "value": Constants.abs_max}},
        ],
    )
    expect(
        actual=channel.calls[1][1]["events"],
        expected=[{"type": "btn", "data": {"down": True, "button": "left"}}],
    )
    expect(
        actual=channel.calls[2][1]["events"],
        expected=[{"type": "btn", "data": {"down": False, "button": "left"}}],
    )


def test_click_scales_pixels_to_the_absolute_range() -> None:
    """The far corner maps to the largest absolute coordinate."""
    channel: RecordingChannel = RecordingChannel()
    _console(channel=channel).click(x=1279, y=0)
    events: JsonValue = channel.calls[0][1]["events"]
    expect(
        actual=events,
        expected=[
            {"type": "abs", "data": {"axis": "x", "value": Constants.abs_max}},
            {"type": "abs", "data": {"axis": "y", "value": 0}},
        ],
    )


@pytest.mark.parametrize(
    argnames=("x", "y"),
    argvalues=[(-1, 0), (0, -1), (1280, 0), (0, 800)],
)
def test_clicks_outside_the_display_are_rejected(x: int, y: int) -> None:
    """Off-screen coordinates fail instead of being clamped silently.

    Args:
        x: Horizontal pixel.
        y: Vertical pixel.

    """
    channel: RecordingChannel = RecordingChannel()
    with pytest.raises(expected_exception=ConsoleError, match="outside"):
        _console(channel=channel).click(x=x, y=y)
    expect(actual=channel.calls, expected=[])


def test_the_pause_is_injected_not_slept() -> None:
    """Settling delays go through the injected pause function."""
    channel: RecordingChannel = RecordingChannel()
    pauses: list[float] = []
    _console(channel=channel, pauses=pauses).click(x=10, y=10)
    check(condition=bool(pauses), reason="no pauses were requested")
    check(
        condition=all(pause > 0 for pause in pauses),
        reason="a pause was not a positive duration",
    )


@pytest.mark.parametrize(
    argnames=("width", "height"),
    argvalues=[(0, 1), (1, 0)],
)
def test_a_display_needs_a_positive_size(width: int, height: int) -> None:
    """Zero-sized displays are rejected at construction.

    Args:
        width: Display width.
        height: Display height.

    """
    with pytest.raises(expected_exception=ConsoleError, match="positive"):
        _ = GuestConsole(
            channel=RecordingChannel(),
            width=width,
            height=height,
        )
