# Copyright (c) 2026 Project contributors.
"""Handle District Terminal custom URIs through Bowman."""

from __future__ import annotations

from os import environ
from pathlib import Path
from sys import argv, stdout
from typing import Final
from urllib.parse import SplitResult, parse_qs, urlsplit
from webbrowser import open as open_browser

from bowman.errors import AuthorizationError

from district.bowman_api import DistrictBowman, DistrictBowmanResult
from district.core import District, default_service
from district.product import Product
from district.terminal_open import SystemTerminal
from district.web import WebConstants, WebDashboard, WebPairing


class Constants:
    """Group native URI route constants.

    Attributes:
        session_segments: Path components in a versioned session URI.
        session_version: Supported session URI version.

    """

    session_segments: Final[int] = 2
    session_version: Final[str] = "v1"


def main(*, arguments: tuple[str, ...] | None = None) -> int:
    """Dispatch one OS-opened District Terminal URI.

    Args:
        arguments: Explicit URI arguments.

    Returns:
        Process exit status.

    """
    values: tuple[str, ...] = (
        tuple(argv[1:]) if arguments is None else arguments
    )
    if len(values) != 1:
        return 2
    uri: str = values[0]
    parsed: SplitResult = urlsplit(url=uri)
    if parsed.scheme != Product.url_scheme:
        return 2
    home: Path = Path(environ.get("HOME", str(object=Path.home())))
    if parsed.netloc == "session":
        return _open_session(home=home, parsed=parsed)
    try:
        result: DistrictBowmanResult = DistrictBowman(home=home).execute_uri(
            uri=uri,
        )
    except (AuthorizationError, KeyError, ConnectionError, OSError, EOFError):
        return 3
    if result.response:
        _ = stdout.write(result.response + "\n")
    return 0


def _open_session(*, home: Path, parsed: SplitResult) -> int:
    """Open a session URI in the focused District web console.

    Args:
        home: District state owner.
        parsed: Parsed ``district://session/v1/ID`` URI.

    Returns:
        Dashboard process exit status, or usage/execution failure.

    """
    segments: tuple[str, ...] = tuple(
        segment for segment in parsed.path.split(sep="/") if segment
    )
    if (
        len(segments) < Constants.session_segments
        or segments[0] != Constants.session_version
    ):
        return 2
    session_id: str = segments[1]
    query: dict[str, list[str]] = parse_qs(
        qs=parsed.query,
        keep_blank_values=True,
    )
    if "shell" in query:
        host: str | None = next(iter(query.get("host", [])), None)
        extra: tuple[str, ...] = (
            ()
            if host is None
            else ("--host", host, "--connect")
            if "connect" in query
            else ("--host", host)
        )
        opened: bool = (
            SystemTerminal.open(session_id=session_id)
            if not extra
            else SystemTerminal.open(session_id=session_id, arguments=extra)
        )
        return 0 if opened else 1
    service: District = default_service()
    dashboard: WebDashboard = WebDashboard(service=service, home=home)
    running: str | None = dashboard.running_url()
    if isinstance(running, str) and running:
        path: str = "/district/session/" + "/".join(segments)
        suffix: str = f"?{parsed.query}" if parsed.query else ""
        _ = open_browser(url=running.rstrip("/") + path + suffix, new=2)
        return 0
    return dashboard.run(
        host=WebConstants.default_host,
        port=WebConstants.default_port,
        browser=True,
        pairing=WebPairing(session_id=session_id),
    )


if __name__ == "__main__":
    raise SystemExit(main())
