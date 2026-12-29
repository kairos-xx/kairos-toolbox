"""Capture a backend control process with output and lifetime bounds."""

from __future__ import annotations

from contextlib import suppress
from math import isfinite
from subprocess import DEVNULL, PIPE, STDOUT, Popen
from tempfile import TemporaryFile
from threading import Event, Timer
from typing import TYPE_CHECKING, Final, final

from tools.conjure.models import CommandResult

if TYPE_CHECKING:
    from typing import IO


@final
class Constants:
    """Bound backend control-process reads and cleanup.

    Attributes:
        chunk_bytes: Maximum one pipe read allocates.
        shutdown_seconds: Maximum wait for a killed control process.

    """

    chunk_bytes: Final[int] = 8192
    shutdown_seconds: Final[float] = 5.0


def capture(
    *,
    argv: tuple[str, ...],
    timeout_seconds: float,
    max_bytes: int,
    input_bytes: bytes | None = None,
) -> CommandResult:
    """Capture a backend CLI without unbounded buffering.

    Killing a Docker CLI does not promise to stop its guest process. The
    disposable environment owner must destroy the worker on every exit path.

    Args:
        argv: Backend control-process command.
        timeout_seconds: Positive deadline for that process.
        max_bytes: Maximum combined stdout/stderr bytes.
        input_bytes: Optional bounded input carried outside process arguments.

    Returns:
        Real exit status and bounded merged output.

    Raises:
        ValueError: When a bound is non-positive.
        RuntimeError: When the deadline or output budget is exceeded.

    """
    if not isfinite(timeout_seconds) or timeout_seconds <= 0 or max_bytes <= 0:
        msg: str = "Backend capture limits must be positive"
        raise ValueError(msg)
    process: Popen[bytes] = _start(argv=argv, input_bytes=input_bytes)
    expired: Event = Event()

    def expire() -> None:
        """Terminate this control process after its deadline."""
        expired.set()
        try:
            process.kill()
        except ProcessLookupError:
            return

    watchdog: Timer = Timer(interval=timeout_seconds, function=expire)
    watchdog.start()
    try:
        output: bytes = _read(pipe=process.stdout, max_bytes=max_bytes)
        if expired.is_set():
            msg = "Backend command exceeded its deadline"
            raise RuntimeError(msg)
        code: int = process.wait(timeout=Constants.shutdown_seconds)
    finally:
        watchdog.cancel()
        watchdog.join(timeout=Constants.shutdown_seconds)
        if process.poll() is None:
            with suppress(ProcessLookupError):
                process.kill()
        _ = process.wait(timeout=Constants.shutdown_seconds)
        if process.stdout is not None:
            process.stdout.close()
    return CommandResult(
        command=argv,
        return_code=code,
        stdout=output.decode(encoding="utf-8", errors="replace"),
        stderr="",
    )


def _start(
    *,
    argv: tuple[str, ...],
    input_bytes: bytes | None,
) -> Popen[bytes]:
    """Supply bounded stdin without threads or command-line secrets.

    Args:
        argv: Trusted backend control command.
        input_bytes: Optional request bytes, bounded to one MiB.

    Returns:
        Owned control process with the input descriptor already inherited.

    Raises:
        ValueError: When control input exceeds its byte budget.

    """
    if input_bytes is None:
        return Popen(args=argv, stdin=DEVNULL, stdout=PIPE, stderr=STDOUT)
    if len(input_bytes) > 1024 * 1024:
        msg: str = "Backend input exceeded its byte budget"
        raise ValueError(msg)
    with TemporaryFile(mode="w+b") as request:
        _ = request.write(input_bytes)
        _ = request.seek(0)
        return Popen(args=argv, stdin=request, stdout=PIPE, stderr=STDOUT)


def _read(*, pipe: IO[bytes] | None, max_bytes: int) -> bytes:
    """Read a pipe without allocating beyond its declared budget.

    Args:
        pipe: Backend stdout pipe.
        max_bytes: Maximum captured byte count.

    Returns:
        Bounded output bytes.

    Raises:
        RuntimeError: When output exceeds the permitted budget.

    """
    output: bytearray = bytearray()
    if pipe is None:
        return bytes(output)
    while chunk := pipe.read(min(Constants.chunk_bytes, max_bytes + 1)):
        if len(output) + len(chunk) > max_bytes:
            msg: str = "Backend command exceeded its output budget"
            raise RuntimeError(msg)
        output.extend(chunk)
    return bytes(output)
