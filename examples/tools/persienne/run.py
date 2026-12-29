# Copyright (c) 2026 Project contributors.
"""Build a persienne popup configuration without opening a window.

Persienne displays a small QR-code popup pinned to a screen corner —
either through Tk or through one of the bundled OS-native helper
scripts.  Everything a popup needs is captured by the immutable
:class:`PopupConfig`: title, message, links, image, geometry, corner.

This example exercises the argument-to-config pipeline exactly as the
CLI does — ``build_parser()`` + ``config_from_args()`` — fed by the
demonstration document defined below (the content that used to ship
inside the CLI as ``--demo``).  It then shows the resulting
configuration and the three native helper templates a popup could be
delegated to on each platform.  No display is required, so it runs
anywhere.
"""

from __future__ import annotations

from sys import stdout
from typing import TYPE_CHECKING

from tools.persienne.core import (
    Constants,
    Corner,
    Link,
    PopupConfig,
    build_parser,
    config_from_args,
)

if TYPE_CHECKING:
    from argparse import Namespace


def _line(*, text: str) -> None:
    """Write one example output line.

    Args:
        text: Line body to write.

    """
    _ = stdout.write(text + "\n")


def demo_config() -> PopupConfig:
    """Return the demonstration popup configuration.

    The sample ``PopupConfig`` that used to ship inside
    ``tools.persienne`` as the ``--demo`` flag; it lives with the
    example so the CLI stays free of demo-only data while tests and
    this runnable example can still exercise the same complete
    configuration.

    Returns:
        Complete demonstration configuration.

    """
    uri: str = "arrow://session/v1/45a264"
    short_url: str = "https://example.com/a8K3x"
    return PopupConfig(
        title="Connect device",
        message="Scan the QR code or use one of the links below.",
        uri=uri,
        short_url=short_url,
        qr_base64=(
            "iVBORw0KGgoAAAANSUhEUgAAAUoAAAFKAQAAAABTUiuoAAAB+klEQVR4nO2bTYrrM"
            "BCEq54MWSo3yFGkG8yRhnez+Ci5gbwMyNRbSIqTmQzYA/6B170IkvgWBU0r3aWEws"
            "zo/8wlAUMNNdRQQw1dE2WNDowYif48EhjacVxdgKFL0CBJSoD+8iRgOAmAkyTpFV1"
            "HgKFL0KGVUFAGP1M9JtltI8DQGdF92RM+Qf3lzm+t/e5aDX2DjuTnrQPjXgIM/Sla"
            "bXkBGB7HXiAAPBfY7loNrWhPkjwDCLeTgKEDgLG0hFsIMHROlNp6Zz/p6/HuWg2t8"
            "1YEwDiwjVoYOdUb4+oCDJ0XqpGhq894WUkIqitdd9dqKNr864SQgDIiK6FMXoBv6b"
            "Rs7Y8+ZUtX36rsKRKq02HZOgoqpZEIN5Jx6FC/wYqN4cx5OgxaekICLqP/UFtdckf"
            "4BAJorsbuWg1tt15y5QPFy00orUa1e+0mPBg6ktHfWVzdCCeEW4c2J28gwNAZUbsM"
            "P7UaubWDJZysyzgK+tL/lQHr0dC3NNpNeCx0ejtGT1JSRrkEQ9pEgKFL0OntWAlgH"
            "DoAPqO18asLMHQJ2t6OybOTrkCpsu0EGPoLVEojycuduj62cUMBhi5B+zNQaiskJ/"
            "SXXLcH1PrfoW/ejl1mSCPQf9z5ROyv1dCHqwugeoKTl2Gu7sHQ7z9t+insXwuGGmq"
            "ooYbuj/4DneNBv4krBjUAAAAASUVORK5CYII="
        ),
        first_link=Link(label=uri, uri=uri),
        second_link=Link(label=short_url, uri=short_url),
        corner=Corner.BOTTOM_RIGHT,
        margin=20,
        timeout_seconds=120.0,
        always_on_top=True,
        borderless=True,
        width=360,
        qr_size=190,
    )


def demo_arguments(*, config: PopupConfig) -> tuple[str, ...]:
    """Return explicit CLI arguments matching ``config``.

    Args:
        config: Demonstration configuration to translate into flags.

    Returns:
        Argument vector equivalent to the demonstration document.

    """
    return (
        "--title",
        config.title,
        "--message",
        config.message,
        "--uri",
        config.uri,
        "--short-url",
        config.short_url,
        "--qr-base64",
        config.qr_base64,
        "--corner",
        config.corner.value,
        "--margin",
        str(object=config.margin),
        "--timeout",
        str(object=config.timeout_seconds),
        "--width",
        str(object=config.width),
        "--qr-size",
        str(object=config.qr_size),
    )


def main() -> int:
    """Run the popup-configuration demonstration.

    Returns:
        Exit status.

    """
    _line(text="== Persienne: popup configuration ==")
    # The CLI's own pipeline: parse arguments, then validate them into
    # a PopupConfig.  ``demo_config`` supplies the document that used
    # to be the CLI's built-in ``--demo``, translated into explicit
    # flags so the full parse + validate path is exercised.
    document: PopupConfig = demo_config()
    args: Namespace = build_parser().parse_args(
        args=list(demo_arguments(config=document)),
    )
    config: PopupConfig = config_from_args(args=args)
    _line(text=f"title:    {config.title}")
    _line(text=f"message:  {config.message}")
    _line(text=f"uri:      {config.uri}")
    _line(text=f"short:    {config.short_url}")
    _line(
        text=(
            f"links:    [{config.first_link.label}] -> {config.first_link.uri}"
        ),
    )
    _line(
        text=(
            f"          [{config.second_link.label}] -> "
            f"{config.second_link.uri}"
        ),
    )
    _line(
        text=(
            f"corner:   {config.corner.value} "
            f"(choices: {', '.join(c.value for c in Corner)})"
        ),
    )
    _line(
        text=(
            f"geometry: width={config.width}px qr={config.qr_size}px "
            f"margin={config.margin}px"
        ),
    )
    _line(
        text=(
            f"flags:    topmost={config.always_on_top} "
            f"borderless={config.borderless} "
            f"timeout={config.timeout_seconds}s"
        ),
    )
    # On platforms where the Tk window is not wanted, persienne falls
    # back to per-OS helper scripts bundled in templates/ — the
    # example lists what each backend would execute.
    templates: list[str] = sorted(
        entry.name
        for entry in Constants.resource_directory.iterdir()
        if entry.is_file() and entry.suffix != ".md"
    )
    _line(text="native helper templates:")
    for name in templates:
        _line(text=f"  {name}")
    _line(text="(no window opened — config inspection only)")
    return 0
