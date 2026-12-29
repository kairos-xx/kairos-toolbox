# Copyright (c) 2026 Project contributors.
"""Encode a QR code and render it for the terminal.

This example walks through :mod:`qrpen`'s public API surface:

* :meth:`QrApi.create` encodes content into a :class:`QrCode` matrix —
  choosing the smallest QR version that fits the payload;
* :meth:`QrApi.render_terminal` draws the matrix as terminal text —
  compact half-height cells, optional box frame, optional instruction
  line under the code;
* :meth:`QrApi.text_size` reports how large a rendered artifact would
  be before committing to a format;
* :meth:`QrApi.render_artifact` exports the payload as PNG bytes or as
  a responsive viewBox-only SVG — embedded entirely in Python without
  filesystem side effects until ``write_png``/``write_svg`` store them.

The terminal render is printed directly to stdout, so running
``python -m examples.tools.qrpen`` displays a scannable code; the PNG
and SVG exports land under ``artifacts/examples/tools/qrpen/``.
"""

from __future__ import annotations

from pathlib import Path
from sys import stdout
from typing import TYPE_CHECKING, Final, final

from qrpen.api import QrApi
from qrpen.models import (
    ExportOptions,
    OutputFormat,
    QrRequest,
    QrSize,
    TerminalOptions,
)

if TYPE_CHECKING:
    from qrpen.engine import QrCode
    from qrpen.models import QrArtifact


@final
class Constants:
    """Grouped example constants.

    Attributes:
        artifacts: Artifact root for exported files.

    """

    artifacts: Final[Path] = (
        Path(__file__).resolve().parents[3]
        / "artifacts"
        / "examples"
        / "tools"
        / "qrpen"
    )


def _line(*, text: str) -> None:
    """Write one example output line.

    Args:
        text: Line body to write.

    """
    _ = stdout.write(text + "\n")


def render_png(*, content: str) -> tuple[QrArtifact, bytes]:
    """Render ``content`` as a PNG artifact entirely in memory.

    Args:
        content: Text or URI to encode.

    Returns:
        The artifact and its PNG bytes.

    Raises:
        TypeError: When the artifact does not carry binary content.

    """
    artifact: QrArtifact = QrApi.render_artifact(
        request=QrRequest(
            content=content,
            instruction="Scan to authenticate.",
        ),
        output_format=OutputFormat.png,
        options=ExportOptions(ratio=2.6, scale=4),
    )
    if not isinstance(artifact.content, bytes):
        msg: str = "Expected bytes content for PNG"
        raise TypeError(msg)
    return artifact, artifact.content


def create_svg(*, content: str) -> QrArtifact:
    """Render ``content`` as a viewBox-only SVG artifact in memory.

    Args:
        content: Text or URI to encode.

    Returns:
        The rendered SVG artifact.

    Raises:
        TypeError: When the artifact does not carry string content.

    """
    artifact: QrArtifact = QrApi.render_artifact(
        request=QrRequest(content=content),
        output_format=OutputFormat.svg,
    )
    if not isinstance(artifact.content, str):
        msg: str = "Expected string content for SVG"
        raise TypeError(msg)
    return artifact


def write_png(*, content: str, target: Path) -> Path:
    """Write the PNG artifact to ``target`` and report its size.

    Args:
        content: Text or URI to encode.
        target: Destination file for the PNG bytes.

    Returns:
        The path that was written.

    """
    artifact, payload = render_png(content=content)
    target.write_bytes(data=payload)
    size: QrSize = artifact.size
    _line(text=f"{target}: {size.width}x{size.height} {size.unit.value}")
    return target


def write_svg(*, content: str, target: Path) -> Path:
    """Write the responsive SVG and report its measured size.

    Args:
        content: Text or URI to encode.
        target: Destination file for the SVG markup.

    Returns:
        The path that was written.

    """
    artifact: QrArtifact = create_svg(content=content)
    target.write_text(data=str(object=artifact.content), encoding="utf-8")
    size: QrSize = artifact.size
    _line(text=f"{target}: {size.width}x{size.height} {size.unit.value}")
    return target


def main() -> int:
    """Run the QR demonstration.

    Returns:
        Exit status.

    """
    _line(text="== Qrpen: terminal QR code ==")
    # QrRequest carries the payload plus an optional instruction that
    # render_terminal appends below the code.
    request: QrRequest = QrRequest(
        content="https://district.example/invite/AK7-DEMO",
        instruction="Scan with your phone to open the invite",
    )
    code: QrCode = QrApi.create(request=request)
    # The encoder chose a version automatically: size = 17 + 4·version
    # modules per side — version 1 is 21x21, version 2 is 25x25, ...
    _line(
        text=(
            f"encoded: QR version {code.version} "
            f"({code.size}x{code.size} modules)"
        ),
    )
    dark: int = sum(row.count(True) for row in code.modules)
    _line(text=f"dark modules: {dark} of {code.size**2}")
    # TerminalOptions knobs: compact halves the cell count vertically,
    # frame wraps the code in a box, ansi=False keeps the example output
    # plain for files and CI logs alike.
    rendered: str = QrApi.render_terminal(
        request=request,
        options=TerminalOptions(ansi=False, frame=True, compact=True),
    )
    _ = stdout.write(rendered)
    _ = stdout.write("\n")
    # text_size() predicts the rendered footprint — useful for deciding
    # between terminal, PNG and document exports before producing one.
    size: QrSize = QrApi.text_size(content=request.content)
    _line(
        text=(
            f"text_size: {size.width}x{size.height} {size.unit.value} "
            "before borders"
        ),
    )
    # render_artifact() embeds the same payload as PNG bytes or SVG
    # markup without touching the filesystem — the example then writes
    # both under its artifact directory so the files are inspectable.
    Constants.artifacts.mkdir(parents=True, exist_ok=True)
    write_png(
        content=request.content,
        target=Constants.artifacts / "qr.png",
    )
    write_svg(
        content=request.content,
        target=Constants.artifacts / "qr.svg",
    )
    return 0
