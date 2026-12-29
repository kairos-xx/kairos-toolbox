"""Hand generated scripts to a QEMU guest over loopback HTTP.

Typing a long script into a guest key by key is slow and fragile, so the guest
fetches it instead: QEMU's user-mode network reaches the host's loopback at
``10.0.2.2``. The scripts can carry secrets (a password, a public key), so the
server binds to loopback only and publishes each script under a random,
unguessable path that exists only while the server is open.
"""

from __future__ import annotations

from functools import partial
from secrets import token_urlsafe
from socketserver import StreamRequestHandler, ThreadingTCPServer
from threading import Thread
from typing import TYPE_CHECKING, Final, Self, final

if TYPE_CHECKING:
    from collections.abc import Mapping
    from io import BufferedIOBase
    from socket import socket
    from socketserver import BaseServer
    from types import TracebackType


@final
class Constants:
    """Fixed values of the script server.

    Attributes:
        loopback: Address the server binds to.
        guest_host: Address the guest uses to reach the host's loopback.
        token_bytes: Randomness of each script's path token.
        shutdown_seconds: Longest wait for the server thread to stop.
        max_line: Longest request or header line the server will read.
        max_headers: Most header lines the server will read per request.
        request_fields: Request-line fields needed: method and path.

    """

    loopback: Final[str] = "127.0.0.1"
    guest_host: Final[str] = "10.0.2.2"
    token_bytes: Final[int] = 24
    shutdown_seconds: Final[float] = 5.0
    max_line: Final[int] = 4096
    max_headers: Final[int] = 100
    request_fields: Final[int] = 2


class _Server(ThreadingTCPServer):
    """Threaded TCP server whose handler threads never outlive it.

    Attributes:
        allow_reuse_address: Rebind the port straight after a close.
        daemon_threads: Let handler threads end with the process.

    """

    allow_reuse_address: bool = True
    daemon_threads: bool = True


class _Handler(StreamRequestHandler):
    """Answer one GET request for a published script path."""

    def __init__(
        self,
        request: socket,
        client_address: tuple[str, int],
        server: BaseServer,
        *,
        bodies: Mapping[str, bytes],
    ) -> None:
        """Serve one connection; the base class handles it immediately.

        Args:
            request: Accepted client socket.
            client_address: Client address and port.
            server: Server that accepted the connection.
            bodies: Script bytes by request path.

        """
        self._bodies: Final[Mapping[str, bytes]] = bodies
        super().__init__(
            request=request,
            client_address=client_address,
            server=server,
        )

    def handle(self) -> None:
        """Read one request and send the script, or a 404."""
        reader: BufferedIOBase = self.rfile
        request: bytes = reader.readline(Constants.max_line)
        for _ in range(Constants.max_headers):
            header: bytes = reader.readline(Constants.max_line)
            if header in {b"\r\n", b"\n", b""}:
                break
        parts: list[bytes] = request.split()
        path: str = (
            parts[1].decode(encoding="ascii", errors="replace")
            if len(parts) >= Constants.request_fields and parts[0] == b"GET"
            else ""
        )
        body: bytes | None = self._bodies.get(path)
        status: bytes = b"200 OK" if body is not None else b"404 Not Found"
        payload: bytes = body if body is not None else b""
        _ = self.wfile.write(
            b"HTTP/1.0 " + status + b"\r\n"
            b"Content-Type: text/plain\r\n"
            b"Content-Length: " + str(object=len(payload)).encode() + b"\r\n"
            b"Connection: close\r\n\r\n" + payload,
        )


class ScriptServer:
    """Serve named scripts to a guest until the context closes.

    The server thread is owned by the context manager: it starts on entry and
    is stopped and joined on exit, even when the body raises.
    """

    def __init__(self, *, scripts: Mapping[str, str]) -> None:
        """Prepare, but do not start, the server.

        Args:
            scripts: Script text by name. Each script is published under its
                own random path.

        """
        self._paths: Final[dict[str, str]] = {
            name: f"/{token_urlsafe(nbytes=Constants.token_bytes)}"
            for name in scripts
        }
        self._bodies: Final[dict[str, bytes]] = {
            self._paths[name]: text.encode(encoding="utf-8")
            for name, text in scripts.items()
        }
        self._server: _Server | None = None
        self._thread: Thread | None = None

    @property
    def port(self) -> int:
        """Return the loopback port the server listens on.

        Returns:
            The bound port.

        Raises:
            RuntimeError: When the server is not running.

        """
        if self._server is None:
            msg: str = "The script server is not running"
            raise RuntimeError(msg)
        return self._server.server_address[1]

    def host_url(self, *, name: str) -> str:
        """Return the URL a test on the host can fetch a script from.

        Args:
            name: Script name given at construction.

        Returns:
            Loopback URL of the script.

        """
        return f"http://{Constants.loopback}:{self.port}{self._paths[name]}"

    def guest_url(self, *, name: str) -> str:
        """Return the URL the guest uses to fetch a script.

        Args:
            name: Script name given at construction.

        Returns:
            URL through QEMU's user-mode gateway.

        """
        return f"http://{Constants.guest_host}:{self.port}{self._paths[name]}"

    def __enter__(self) -> Self:
        """Start serving on a free loopback port.

        Returns:
            The running server.

        """
        self._server = _Server(
            (Constants.loopback, 0),
            partial(_Handler, bodies=self._bodies),
        )
        self._thread = Thread(
            target=self._server.serve_forever,
            name="conjure-script-server",
            daemon=True,
        )
        self._thread.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Stop the server and wait for its thread.

        Args:
            exc_type: Exception type raised in the body, if any.
            exc_value: Exception raised in the body, if any.
            traceback: Traceback of that exception, if any.

        """
        del exc_type, exc_value, traceback
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=Constants.shutdown_seconds)
        self._server = None
        self._thread = None
