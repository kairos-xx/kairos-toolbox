"""Reusable bounded HTTP control-plane handler mechanics."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler
from typing import TYPE_CHECKING, override

if TYPE_CHECKING:
    from collections.abc import Callable
    from io import BufferedIOBase


class ControlHandler(BaseHTTPRequestHandler):
    """Dispatch control-plane verbs and provide bounded response helpers."""

    @override
    def log_message(self, format: str, *args: str | int) -> None:
        """Suppress logging that could expose secret routes and tokens.

        Args:
            format: Stdlib log format string, intentionally ignored.
            args: Stdlib log format arguments, intentionally ignored.

        """
        del format, args

    def __getattr__(self, name: str) -> Callable[[], None]:
        """Resolve the uppercase HTTP verb names dispatched by stdlib.

        Args:
            name: Attribute the stdlib dispatcher looked up.

        Returns:
            Bound handler for the requested HTTP verb.

        Raises:
            AttributeError: When ``name`` is not a supported verb.

        """
        routes: dict[str, Callable[[], None]] = {
            "do_GET": self._get,
            "do_PUT": self._put,
            "do_POST": self._post,
        }
        if name not in routes:
            raise AttributeError(name)
        return routes[name]

    def _get(self) -> None:
        """Handle GET in a concrete control plane.

        Raises:
            NotImplementedError: Always; subclasses override this hook.

        """
        raise NotImplementedError

    def _put(self) -> None:
        """Handle PUT in a concrete control plane.

        Raises:
            NotImplementedError: Always; subclasses override this hook.

        """
        raise NotImplementedError

    def _post(self) -> None:
        """Handle POST in a concrete control plane.

        Raises:
            NotImplementedError: Always; subclasses override this hook.

        """
        raise NotImplementedError

    def _body(self, *, maximum: int) -> bytes:
        """Read the request body while refusing oversized payloads.

        Args:
            maximum: Largest accepted request body in bytes.

        Returns:
            Raw request body bytes.

        Raises:
            ValueError: When the declared length is negative or oversized.

        """
        length: int = int(self.headers.get("Content-Length", "0"))
        if length < 0 or length > maximum:
            msg: str = "Request body exceeds the configured limit."
            raise ValueError(msg)
        stream: BufferedIOBase = self.rfile
        return stream.read(length)

    def _send(self, *, body: bytes, content_type: str) -> None:
        """Write a successful non-cacheable response.

        Args:
            body: Raw response bytes written to the client.
            content_type: Media type sent as the Content-Type header.

        """
        self.send_response(code=200)
        self.send_header(keyword="Content-Type", value=content_type)
        self.send_header(keyword="Content-Length", value=str(object=len(body)))
        self.send_header(keyword="Cache-Control", value="no-store")
        self.end_headers()
        _ = self.wfile.write(body)
