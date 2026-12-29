# Copyright (c) 2026 Project contributors.
"""Parallel HTTP downloads with a fixed-height ANSI terminal dashboard."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent import futures
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from http import HTTPStatus
from http.client import (
    HTTPConnection,
    HTTPException,
    HTTPResponse,
    HTTPSConnection,
)
from json import dumps
from os import environ, getpid
from pathlib import Path, PurePosixPath
from queue import Empty, Queue
from shutil import get_terminal_size
from sys import stdout
from threading import Lock
from time import monotonic, sleep
from typing import TYPE_CHECKING, BinaryIO, ClassVar
from urllib.parse import ParseResult, unquote, urljoin, urlparse

from tools.vapour.progress import (
    Ansi,
    BarState,
    DashboardStyle,
    ProgressTrack,
    RenderBoard,
    RowState,
    Widths,
    bar,
    format_bytes,
    format_duration,
    format_speed,
    paint,
    render_dashboard,
    responsive_widths,
    row,
    speed_row,
    widths_for,
)

if TYPE_CHECKING:
    from types import TracebackType
type Clock = Callable[[], float]


@dataclass(frozen=True, slots=True, kw_only=True)
class HttpRequest:
    """Describe one validated HTTP request.

    Attributes:
        url: Url.
        method: Method.
        headers: Headers.

    """

    url: str
    method: str
    headers: dict[str, str]


class HttpSession:
    """Own one standard-library HTTP connection and response.

    Redirects are followed transparently, so the response returned on entry
    is always the final one and never a ``3xx`` page.

    Attributes:
        MAX_REDIRECTS: Redirect hops followed before giving up.
        REDIRECT_STATUSES: Statuses that carry a ``Location`` to follow.

    """

    MAX_REDIRECTS: ClassVar[int] = 10
    REDIRECT_STATUSES: ClassVar[frozenset[int]] = frozenset(
        {301, 302, 303, 307, 308},
    )

    def __init__(self, *, request: HttpRequest, timeout: float) -> None:
        """Initialize a lazy HTTP session.

        Args:
            request: Request.
            timeout: Timeout.

        """
        self._request: HttpRequest = request
        self._timeout: float = timeout
        self._connection: HTTPConnection | HTTPSConnection | None = None
        self._response: HTTPResponse | None = None

    def __enter__(self) -> HTTPResponse:
        """Open the request, follow redirects, and return the response.

        Returns:
            The final non-redirect response.

        Raises:
            DownloadError.http_status: On a ``3xx`` without a usable target.
            DownloadError.too_many_redirects: When the hop limit is exceeded.

        """
        url: str = self._request.url
        headers: dict[str, str] = dict(self._request.headers)
        for _ in range(self.MAX_REDIRECTS + 1):
            response: HTTPResponse = self._open(url=url, headers=headers)
            status: int = response.status
            if status not in self.REDIRECT_STATUSES:
                if (
                    HTTPStatus.MULTIPLE_CHOICES
                    <= status
                    < HTTPStatus.BAD_REQUEST
                ):
                    self._release()
                    raise DownloadError.http_status(url=url, status=status)
                return response
            location: str | None = response.headers.get("Location")
            self._release()
            if not location:
                raise DownloadError.http_status(url=url, status=status)
            target: str = urljoin(base=url, url=location)
            if urlparse(url=target).hostname != urlparse(url=url).hostname:
                headers = {
                    key: value
                    for key, value in headers.items()
                    if key.lower() != "authorization"
                }
            url = target
        raise DownloadError.too_many_redirects(url=self._request.url)

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close response and connection resources.

        Args:
            exc_type: Exc type.
            exc_value: Exc value.
            traceback: Traceback.

        """
        self._release()

    def _open(self, *, url: str, headers: dict[str, str]) -> HTTPResponse:
        """Send one request without following redirects.

        Args:
            url: Absolute ``http`` or ``https`` URL.
            headers: Request headers.

        Returns:
            The raw response, kept open on this session.

        Raises:
            DownloadError.invalid_url: If the URL is unsupported.
            HTTPException: If the exchange fails at the protocol level.
            OSError: If the connection fails.

        """
        parsed: ParseResult = urlparse(url=url)
        if parsed.scheme not in {"http", "https"} or parsed.hostname is None:
            raise DownloadError.invalid_url(url=url)
        connection: HTTPConnection | HTTPSConnection = (
            HTTPSConnection(
                host=parsed.hostname,
                port=parsed.port,
                timeout=self._timeout,
            )
            if parsed.scheme == "https"
            else HTTPConnection(
                host=parsed.hostname,
                port=parsed.port,
                timeout=self._timeout,
            )
        )
        target: str = parsed.path or "/"
        if parsed.query:
            target = f"{target}?{parsed.query}"
        try:
            connection.request(
                method=self._request.method,
                url=target,
                headers=headers,
            )
            response: HTTPResponse = connection.getresponse()
        except (HTTPException, OSError):
            connection.close()
            raise
        self._connection = connection
        self._response = response
        return response

    def _release(self) -> None:
        """Close the current response and connection, if any."""
        if self._response is not None:
            self._response.close()
        if self._connection is not None:
            self._connection.close()
        self._response = None
        self._connection = None


@dataclass(frozen=True, slots=True, kw_only=True)
class Download:
    """Describe one HTTP download.

    Attributes:
        url: Url.
        filename: Filename.
        headers: Extra request headers as ``(name, value)`` pairs. They are
            sent with every request for this download and override Arach's
            defaults, which suits per-asset tokens and cookies.

    """

    url: str
    filename: str | None = None
    headers: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class RemoteFile:
    """Describe validated remote metadata.

    Attributes:
        index: Index.
        download: Download.
        size: Size.
        filename: Filename.
        range_supported: Range supported.

    """

    index: int
    download: Download
    size: int
    filename: str
    range_supported: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class ProgressEvent:
    """Carry immutable progress from a worker to the renderer.

    Attributes:
        worker: Worker.
        file_index: File index.
        filename: Filename.
        size: Size.
        downloaded: Downloaded.
        speed: Speed.
        done: Done.
        phase: Phase.
        intervals: Intervals.

    """

    worker: int
    file_index: int
    filename: str
    size: int | None
    downloaded: int
    speed: float
    done: bool
    phase: str
    intervals: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class WorkerView:
    """Store the current visible state of one worker row.

    Attributes:
        file_index: File index.
        filename: Filename.
        size: Size.
        downloaded: Downloaded.
        speed: Speed.
        done: Done.
        phase: Phase.
        intervals: Intervals.

    """

    file_index: int | None = None
    filename: str = ""
    size: int | None = 0
    downloaded: int = 0
    speed: float = 0.0
    done: bool = False
    phase: str = "idle"
    intervals: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class DomainSample:
    """Store learned throughput for one domain/connection-count observation.

    Attributes:
        connections: Connections.
        bytes_per_second: Bytes per second.
        samples: Samples.

    """

    connections: int
    bytes_per_second: float
    samples: int


@dataclass(frozen=True, slots=True, kw_only=True)
class RangeTask:
    """Describe one inclusive byte-range transfer.

    Attributes:
        file_index: File index.
        start: Start.
        end: End.

    """

    file_index: int
    start: int
    end: int


@dataclass(slots=True, kw_only=True)
class FileState:
    """Own mutable scheduler state for one active file.

    Attributes:
        remote: Remote.
        destination: Destination.
        temporary: Temporary.
        ranges: Ranges.
        active: Active.
        speed: Speed.
        started_at: Started at.

    """

    remote: RemoteFile
    destination: Path
    temporary: Path
    ranges: list[tuple[int, int]]
    active: int = 0
    speed: float = 0.0
    started_at: float = 0.0


@dataclass(frozen=True, slots=True, kw_only=True)
class FileReport:
    """Represent final metadata for one downloaded file.

    Attributes:
        url: Url.
        filename: Filename.
        path: Path.
        bytes: Bytes.
        elapsed_seconds: Elapsed seconds.
        average_bytes_per_second: Average bytes per second.

    """

    url: str
    filename: str
    path: str
    bytes: int
    elapsed_seconds: float
    average_bytes_per_second: float


@dataclass(frozen=True, slots=True, kw_only=True)
class DownloadReport:
    """Represent final metadata for the complete download operation.

    Attributes:
        schema: Schema.
        started_at: Started at.
        finished_at: Finished at.
        elapsed_seconds: Elapsed seconds.
        files: Files.
        bytes: Bytes.
        average_bytes_per_second: Average bytes per second.
        parallel: Parallel.
        max_connections: Max connections.
        output_dir: Output dir.
        downloads: Downloads.

    """

    schema: str
    started_at: str
    finished_at: str
    elapsed_seconds: float
    files: int
    bytes: int
    average_bytes_per_second: float
    parallel: int
    max_connections: int
    output_dir: str
    downloads: tuple[FileReport, ...]


class ConfigurationError(ValueError):
    """Indicate invalid downloader configuration."""

    @classmethod
    def transfer_limits(cls) -> ConfigurationError:
        """Build a transfer-limit validation error.

        Returns:
            Result of the operation.

        """
        message: str = (
            "parallel, max_connections, chunk_size, timeout and "
            "bar_width must be positive"
        )
        return cls(message)

    @classmethod
    def sampling(cls) -> ConfigurationError:
        """Build a sampling-configuration validation error.

        Returns:
            Result of the operation.

        """
        return cls(
            "refresh_interval must be positive and speed_alpha in (0, 1]",
        )


class DownloadError(RuntimeError):
    """Indicate that a download cannot be prepared or completed."""

    @classmethod
    def duplicate_destination(cls) -> DownloadError:
        """Build a duplicate-destination error.

        Returns:
            Result of the operation.

        """
        return cls("Destination filenames must be unique")

    @classmethod
    def missing_output(cls) -> DownloadError:
        """Build a missing-output error.

        Returns:
            Result of the operation.

        """
        return cls("One or more downloads did not produce an output file")

    @classmethod
    def invalid_url(cls, *, url: str) -> DownloadError:
        """Build an invalid-URL error.

        Args:
            url: Url.

        Returns:
            Result of the operation.

        """
        message: str = f"Unsupported or invalid URL: {url!r}"
        return cls(message)

    @classmethod
    def invalid_filename(cls, *, url: str) -> DownloadError:
        """Build an invalid-filename error.

        Args:
            url: Url.

        Returns:
            Result of the operation.

        """
        message: str = f"Invalid destination filename for {url!r}"
        return cls(message)

    @classmethod
    def http_status(cls, *, url: str, status: int) -> DownloadError:
        """Build an HTTP-status error.

        Args:
            url: Url.
            status: Status.

        Returns:
            Result of the operation.

        """
        message: str = f"HTTP {status} for {url!r}"
        return cls(message)

    @classmethod
    def too_many_redirects(cls, *, url: str) -> DownloadError:
        """Build a redirect-limit error.

        Args:
            url: Url.

        Returns:
            Result of the operation.

        """
        message: str = f"Too many redirects starting at {url!r}"
        return cls(message)

    @classmethod
    def missing_size(cls, *, url: str) -> DownloadError:
        """Build a missing-size error.

        Args:
            url: Url.

        Returns:
            Result of the operation.

        """
        message: str = f"Server did not expose size for {url!r}"
        return cls(message)

    @classmethod
    def range_unsupported(cls, *, url: str) -> DownloadError:
        """Build a range-protocol error.

        Args:
            url: Url.

        Returns:
            Result of the operation.

        """
        message: str = f"Server stopped honoring byte ranges for {url!r}"
        return cls(message)

    @classmethod
    def incomplete_range(
        cls,
        *,
        start: int,
        end: int,
        filename: str,
    ) -> DownloadError:
        """Build an incomplete-range error.

        Args:
            start: Start.
            end: End.
            filename: Filename.

        Returns:
            Result of the operation.

        """
        message: str = f"Incomplete range {start}-{end} for {filename!r}"
        return cls(message)

    @classmethod
    def incomplete_multi(cls, *, filename: str) -> DownloadError:
        """Build an incomplete multi-range error.

        Args:
            filename: Filename.

        Returns:
            Result of the operation.

        """
        message: str = f"Incomplete multi-range transfer for {filename!r}"
        return cls(message)

    @classmethod
    def incomplete_download(
        cls,
        *,
        url: str,
        expected: int,
        received: int,
    ) -> DownloadError:
        """Build an incomplete sequential-download error.

        Args:
            url: Url.
            expected: Expected.
            received: Received.

        Returns:
            Result of the operation.

        """
        message: str = (
            f"Incomplete download for {url!r}: expected {expected}, "
            f"received {received}"
        )
        return cls(message)


@dataclass(slots=True, kw_only=True)
class RangeTransferState:
    """Bundle one range-worker invocation.

    Attributes:
        remote: Remote.
        task: Task.
        output: Output.
        write_lock: Write lock.
        events: Events.
        completed: Completed.
        completed_lock: Completed lock.
        worker: Worker.

    """

    remote: RemoteFile
    task: RangeTask
    output: BinaryIO
    write_lock: Lock
    events: Queue[ProgressEvent]
    completed: list[tuple[int, int]]
    completed_lock: Lock
    worker: int


@dataclass(frozen=True, slots=True, kw_only=True)
class RenderState:
    """Bundle one dashboard render invocation.

    Attributes:
        views: Views.
        progress: Progress.
        sizes: Sizes.
        files: Files.
        widths: Widths.
        initial: Initial.

    """

    views: list[WorkerView]
    progress: list[int]
    sizes: list[int | None]
    files: tuple[RemoteFile, ...]
    widths: Widths
    initial: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class ActivityState:
    """Bundle one activity-heartbeat update.

    Attributes:
        views: Views.
        progress: Progress.
        sizes: Sizes.
        files: Files.
        instantaneous: Instantaneous.
        average: Average.
        status: Status.

    """

    views: list[WorkerView]
    progress: list[int]
    sizes: list[int | None]
    files: tuple[RemoteFile, ...]
    instantaneous: float
    average: float
    status: str


@dataclass(slots=True, kw_only=True)
class DownloadRunState:
    """Own mutable state for one batch run.

    Attributes:
        files: Files.
        events: Events.
        capacity: Capacity.
        views: Views.
        progress: Progress.
        sizes: Sizes.
        results: Results.
        widths: Widths.
        pending: Pending.
        active: Active.

    """

    files: tuple[RemoteFile, ...]
    events: Queue[ProgressEvent]
    capacity: int
    views: list[WorkerView]
    progress: list[int]
    sizes: list[int | None]
    results: list[Path | None]
    widths: Widths
    pending: list[RemoteFile]
    active: dict[futures.Future[Path], tuple[int, RemoteFile, int]]


@dataclass(frozen=True, slots=True, kw_only=True)
class DownloadOptions:
    """Configure transfer, rendering, reporting, and timing behavior.

    Attributes:
        chunk_size: Chunk size.
        timeout: Timeout.
        bar_width: Bar width.
        refresh_interval: Refresh interval.
        speed_alpha: Speed alpha.
        activity: Activity.
        report: Report.
        clock: Clock.

    """

    chunk_size: int = 256 * 1024
    timeout: float = 30.0
    bar_width: int = 30
    refresh_interval: float = 0.1
    speed_alpha: float = 0.25
    activity: bool = False
    report: Path | str | None = None
    clock: Clock = monotonic


class DownloadManager:
    """Download HTTP resources concurrently.

    Attributes:
        DEFAULT_PARALLEL: Default parallel.
        DEFAULT_MAX_CONNECTIONS: Default max connections.
        MIN_RANGE_SIZE: Min range size.
        DEFAULT_CHUNK_SIZE: Default chunk size.
        DEFAULT_TIMEOUT: Default timeout.
        DEFAULT_BAR_WIDTH: Default bar width.
        DEFAULT_REFRESH_INTERVAL: Default refresh interval.
        DEFAULT_SPEED_ALPHA: Default speed alpha.
        HTTP_ERROR_MIN: Lowest HTTP status treated as an error.
        HTTP_PARTIAL: HTTP status required for range responses.
        BYTES_PER_KIB: Binary byte-unit scaling factor.
        HTTP_ERROR_MIN: Http error min.
        HTTP_PARTIAL: Http partial.
        BYTES_PER_KIB: Bytes per kib.

    """

    DEFAULT_PARALLEL: ClassVar[int] = 5
    DEFAULT_MAX_CONNECTIONS: ClassVar[int] = 5
    MIN_RANGE_SIZE: ClassVar[int] = 1 << 20
    DEFAULT_CHUNK_SIZE: ClassVar[int] = 256 * 1024
    DEFAULT_TIMEOUT: ClassVar[float] = 30.0
    DEFAULT_BAR_WIDTH: ClassVar[int] = 30
    DEFAULT_REFRESH_INTERVAL: ClassVar[float] = 0.1
    DEFAULT_SPEED_ALPHA: ClassVar[float] = 0.25
    HTTP_ERROR_MIN: ClassVar[int] = 400
    HTTP_PARTIAL: ClassVar[int] = 206
    BYTES_PER_KIB: ClassVar[float] = 1024.0

    def __init__(
        self,
        *,
        output_dir: Path | str = ".",
        parallel: int = DEFAULT_PARALLEL,
        max_connections: int = DEFAULT_MAX_CONNECTIONS,
        options: DownloadOptions | None = None,
    ) -> None:
        """Initialize the manager.

        Args:
            output_dir: Output dir.
            parallel: Parallel.
            max_connections: Max connections.
            options: Options.

        Raises:
            ConfigurationError.transfer_limits: On invalid transfer limits.
            ConfigurationError.sampling: If the operation cannot complete.

        """
        settings: DownloadOptions = options or DownloadOptions()
        if (
            parallel <= 0
            or max_connections <= 0
            or settings.chunk_size <= 0
            or (settings.timeout <= 0.0)
            or (settings.bar_width <= 0)
        ):
            raise ConfigurationError.transfer_limits()
        if (
            settings.refresh_interval <= 0.0
            or not 0.0 < settings.speed_alpha <= 1.0
        ):
            raise ConfigurationError.sampling()
        self._output_dir: Path = Path(output_dir)
        self._parallel: int = parallel
        self._max_connections: int = max_connections
        self._chunk_size: int = settings.chunk_size
        self._timeout: float = settings.timeout
        self._bar_width: int = settings.bar_width
        self._refresh_interval: float = settings.refresh_interval
        self._speed_alpha: float = settings.speed_alpha
        self._activity: bool = settings.activity
        self._report_path: Path | None = (
            Path(settings.report) if settings.report is not None else None
        )
        self._clock: Clock = settings.clock
        self._json: str = ""
        self._started_wall: datetime | None = None
        self._started_clock: float = 0.0
        self._file_started: dict[int, float] = {}
        self._domain_samples: dict[str, dict[int, DomainSample]] = {}
        self._domain_lock: Lock = Lock()
        self._ansi: bool = (
            stdout.isatty()
            and "NO_COLOR" not in environ
            and (environ.get("TERM", "").lower() != "dumb")
        )
        locale: str = (
            environ.get("LC_ALL")
            or environ.get("LC_CTYPE")
            or environ.get("LANG", "")
        )
        self._unicode: bool = stdout.isatty() and locale.upper() not in {
            "C",
            "POSIX",
        }

    @property
    def json(self) -> str:
        """Return the final report serialized as JSON.

        Returns:
            Result of the operation.

        """
        return self._json

    def download(self, *, links: Sequence[str | Download]) -> tuple[Path, ...]:
        """Download all links with bounded file and connection concurrency.

        Args:
            links: Links.

        Returns:
            Result of the operation.

        Raises:
            DownloadError.duplicate_destination: On duplicate filenames.
            DownloadError.missing_output: If the operation cannot complete.

        """
        if not links:
            self._json = self._serialize_report(
                files=(),
                paths=(),
                elapsed=0.0,
            )
            return ()
        self._started_wall = datetime.now(tz=UTC)
        self._started_clock = self._clock()
        self._file_started.clear()
        self._output_dir.mkdir(parents=True, exist_ok=True)
        files: tuple[RemoteFile, ...] = tuple(
            (
                self._inspect(
                    download=item
                    if isinstance(item, Download)
                    else Download(url=item),
                    index=index,
                )
                for index, item in enumerate(iterable=links)
            ),
        )
        if len({item.filename for item in files}) != len(files):
            raise DownloadError.duplicate_destination()
        capacity: int = min(self._parallel, self._max_connections, len(files))
        state: DownloadRunState = DownloadRunState(
            files=files,
            events=Queue(),
            capacity=capacity,
            views=[WorkerView() for _ in range(capacity)],
            progress=[0 for _ in files],
            sizes=[file.size for file in files],
            results=[None for _ in files],
            widths=self._widths(files=files),
            pending=list(files),
            active={},
        )
        try:
            self._run_transfers(state=state)
        finally:
            stdout.write(Ansi.RESET if self._ansi else "")
            stdout.flush()
        if any(path is None for path in state.results):
            raise DownloadError.missing_output()
        paths: tuple[Path, ...] = tuple(
            path for path in state.results if path is not None
        )
        elapsed: float = max(0.0, self._clock() - self._started_clock)
        self._json = self._serialize_report(
            files=files,
            paths=paths,
            elapsed=elapsed,
        )
        if self._report_path is not None:
            self._atomic_text(path=self._report_path, text=self._json + "\n")
        if self._activity:
            self._write_activity(
                state=ActivityState(
                    views=[],
                    progress=state.progress,
                    sizes=state.sizes,
                    files=files,
                    instantaneous=0.0,
                    average=sum(state.progress) / elapsed
                    if elapsed > 0.0
                    else 0.0,
                    status="completed",
                ),
            )
        return paths

    @classmethod
    def _require_success(cls, *, url: str, status: int) -> None:
        """Reject an error response before its body can be saved.

        Args:
            url: Requested URL.
            status: HTTP status of the response.

        Raises:
            DownloadError.http_status: When the status is an HTTP error.

        """
        if status >= cls.HTTP_ERROR_MIN:
            raise DownloadError.http_status(url=url, status=status)

    @staticmethod
    def _bytes(*, value: int) -> str:
        """Format bytes using IEC units.

        Args:
            value: Value.

        Returns:
            Result of the operation.

        Raises:
            AssertionError: If the operation cannot complete.

        """
        return format_bytes(value=value)

    @staticmethod
    def _speed(*, value: float) -> str:
        """Format transfer speed.

        Args:
            value: Value.

        Returns:
            Result of the operation.

        """
        return format_speed(value=value)

    @staticmethod
    def _finish_completed(*, state: DownloadRunState) -> bool:
        """Collect completed file futures and release their rows.

        Args:
            state: State.

        Returns:
            Result of the operation.

        """
        completed: tuple[futures.Future[Path], ...] = tuple(
            future for future in state.active if future.done()
        )
        for future in completed:
            slot, remote, _ = state.active.pop(future)
            state.results[remote.index] = future.result()
            state.views[slot] = WorkerView()
        return bool(completed)

    @staticmethod
    def _merge_ranges(
        *,
        ranges: list[tuple[int, int]],
    ) -> tuple[tuple[int, int], ...]:
        """Merge inclusive byte intervals into canonical sorted intervals.

        Args:
            ranges: Ranges.

        Returns:
            Result of the operation.

        """
        if not ranges:
            return ()
        ordered: list[tuple[int, int]] = sorted(ranges)
        merged: list[tuple[int, int]] = [ordered[0]]
        for start, end in ordered[1:]:
            previous_start: int
            previous_end: int
            previous_start, previous_end = merged[-1]
            if start <= previous_end + 1:
                merged[-1] = (previous_start, max(previous_end, end))
            else:
                merged.append((start, end))
        return tuple(merged)

    @staticmethod
    def _covered_bytes(*, ranges: tuple[tuple[int, int], ...]) -> int:
        """Return bytes covered by inclusive canonical intervals.

        Args:
            ranges: Ranges.

        Returns:
            Result of the operation.

        """
        return sum((end - start + 1 for start, end in ranges))

    @staticmethod
    def _split_ranges(*, size: int, count: int) -> tuple[tuple[int, int], ...]:
        """Split a file into near-equal contiguous inclusive ranges.

        Args:
            size: Size.
            count: Count.

        Returns:
            Result of the operation.

        """
        actual: int = min(max(1, count), size)
        base: int
        extra: int
        base, extra = divmod(size, actual)
        cursor: int = 0
        result: list[tuple[int, int]] = []
        for index in range(actual):
            length: int = base + (1 if index < extra else 0)
            result.append((cursor, cursor + length - 1))
            cursor += length
        return tuple(result)

    @staticmethod
    def _domain(*, remote: RemoteFile) -> str:
        """Return normalized network domain for a remote resource.

        Args:
            remote: Remote.

        Returns:
            Result of the operation.

        """
        return (urlparse(url=remote.download.url).hostname or "").lower()

    @staticmethod
    def _write(*, output: BinaryIO, chunk: bytes) -> None:
        """Write one received chunk.

        Args:
            output: Output.
            chunk: Chunk.

        """
        output.write(chunk)

    @staticmethod
    def _progress_key(view: WorkerView) -> float:
        """Return sortable completion for one active file.

        Args:
            view: View.

        Returns:
            Result of the operation.

        """
        return view.downloaded / view.size if view.size else -1.0

    @staticmethod
    def _atomic_text(*, path: Path, text: str) -> None:
        """Atomically replace a UTF-8 text file.

        Args:
            path: Path.
            text: Text.

        """
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary: Path = path.with_name(name=f".{path.name}.tmp")
        temporary.write_text(data=text, encoding="utf-8")
        temporary.replace(target=path)

    @staticmethod
    def _duration(*, seconds: float | None) -> str:
        """Format an ETA.

        Args:
            seconds: Seconds.

        Returns:
            Result of the operation.

        """
        return format_duration(seconds=seconds)

    def _run_transfers(self, *, state: DownloadRunState) -> None:
        """Execute one bounded batch run.

        Args:
            state: State.

        """
        self._render_run(state=state, initial=True)
        with futures.ThreadPoolExecutor(
            max_workers=state.capacity,
            thread_name_prefix="file",
        ) as executor:
            while state.pending or state.active:
                self._start_pending(state=state, executor=executor)
                self._drain_events(
                    events=state.events,
                    views=state.views,
                    progress=state.progress,
                    sizes=state.sizes,
                )
                completed: bool = self._finish_completed(state=state)
                self._render_run(state=state, initial=False)
                if not completed:
                    sleep(self._refresh_interval)
            self._drain_events(
                events=state.events,
                views=state.views,
                progress=state.progress,
                sizes=state.sizes,
            )
            self._render_run(state=state, initial=False)

    def _render_run(self, *, state: DownloadRunState, initial: bool) -> None:
        """Render current batch state.

        Args:
            state: State.
            initial: Initial.

        """
        self._render(
            state=RenderState(
                views=state.views,
                progress=state.progress,
                sizes=state.sizes,
                files=state.files,
                widths=state.widths,
                initial=initial,
            ),
        )

    def _start_pending(
        self,
        *,
        state: DownloadRunState,
        executor: futures.ThreadPoolExecutor,
    ) -> None:
        """Fill currently free file-worker slots.

        Args:
            state: State.
            executor: Executor.

        """
        free_slots: list[int] = [
            slot
            for slot in range(state.capacity)
            if all((owner != slot for owner, _, _ in state.active.values()))
        ]
        while state.pending and free_slots:
            slot: int = free_slots.pop(0)
            state.pending.sort(key=lambda file: file.size, reverse=True)
            remote: RemoteFile = state.pending.pop(0)
            active_files: tuple[RemoteFile, ...] = (
                remote,
                *(item for _, item, _ in state.active.values()),
            )
            allocation: dict[int, int] = self._connection_allocation(
                files=active_files,
                progress=state.progress,
            )
            used: int = sum(
                (connections for _, _, connections in state.active.values()),
            )
            future_slots: int = min(
                len(state.pending),
                max(0, state.capacity - len(state.active) - 1),
            )
            available: int = max(
                1,
                self._max_connections - used - future_slots,
            )
            desired: int = allocation.get(remote.index, 1)
            connections: int = max(1, min(desired, available))
            if connections <= 1 or not remote.range_supported:
                connections = 1
                future: futures.Future[Path] = executor.submit(
                    self._transfer,
                    worker=slot,
                    remote=remote,
                    events=state.events,
                )
            else:
                future = executor.submit(
                    self._transfer_multi,
                    worker=slot,
                    remote=remote,
                    connections=connections,
                    events=state.events,
                )
            state.active[future] = (slot, remote, connections)
            self._file_started[remote.index] = self._clock()

    def _drain_events(
        self,
        *,
        events: Queue[ProgressEvent],
        views: list[WorkerView],
        progress: list[int],
        sizes: list[int | None],
    ) -> None:
        """Consume all currently queued worker events.

        Args:
            events: Events.
            views: Views.
            progress: Progress.
            sizes: Sizes.

        """
        while True:
            try:
                event: ProgressEvent = events.get_nowait()
            except Empty:
                return
            if (
                event.phase == "size"
                and event.file_index not in self._file_started
            ):
                self._file_started[event.file_index] = self._clock()
            views[event.worker] = WorkerView(
                file_index=event.file_index,
                filename=event.filename,
                size=event.size,
                downloaded=event.downloaded,
                speed=event.speed,
                done=event.done,
                phase=event.phase,
                intervals=event.intervals,
            )
            progress[event.file_index] = event.downloaded
            sizes[event.file_index] = event.size

    def _inspect(self, *, download: Download, index: int) -> RemoteFile:
        """Resolve remote metadata.

        Args:
            download: Download.
            index: Index.

        Returns:
            Result of the operation.

        Raises:
            DownloadError.invalid_url: If the operation cannot complete.
            DownloadError.invalid_filename: If the operation cannot complete.
            DownloadError.http_status: If the operation cannot complete.

        """
        parsed: ParseResult = urlparse(url=download.url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise DownloadError.invalid_url(url=download.url)
        filename: str = (
            download.filename
            or PurePosixPath(unquote(string=parsed.path)).name
        )
        if (
            not filename
            or filename in {".", ".."}
            or "/" in filename
            or ("\\" in filename)
            or ("\x00" in filename)
        ):
            raise DownloadError.invalid_filename(url=download.url)
        request: HttpRequest = HttpRequest(
            url=download.url,
            method="HEAD",
            headers={
                "User-Agent": "Python-DownloadManager/3.0",
                **dict(download.headers),
            },
        )
        range_supported: bool = False
        with HttpSession(request=request, timeout=self._timeout) as response:
            if response.status in {400, 403, 405, 501}:
                return RemoteFile(
                    index=index,
                    download=download,
                    size=self._inspect_with_range(download=download),
                    filename=filename,
                    range_supported=True,
                )
            if response.status >= self.HTTP_ERROR_MIN:
                raise DownloadError.http_status(
                    url=download.url,
                    status=response.status,
                )
            value: str | None = response.headers.get("Content-Length")
            range_supported = (
                response.headers.get("Accept-Ranges", "").lower() == "bytes"
            )
            if value is None or not value.isdecimal() or int(value) <= 0:
                return RemoteFile(
                    index=index,
                    download=download,
                    size=self._inspect_with_range(download=download),
                    filename=filename,
                    range_supported=True,
                )
            size: int = int(value)
        return RemoteFile(
            index=index,
            download=download,
            size=size,
            filename=filename,
            range_supported=range_supported,
        )

    def _inspect_with_range(self, *, download: Download) -> int:
        """Resolve size using a ranged GET.

        Args:
            download: Download.

        Returns:
            Result of the operation.

        Raises:
            DownloadError.missing_size: If the operation cannot complete.

        """
        request: HttpRequest = HttpRequest(
            url=download.url,
            method="GET",
            headers={
                "Range": "bytes=0-0",
                "User-Agent": "Python-DownloadManager/3.0",
                **dict(download.headers),
            },
        )
        with HttpSession(request=request, timeout=self._timeout) as response:
            self._require_success(url=download.url, status=response.status)
            content_range: str | None = response.headers.get("Content-Range")
            if content_range and "/" in content_range:
                value: str = content_range.rsplit(sep="/", maxsplit=1)[1]
                if value.isdecimal() and int(value) > 0:
                    return int(value)
            length: str | None = response.headers.get("Content-Length")
            if length is None or not length.isdecimal() or int(length) <= 0:
                raise DownloadError.missing_size(url=download.url)
            return int(length)

    def _learn_domain(
        self,
        *,
        remote: RemoteFile,
        connections: int,
        bytes_per_second: float,
    ) -> None:
        """Update the runtime domain throughput model with an EMA sample.

        Args:
            remote: Remote.
            connections: Connections.
            bytes_per_second: Bytes per second.

        """
        if bytes_per_second <= 0.0:
            return
        domain: str = self._domain(remote=remote)
        with self._domain_lock:
            observations: dict[int, DomainSample] = (
                self._domain_samples.setdefault(domain, {})
            )
            previous: DomainSample | None = observations.get(connections)
            learned: float = (
                bytes_per_second
                if previous is None
                else self._speed_alpha * bytes_per_second
                + (1.0 - self._speed_alpha) * previous.bytes_per_second
            )
            observations[connections] = DomainSample(
                connections=connections,
                bytes_per_second=learned,
                samples=1 if previous is None else previous.samples + 1,
            )

    def _domain_weight(self, *, remote: RemoteFile, connections: int) -> float:
        """Predict aggregate throughput for a domain at a connection count.

        Args:
            remote: Remote.
            connections: Connections.

        Returns:
            Result of the operation.

        """
        domain: str = self._domain(remote=remote)
        with self._domain_lock:
            observations: dict[int, DomainSample] = dict(
                self._domain_samples.get(domain, {}),
            )
        exact: DomainSample | None = observations.get(connections)
        if exact is not None:
            return exact.bytes_per_second
        if observations:
            nearest_count: int = min(
                observations,
                key=lambda count: abs(count - connections),
            )
            nearest: float = observations[nearest_count].bytes_per_second
            ratio: float = connections / nearest_count
            return (
                nearest * (1.0 + max(0.0, ratio - 1.0) * 0.65)
                if ratio >= 1.0
                else nearest * ratio
            )
        return 1.0 * (1.0 + 0.72 * (connections - 1) ** 0.78)

    def _connection_allocation(
        self,
        *,
        files: tuple[RemoteFile, ...],
        progress: Sequence[int] | None = None,
    ) -> dict[int, int]:
        """Allocate connections greedily to maximize predicted ETA reduction.

        Args:
            files: Files.
            progress: Progress.

        Returns:
            Result of the operation.

        """
        eligible: list[RemoteFile] = [file for file in files if file.size > 0][
            : min(self._parallel, self._max_connections)
        ]
        allocation: dict[int, int] = {file.index: 1 for file in eligible}
        remaining_connections: int = self._max_connections - len(eligible)
        while remaining_connections > 0 and eligible:
            best: RemoteFile | None = None
            best_gain: float = 0.0
            for file in eligible:
                size: int = file.size or 0
                downloaded: int = (
                    progress[file.index] if progress is not None else 0
                )
                remaining_bytes: int = max(0, size - downloaded)
                current_connections: int = allocation[file.index]
                if (
                    remaining_bytes // (current_connections + 1)
                    < self.MIN_RANGE_SIZE
                ):
                    continue
                current_speed: float = self._domain_weight(
                    remote=file,
                    connections=current_connections,
                )
                next_speed: float = self._domain_weight(
                    remote=file,
                    connections=current_connections + 1,
                )
                current_eta: float = remaining_bytes / max(
                    current_speed,
                    1e-09,
                )
                next_eta: float = remaining_bytes / max(next_speed, 1e-09)
                gain: float = current_eta - next_eta
                if gain > best_gain:
                    best = file
                    best_gain = gain
            if best is None:
                break
            allocation[best.index] += 1
            remaining_connections -= 1
        return allocation

    def _transfer_range(self, *, state: RangeTransferState) -> int:
        """Transfer one HTTP byte range into its destination offset.

        Args:
            state: State.

        Returns:
            Result of the operation.

        Raises:
            DownloadError.incomplete_range: If the operation cannot complete.
            DownloadError.range_unsupported: If the operation cannot complete.

        """
        remote, task, output = (state.remote, state.task, state.output)
        write_lock: Lock = state.write_lock
        events: Queue[ProgressEvent] = state.events
        completed, completed_lock = (state.completed, state.completed_lock)
        worker: int = state.worker
        request: HttpRequest = HttpRequest(
            url=remote.download.url,
            method="GET",
            headers={
                "User-Agent": "Python-DownloadManager/3.0",
                **dict(remote.download.headers),
                "Range": f"bytes={task.start}-{task.end}",
                "Accept-Encoding": "identity",
            },
        )
        cursor: int = task.start
        sampled_at: float = self._clock()
        sampled_bytes: int = 0
        speed: float = 0.0
        with HttpSession(request=request, timeout=self._timeout) as response:
            content_range: str | None = response.headers.get("Content-Range")
            if response.status != self.HTTP_PARTIAL or content_range is None:
                raise DownloadError.range_unsupported(url=remote.download.url)
            while cursor <= task.end:
                chunk: bytes = HTTPResponse.read(
                    response,
                    min(self._chunk_size, task.end - cursor + 1),
                )
                if not chunk:
                    break
                with write_lock:
                    output.seek(cursor)
                    output.write(chunk)
                cursor += len(chunk)
                now: float = self._clock()
                elapsed: float = now - sampled_at
                if elapsed >= self._refresh_interval:
                    sample: float = (
                        cursor - task.start - sampled_bytes
                    ) / elapsed
                    speed = (
                        sample
                        if speed == 0.0
                        else self._speed_alpha * sample
                        + (1.0 - self._speed_alpha) * speed
                    )
                    sampled_bytes = cursor - task.start
                    sampled_at = now
                    with completed_lock:
                        intervals: tuple[tuple[int, int], ...] = (
                            self._merge_ranges(
                                ranges=[*completed, (task.start, cursor - 1)],
                            )
                        )
                    events.put(
                        item=ProgressEvent(
                            worker=worker,
                            file_index=remote.index,
                            filename=remote.filename,
                            size=remote.size,
                            downloaded=self._covered_bytes(ranges=intervals),
                            speed=speed,
                            done=False,
                            phase="download",
                            intervals=intervals,
                        ),
                    )
        if cursor != task.end + 1:
            raise DownloadError.incomplete_range(
                start=task.start,
                end=task.end,
                filename=remote.filename,
            )
        with completed_lock:
            completed.append((task.start, task.end))
        return task.end - task.start + 1

    def _transfer_multi(
        self,
        *,
        worker: int,
        remote: RemoteFile,
        connections: int,
        events: Queue[ProgressEvent],
    ) -> Path:
        """Transfer a known-size range-capable file using concurrent ranges.

        Args:
            worker: Worker.
            remote: Remote.
            connections: Connections.
            events: Events.

        Returns:
            Result of the operation.

        Raises:
            DownloadError.incomplete_multi: If the operation cannot complete.

        """
        destination: Path = self._output_dir / remote.filename
        temporary: Path = destination.with_name(
            name=f".{destination.name}.part",
        )
        ranges: tuple[tuple[int, int], ...] = self._split_ranges(
            size=remote.size,
            count=connections,
        )
        write_lock: Lock = Lock()
        completed_lock: Lock = Lock()
        completed: list[tuple[int, int]] = []
        events.put(
            item=ProgressEvent(
                worker=worker,
                file_index=remote.index,
                filename=remote.filename,
                size=remote.size,
                downloaded=0,
                speed=0.0,
                done=False,
                phase="download",
                intervals=(),
            ),
        )
        transfer_started: float = self._clock()
        try:
            with temporary.open(mode="w+b") as output:
                output.truncate(remote.size)
                with futures.ThreadPoolExecutor(
                    max_workers=len(ranges),
                    thread_name_prefix=f"range-{remote.index}",
                ) as executor:
                    range_futures: tuple[futures.Future[int], ...] = tuple(
                        (
                            executor.submit(
                                self._transfer_range,
                                state=RangeTransferState(
                                    remote=remote,
                                    task=RangeTask(
                                        file_index=remote.index,
                                        start=start,
                                        end=end,
                                    ),
                                    output=output,
                                    write_lock=write_lock,
                                    events=events,
                                    completed=completed,
                                    completed_lock=completed_lock,
                                    worker=worker,
                                ),
                            )
                            for start, end in ranges
                        ),
                    )
                    for future in futures.as_completed(fs=range_futures):
                        future.result()
            final_ranges: tuple[tuple[int, int], ...] = self._merge_ranges(
                ranges=completed,
            )
            if self._covered_bytes(ranges=final_ranges) != remote.size:
                raise DownloadError.incomplete_multi(filename=remote.filename)
            temporary.replace(target=destination)
            elapsed: float = max(1e-09, self._clock() - transfer_started)
            self._learn_domain(
                remote=remote,
                connections=len(ranges),
                bytes_per_second=remote.size / elapsed,
            )
            events.put(
                item=ProgressEvent(
                    worker=worker,
                    file_index=remote.index,
                    filename=remote.filename,
                    size=remote.size,
                    downloaded=remote.size,
                    speed=0.0,
                    done=True,
                    phase="done",
                    intervals=final_ranges,
                ),
            )
        except (DownloadError, OSError):
            temporary.unlink(missing_ok=True)
            raise
        return destination

    def _transfer(
        self,
        *,
        worker: int,
        remote: RemoteFile,
        events: Queue[ProgressEvent],
    ) -> Path:
        """Transfer one file from a worker thread.

        Args:
            worker: Worker.
            remote: Remote.
            events: Events.

        Returns:
            Result of the operation.

        Raises:
            DownloadError.incomplete_download: On incomplete transfer.

        """
        destination: Path = self._output_dir / remote.filename
        temporary: Path = destination.with_name(
            name=f".{destination.name}.part",
        )
        request: HttpRequest = HttpRequest(
            url=remote.download.url,
            method="GET",
            headers={
                "User-Agent": "Python-DownloadManager/3.0",
                **dict(remote.download.headers),
            },
        )
        sampled_at: float = self._clock()
        sampled_bytes: int = 0
        downloaded: int = 0
        speed: float = 0.0
        last_event: float = sampled_at - self._refresh_interval
        events.put(
            item=ProgressEvent(
                worker=worker,
                file_index=remote.index,
                filename=remote.filename,
                size=remote.size,
                downloaded=0,
                speed=0.0,
                done=False,
                phase="download",
            ),
        )
        try:
            with (
                HttpSession(
                    request=request,
                    timeout=self._timeout,
                ) as response,
                temporary.open(mode="wb") as output,
            ):
                self._require_success(
                    url=remote.download.url,
                    status=response.status,
                )
                while chunk := HTTPResponse.read(response, self._chunk_size):
                    self._write(output=output, chunk=chunk)
                    downloaded += len(chunk)
                    now: float = self._clock()
                    elapsed: float = now - sampled_at
                    if elapsed > 0.0:
                        current: float = (downloaded - sampled_bytes) / elapsed
                        speed = (
                            current
                            if speed == 0.0
                            else self._speed_alpha * current
                            + (1.0 - self._speed_alpha) * speed
                        )
                        sampled_at, sampled_bytes = (now, downloaded)
                    if now - last_event >= self._refresh_interval:
                        events.put(
                            item=ProgressEvent(
                                worker=worker,
                                file_index=remote.index,
                                filename=remote.filename,
                                size=remote.size,
                                downloaded=downloaded,
                                speed=speed,
                                done=False,
                                phase="download",
                            ),
                        )
                        last_event = now
            if downloaded != remote.size:
                raise DownloadError.incomplete_download(
                    url=remote.download.url,
                    expected=remote.size,
                    received=downloaded,
                )
            elapsed_total: float = max(1e-09, self._clock() - sampled_at)
            self._learn_domain(
                remote=remote,
                connections=1,
                bytes_per_second=downloaded / elapsed_total,
            )
            temporary.replace(target=destination)
            events.put(
                item=ProgressEvent(
                    worker=worker,
                    file_index=remote.index,
                    filename=remote.filename,
                    size=remote.size,
                    downloaded=downloaded,
                    speed=speed,
                    done=True,
                    phase="done",
                ),
            )
        except (DownloadError, OSError):
            temporary.unlink(missing_ok=True)
            raise
        return destination

    def _widths(self, *, files: tuple[RemoteFile, ...]) -> Widths:
        """Calculate fixed visible column widths.

        Args:
            files: Files.

        Returns:
            Result of the operation.

        """
        return widths_for(
            labels=tuple(item.filename for item in files),
            sizes=tuple(item.size for item in files),
            workers=self._parallel,
        )

    def _render(self, *, state: RenderState) -> None:
        """Render a terminal-responsive dashboard.

        Args:
            state: State.

        """
        views, progress, sizes = (state.views, state.progress, state.sizes)
        files, widths, initial = (state.files, state.widths, state.initial)
        known_sizes: tuple[int, ...] = tuple(
            size for size in sizes if size is not None
        )
        total: int | None = (
            sum(known_sizes) if len(known_sizes) == len(files) else None
        )
        downloaded: int = sum(progress)
        instantaneous: float = sum(
            view.speed
            for view in views
            if view.file_index is not None and (not view.done)
        )
        elapsed: float = max(0.0, self._clock() - self._started_clock)
        average: float = downloaded / elapsed if elapsed > 0.0 else 0.0
        active: list[WorkerView] = sorted(
            (
                view
                for view in views
                if view.file_index is not None and (not view.done)
            ),
            key=self._progress_key,
            reverse=True,
        )
        capacity: int = min(self._parallel, self._max_connections, len(files))
        tracks: tuple[ProgressTrack, ...] = tuple(
            ProgressTrack(
                index=view.file_index or 0,
                name=view.filename,
                size=view.size,
                done=view.downloaded,
                speed=view.speed,
                active=True,
                indeterminate=view.size is None or view.phase == "size",
                intervals=view.intervals,
            )
            for view in active
        )
        self._bar_width = render_dashboard(
            board=RenderBoard(
                aggregate_done=downloaded,
                aggregate_total=total,
                instantaneous=instantaneous,
                average=average,
                tracks=tracks,
                capacity=capacity,
                initial=initial,
            ),
            style=DashboardStyle(
                ansi=self._ansi,
                unicode=self._unicode,
                bar_width=self._bar_width,
                refresh_interval=self._refresh_interval,
                clock=self._clock,
            ),
            stream=stdout,
            columns=max(40, get_terminal_size(fallback=(120, 24)).columns - 1),
            base=widths,
        )
        if self._activity:
            self._write_activity(
                state=ActivityState(
                    views=active,
                    progress=progress,
                    sizes=sizes,
                    files=files,
                    instantaneous=instantaneous,
                    average=average,
                    status="running",
                ),
            )

    def _responsive_widths(self, *, base: Widths, columns: int) -> Widths:
        """Adapt label and progress bar widths to the current terminal width.

        Args:
            base: Base.
            columns: Columns.

        Returns:
            Result of the operation.

        """
        responsive: Widths
        responsive, self._bar_width = responsive_widths(
            base=base,
            columns=columns,
            bar_width=self.DEFAULT_BAR_WIDTH,
        )
        return responsive

    def _speed_row(
        self,
        *,
        instantaneous: float,
        average: float,
        widths: Widths,
    ) -> str:
        """Render instantaneous and average throughput on an independent row.

        Args:
            instantaneous: Instantaneous.
            average: Average.
            widths: Widths.

        Returns:
            Result of the operation.

        """
        return speed_row(
            instantaneous=instantaneous,
            average=average,
            widths=widths,
            ansi=self._ansi,
        )

    def _row(self, *, state: RowState) -> str:
        """Format one ANSI-aware fixed-column row.

        Args:
            state: State.

        Returns:
            Result of the operation.

        """
        return row(
            state=state,
            ansi=self._ansi,
            unicode=self._unicode,
            bar_width=self._bar_width,
        )

    def _bar(self, *, state: BarState) -> str:
        """Build a determinate or animated indeterminate progress bar.

        Args:
            state: State.

        Returns:
            Result of the operation.

        """
        return bar(
            state=state,
            ansi=self._ansi,
            unicode=self._unicode,
            bar_width=self._bar_width,
        )

    def _paint(self, *, text: str, style: str) -> str:
        """Apply ANSI style when supported.

        Args:
            text: Text.
            style: Style.

        Returns:
            Result of the operation.

        """
        return paint(text=text, style=style, ansi=self._ansi)

    def _serialize_report(
        self,
        *,
        files: tuple[RemoteFile, ...],
        paths: tuple[Path, ...],
        elapsed: float,
    ) -> str:
        """Serialize the final typed report.

        Args:
            files: Files.
            paths: Paths.
            elapsed: Elapsed.

        Returns:
            Result of the operation.

        """
        finished: datetime = datetime.now(tz=UTC)
        started: datetime = self._started_wall or finished
        reports: tuple[FileReport, ...] = tuple(
            (
                FileReport(
                    url=file.download.url,
                    filename=file.filename,
                    path=str(object=path),
                    bytes=path.stat().st_size,
                    elapsed_seconds=max(
                        0.0,
                        self._clock()
                        - self._file_started.get(
                            file.index,
                            self._started_clock,
                        ),
                    ),
                    average_bytes_per_second=path.stat().st_size
                    / max(
                        1e-06,
                        self._clock()
                        - self._file_started.get(
                            file.index,
                            self._started_clock,
                        ),
                    ),
                )
                for file, path in zip(files, paths, strict=True)
            ),
        )
        report: DownloadReport = DownloadReport(
            schema="arach-report/v1",
            started_at=started.isoformat(),
            finished_at=finished.isoformat(),
            elapsed_seconds=elapsed,
            files=len(files),
            bytes=sum(item.bytes for item in reports),
            average_bytes_per_second=sum(item.bytes for item in reports)
            / elapsed
            if elapsed > 0.0
            else 0.0,
            parallel=self._parallel,
            max_connections=self._max_connections,
            output_dir=str(object=self._output_dir.resolve()),
            downloads=reports,
        )
        return dumps(
            obj=asdict(obj=report),
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )

    def _write_activity(self, *, state: ActivityState) -> None:
        """Atomically update the activity heartbeat.

        Args:
            state: State.

        """
        views, progress, sizes = (state.views, state.progress, state.sizes)
        files: tuple[RemoteFile, ...] = state.files
        instantaneous, average, status = (
            state.instantaneous,
            state.average,
            state.status,
        )
        elapsed: float = max(0.0, self._clock() - self._started_clock)
        active_indices: set[int] = {
            view.file_index for view in views if view.file_index is not None
        }
        payload: dict[str, object] = {
            "schema": "arach-activity/v1",
            "heartbeat": datetime.now(tz=UTC).isoformat(),
            "status": status,
            "pid": getpid(),
            "parallel": self._parallel,
            "max_connections": self._max_connections,
            "connection_policy": (
                "one-per-active-file-then-greedy-predicted-eta-reduction"
            ),
            "elapsed_seconds": elapsed,
            "domain_weights": {
                domain: {
                    str(object=connections): {
                        "bytes_per_second": sample.bytes_per_second,
                        "samples": sample.samples,
                    }
                    for connections, sample in sorted(samples.items())
                }
                for domain, samples in sorted(self._domain_samples.items())
            },
            "speed": {
                "instant_bytes_per_second": instantaneous,
                "average_bytes_per_second": average,
            },
            "summary": {
                "files": len(files),
                "active": len(active_indices),
                "completed": sum(
                    (
                        1
                        for index, size in enumerate(iterable=sizes)
                        if size is not None and progress[index] >= size
                    ),
                ),
                "queued": max(
                    0,
                    len(files)
                    - len(active_indices)
                    - sum(
                        (
                            1
                            for index, size in enumerate(iterable=sizes)
                            if size is not None and progress[index] >= size
                        ),
                    ),
                ),
                "downloaded_bytes": sum(progress),
                "total_bytes": sum(size for size in sizes if size is not None)
                if all(size is not None for size in sizes)
                else None,
            },
            "files": [
                {
                    "index": file.index,
                    "url": file.download.url,
                    "filename": file.filename,
                    "phase": next(
                        (
                            view.phase
                            for view in views
                            if view.file_index == file.index
                        ),
                        "completed"
                        if (total := sizes[file.index]) is not None
                        and progress[file.index] >= total
                        else "queued",
                    ),
                    "downloaded_bytes": progress[file.index],
                    "total_bytes": sizes[file.index],
                    "progress": progress[file.index] / total
                    if (total := sizes[file.index])
                    else None,
                    "speed_bytes_per_second": next(
                        (
                            view.speed
                            for view in views
                            if view.file_index == file.index
                        ),
                        0.0,
                    ),
                    "ranges": [
                        {"start": start, "end": end}
                        for view in views
                        if view.file_index == file.index
                        for start, end in view.intervals
                    ],
                }
                for file in files
            ],
        }
        self._atomic_text(
            path=self._output_dir / "@activity.json",
            text=dumps(
                obj=payload,
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )
            + "\n",
        )
