"""Own a raw terminal control process without allocating a host shell."""

from __future__ import annotations

from os import read
from subprocess import PIPE, STDOUT, Popen, TimeoutExpired
from typing import Final, final


@final
class Constants:
    """Bound terminal transport resource use.

    Attributes:
        chunk: Maximum bytes accepted or returned per operation.
        graceful: Seconds allowed for control-process termination.
        killed: Seconds allowed to reap a killed process.

    """

    chunk: Final[int] = 65536
    graceful: Final[float] = 1.0
    killed: Final[float] = 5.0


class ProcessTerminal:
    """Bridge guest terminal bytes through one explicitly owned subprocess."""

    def __init__(self, *, argv: tuple[str, ...]) -> None:
        """Start only the operator-built control command.

        Args:
            argv: Backend CLI command vector, never an agent shell string.

        """
        self._process: Popen[bytes] = Popen(
            args=argv,
            stdin=PIPE,
            stdout=PIPE,
            stderr=STDOUT,
            bufsize=0,
        )
        self._closed: bool = False

    def read(self, *, maximum: int = Constants.chunk) -> bytes:
        """Read bounded output without a Python buffered-reader lock.

        Args:
            maximum: Upper bound for one output frame.

        Returns:
            Guest output, or empty bytes after closure.

        Raises:
            ValueError: When a requested frame is outside the budget.

        """
        if not 0 < maximum <= Constants.chunk:
            msg: str = "Terminal frame exceeds its byte limit"
            raise ValueError(msg)
        if self._closed or self._process.stdout is None:
            return b""
        return read(self._process.stdout.fileno(), maximum)

    def write(self, *, data: bytes) -> None:
        """Forward bytes directly to the owned guest control process.

        Args:
            data: One bounded input frame.

        Raises:
            ValueError: When input exceeds the budget or the stream is closed.
            OSError: When the transport cannot make progress writing a frame.

        """
        if (
            len(data) > Constants.chunk
            or self._closed
            or self._process.stdin is None
        ):
            msg: str = (
                "Terminal input is unavailable or exceeds its byte limit"
            )
            raise ValueError(msg)
        offset: int = 0
        while offset < len(data):
            written: int = self._process.stdin.write(data[offset:])
            if written <= 0:
                msg = "Terminal transport could not write the complete frame"
                raise OSError(msg)
            offset += written
        self._process.stdin.flush()

    def close(self) -> None:
        """Stop and reap the control process idempotently.

        The environment owner must also destroy the lease on disconnect, so
        remote descendants cannot survive a killed SSH or Docker CLI.
        """
        if self._closed:
            return
        self._closed = True
        if self._process.poll() is None:
            self._process.terminate()
        try:
            _ = self._process.wait(timeout=Constants.graceful)
        except TimeoutExpired:
            self._process.kill()
            _ = self._process.wait(timeout=Constants.killed)
        finally:
            if self._process.stdin is not None:
                self._process.stdin.close()
            if self._process.stdout is not None:
                self._process.stdout.close()
