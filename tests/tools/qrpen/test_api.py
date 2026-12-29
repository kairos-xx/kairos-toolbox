# Copyright (c) 2026 Project contributors.
"""Tests for the qrpen public API."""

from __future__ import annotations

from struct import unpack
from typing import TYPE_CHECKING, Final, final

import pytest
from qrpen import (
    ExportOptions,
    OutputFormat,
    QrApi,
    QrCapacityError,
    QrConfigurationError,
    QrEncodingError,
    QrRequest,
    SizeUnit,
    TerminalOptions,
)

from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from qrpen.config import QrpenConfig, QrpenValue
    from qrpen.engine import QrCode
    from qrpen.models import QrArtifact, QrSize


@final
class Constants:
    """Group module-level constants.

    Attributes:
        min_distinct_sizes: Grouped module constant.

    """

    min_distinct_sizes: Final[int] = 2


@pytest.mark.parametrize(
    ("fmt", "unit"),
    [
        (OutputFormat.txt, SizeUnit.characters),
        (OutputFormat.md, SizeUnit.characters),
        (OutputFormat.hook, SizeUnit.characters),
        (OutputFormat.png, SizeUnit.pixels),
        (OutputFormat.svg, SizeUnit.viewport),
    ],
)
def test_all_formats(fmt: OutputFormat, unit: SizeUnit) -> None:
    """Every output format produces an artifact with its size unit.

    Args:
        fmt: Output format under test.
        unit: Expected size unit for that format.

    """
    req: QrRequest = QrRequest(
        content="arrow://auth?id=a%2Fb&next=x%3Fy%3D1",
        instruction="Authenticate.",
    )
    artifact: QrArtifact = QrApi.render_artifact(
        request=req,
        output_format=fmt,
        options=ExportOptions(ratio=2.6, scale=3),
    )
    expect(actual=artifact.encoded_content, expected=req.content)
    expect(actual=artifact.instruction, expected="Authenticate.")
    check(
        condition=artifact.size.unit is unit,
        reason="each format must report its own size unit",
    )
    check(
        condition=artifact.version >= 1,
        reason="every format needs a positive QR version",
    )
    content: bytes | str = artifact.content
    if fmt is OutputFormat.png:
        check(
            condition=isinstance(content, bytes),
            reason="png artifacts must be bytes",
        )
        if isinstance(content, bytes):
            check(
                condition=content.startswith(b"\x89PNG"),
                reason="png artifacts must carry the PNG signature",
            )
            w, h = unpack(">II", content[16:24])
            expect(
                actual=(w, h),
                expected=(artifact.size.width, artifact.size.height),
            )
    elif fmt is OutputFormat.svg:
        check(
            condition=isinstance(content, str),
            reason="svg artifacts must be text",
        )
        if isinstance(content, str):
            root: str = content.split(sep=">", maxsplit=1)[0]
            check(
                condition="viewBox=" in root,
                reason="svg must declare a responsive viewBox",
            )
            check(
                condition="width=" not in root and "height=" not in root,
                reason="svg must not pin fixed dimensions",
            )
    else:
        check(
            condition=isinstance(content, str),
            reason="text artifacts must be strings",
        )


def test_measure_ratio_and_scale() -> None:
    """Measured sizes track the requested ratio and pixel scale.

    Checks text width against the module ratio, the SVG viewport
    against the border, and PNG pixels against the scale.

    """
    req: QrRequest = QrRequest(content="https://example.com")
    code: QrCode = QrApi.create(request=req)
    expect(
        actual=QrApi.measure(
            request=req,
            output_format=OutputFormat.txt,
            options=ExportOptions(ratio=3),
        ).width,
        expected=code.size * 3,
    )
    expect(
        actual=QrApi.measure(
            request=req,
            output_format=OutputFormat.svg,
        ).width,
        expected=code.size + 4,
    )
    expect(
        actual=QrApi.measure(
            request=req,
            output_format=OutputFormat.png,
            options=ExportOptions(scale=2),
        ).width,
        expected=(code.size + 4) * 2,
    )


def test_terminal_and_validation() -> None:
    """Terminal output embeds instructions and bad options are rejected.

    Verifies that a request instruction reaches the rendered text and
    that empty content, non-positive ratios, negative borders, and
    zero scales each fail validation.

    """
    req: QrRequest = QrRequest(content="abc", instruction="Do this")
    check(
        condition="Do this"
        in QrApi.render_terminal(
            request=req,
            options=TerminalOptions(ansi=False, frame=True),
        ),
        reason="terminal output must include the instruction",
    )
    with pytest.raises(expected_exception=QrConfigurationError):
        QrApi.create(request=QrRequest(content=""))
    with pytest.raises(expected_exception=QrConfigurationError):
        QrApi.render_artifact(
            request=req,
            output_format=OutputFormat.txt,
            options=ExportOptions(ratio=0),
        )
    with pytest.raises(expected_exception=QrConfigurationError):
        QrApi.render_artifact(
            request=req,
            output_format=OutputFormat.txt,
            options=ExportOptions(border=-1),
        )
    with pytest.raises(expected_exception=QrConfigurationError):
        QrApi.render_artifact(
            request=req,
            output_format=OutputFormat.png,
            options=ExportOptions(scale=0),
        )


def test_versions_grow() -> None:
    """Larger payloads produce larger QR versions.

    Encodes payloads of increasing length and requires the resulting
    matrix sizes to stay sorted while using more than two distinct
    versions.

    """
    sizes: list[int] = [
        QrApi.create(request=QrRequest(content="x" * n)).size
        for n in (1, 20, 50, 100, 200)
    ]
    expect(actual=sizes, expected=sorted(sizes))
    check(
        condition=len(set(sizes)) > Constants.min_distinct_sizes,
        reason="payload growth must pick larger versions",
    )


def test_settings_returns_loaded_config() -> None:
    """``settings`` exposes the resolved ``[tool.qrpen]`` config."""
    config: QrpenConfig = QrApi.settings()
    check(
        condition=hasattr(config, "shared") and hasattr(config, "modes"),
        reason="settings must expose shared and per-mode tables",
    )


def test_agent_context_calibrations_are_resolved() -> None:
    """Every shipped agent surface can override QR presentation ratio."""
    config: QrpenConfig = QrApi.settings()
    expected: dict[tuple[str, str], float] = {
        ("codex", "plugin"): 2.5,
        ("claude-code", "plugin"): 2.5,
        ("codex", "cli"): 2.6,
        ("claude-code", "cli"): 2.6,
        ("devin", "agent"): 3.4,
        ("cursor", "agent"): 3.4,
        ("codex", "desktop"): 3.1,
        ("claude-code", "desktop"): 3.2,
    }
    for (agent, context), ratio in expected.items():
        settings: dict[str, QrpenValue] = config.calibrated(
            mode=OutputFormat.hook.value,
            agent=agent,
            context=context,
        )
        expect(actual=settings["ratio"], expected=ratio)


def test_desktop_calibrations_use_native_images() -> None:
    """Desktop chat surfaces avoid font-dependent text QR geometry."""
    config: QrpenConfig = QrApi.settings()
    for agent, context in (
        ("codex", "desktop"),
        ("claude-code", "desktop"),
        ("devin", "desktop"),
        ("devin", "vscode"),
        ("devin", "agent"),
    ):
        settings: dict[str, QrpenValue] = config.calibrated(
            mode=OutputFormat.hook.value,
            agent=agent,
            context=context,
        )
        expect(actual=settings["presentation"], expected="image")


def test_capacity_error_for_oversized_content() -> None:
    """Oversized payloads surface as capacity or encoding errors."""
    with pytest.raises(expected_exception=(QrCapacityError, QrEncodingError)):
        QrApi.create(request=QrRequest(content="x" * 3000))


def test_measure_hook_format() -> None:
    """``measure`` reports character dimensions for hook output."""
    size: QrSize = QrApi.measure(
        request=QrRequest(content="abc", instruction="Do this"),
        output_format=OutputFormat.hook,
    )
    check(
        condition=size.unit is SizeUnit.characters,
        reason="hook output is measured in characters",
    )
    check(
        condition=size.width > 0 and size.height > 0,
        reason="hook output must have positive dimensions",
    )


def test_text_size_rejects_bytes() -> None:
    """``_text_size`` rejects non-string content."""
    with pytest.raises(
        expected_exception=TypeError,
        match="Content must be a string",
    ):
        QrApi.text_size(content=b"bytes")


def test_terminal_frame_with_ansi() -> None:
    """A framed ANSI render draws the box title in color."""
    out: str = QrApi.render_terminal(
        request=QrRequest(content="abc"),
        options=TerminalOptions(ansi=True, frame=True),
    )
    check(
        condition="┌" in out and "\x1b[" in out,
        reason="framed ansi output must contain the frame and escapes",
    )
