#!/usr/bin/env python3
"""Minimal static file server for the ``frontend/`` workspace.

``python server.py`` serves the ``frontend/`` directory, but when a
chain of single-child directories leads to one holding ``index.html``
it is served directly at ``/``. Passing ``-T monitor/web`` re-roots
the server at that subdirectory explicitly. ``-P`` selects the
listening port.
"""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from functools import partial
from http import server
from pathlib import Path
from sys import stdout as sys_stdout
from typing import Final


class Constants:
    """Shared constants for the server.

    Attributes:
        bind_host: Loopback bind address.
        default_port: Default listen port.
        index_file: Directory index filename.
        port_max: Highest permitted port.
        single_dir: Single-directory auto-descent marker.

    """

    default_port: Final[int] = 8000
    bind_host: Final[str] = "127.0.0.1"
    port_max: Final[int] = 65535
    index_file: Final[str] = "index.html"
    single_dir: Final[int] = 1


def default_root(frontend_dir: Path) -> Path:
    """Resolve the served root when ``-T`` is not given.

    Descends through chains of directories that each contain exactly
    one subdirectory, stopping at the first directory holding an
    ``index.html``. With ``frontend/monitor/web`` this serves the
    widget directly at ``/``.

    Args:
        frontend_dir: Directory containing this script.

    Returns:
        The directory to use as the HTTP document root.

    """
    root: Path = frontend_dir
    while not (root / Constants.index_file).exists():
        children: list[Path] = [
            p
            for p in root.iterdir()
            if p.is_dir() and not p.name.startswith((".", "__"))
        ]
        if len(children) != Constants.single_dir:
            break
        root = children[0]
    return root


def parse_args(frontend_dir: Path) -> Namespace:
    """Parse the optional ``-P``/``-T`` command-line arguments.

    Args:
        frontend_dir: Directory the ``frontend`` package lives in.

    Returns:
        Parsed argument namespace with a resolved target path.

    """
    parser: ArgumentParser = ArgumentParser(
        description=(
            "Serve the frontend directory over HTTP. Without -T the "
            "root is frontend/ itself, so the monitor widget lives at "
            "/monitor/web/index.html; -T monitor/web serves it at /."
        ),
    )
    parser.add_argument(
        "-P",
        "--port",
        type=int,
        default=Constants.default_port,
        metavar="PORT",
        help="port to listen on (default: %(default)s)",
    )
    parser.add_argument(
        "-T",
        "--target",
        type=Path,
        default=None,
        metavar="DIR",
        help="subdirectory inside frontend/ to serve as the root",
    )
    arguments: Namespace = parser.parse_args()
    if not 0 < arguments.port <= Constants.port_max:
        parser.error(message=f"port must be 1-{Constants.port_max}")
    if arguments.target is not None:
        root: Path = arguments.target
        if not root.is_absolute():
            root = frontend_dir / root
        if not root.is_dir():
            parser.error(message=f"target is not a directory: {root}")
        arguments.target = root.resolve()
    return arguments


def main() -> None:
    """Start the static file server."""
    frontend_dir: Path = Path(__file__).resolve().parent
    arguments: Namespace = parse_args(frontend_dir=frontend_dir)
    root: Path = arguments.target or default_root(frontend_dir=frontend_dir)
    handler: partial[server.SimpleHTTPRequestHandler] = partial(
        server.SimpleHTTPRequestHandler,
        directory=str(object=root),
    )
    httpd: server.ThreadingHTTPServer = server.ThreadingHTTPServer(
        (Constants.bind_host, arguments.port),
        handler,
    )
    sys_stdout.write(f"Serving {root}\nhttp://localhost:{arguments.port}/\n")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        sys_stdout.write("\nStopped.\n")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
