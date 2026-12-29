# Copyright (c) 2026 Project contributors.
"""Behavioral tests for Arach."""

from __future__ import annotations

from contextlib import contextmanager, redirect_stdout
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler
from io import StringIO
from json import loads
from os import terminal_size
from queue import Queue
from re import Match, fullmatch
from socketserver import ThreadingTCPServer
from threading import Thread
from typing import TYPE_CHECKING, ClassVar, Final, TypedDict, Unpack, final

import pytest

from tools.arach import cli as cli_mod
from tools.arach import core as dm

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path


@final
class Constants:
    """Group module-level constants.

    Attributes:
        http_ok: Grouped module constant.
        expected_covered_bytes: Grouped module constant.
        expected_files: Grouped module constant.
        expected_total_bytes: Grouped module constant.
        expected_report_bytes: Grouped module constant.
        expected_report_speed: Grouped module constant.
        scalable_threshold: Grouped module constant.

    """

    http_ok: Final[int] = 200
    expected_covered_bytes: Final[int] = 10
    expected_files: Final[int] = 2
    expected_total_bytes: Final[int] = 12000
    expected_report_bytes: Final[int] = 3
    expected_report_speed: Final[float] = 3.0
    scalable_threshold: Final[float] = 14000000.0


def narrow_terminal_size(fallback: tuple[int, int]) -> terminal_size:
    """Return a narrow terminal while preserving fallback height.

    Args:
        fallback: Fallback.

    Returns:
        Result of the operation.

    """
    return terminal_size((72, fallback[1]))


def fixed_terminal_size(_fallback: tuple[int, int]) -> terminal_size:
    """Return a deterministic terminal size for rendering tests.

    Args:
        _fallback:  fallback.

    Returns:
        Result of the operation.

    """
    return terminal_size((72, 24))


def check(*, condition: bool) -> None:
    """Fail when a tested condition is false.

    Args:
        condition: Condition.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    if not condition:
        raise AssertionError


class RenderKwargs(TypedDict):
    """Describe renderer test arguments.

    Attributes:
        views: Views.
        progress: Progress.
        sizes: Sizes.
        files: Files.
        widths: Widths.
        initial: Initial.

    """

    views: list[dm.WorkerView]
    progress: list[int]
    sizes: list[int | None]
    files: tuple[dm.RemoteFile, ...]
    widths: dm.Widths
    initial: bool


class BarKwargs(TypedDict):
    """Describe progress-bar test arguments.

    Attributes:
        ratio: Ratio.
        aggregate: Aggregate.
        idle: Idle.
        complete: Complete.
        indeterminate: Indeterminate.
        frame: Frame.
        intervals: Intervals.
        total: Total.

    """

    ratio: float
    aggregate: bool
    idle: bool
    complete: bool
    indeterminate: bool
    frame: int
    intervals: tuple[tuple[int, int], ...]
    total: int | None


class ArachHarness(dm.DownloadManager):
    """Expose test seams without external protected-member access."""

    @property
    def domain_samples(self) -> dict[str, dict[int, dm.DomainSample]]:
        """Return learned domain samples.

        Returns:
            Result of the operation.

        """
        return self._domain_samples

    def inspect(self, *, download: dm.Download, index: int) -> dm.RemoteFile:
        """Expose metadata inspection for deterministic fixtures.

        Args:
            download: Download.
            index: Index.

        Returns:
            Result of the operation.

        """
        return self._inspect(download=download, index=index)

    def merge_ranges(
        self,
        *,
        ranges: list[tuple[int, int]] | tuple[tuple[int, int], ...],
    ) -> tuple[tuple[int, int], ...]:
        """Expose range merging.

        Args:
            ranges: Ranges.

        Returns:
            Result of the operation.

        """
        return self._merge_ranges(ranges=list(ranges))

    def covered_bytes(self, *, ranges: tuple[tuple[int, int], ...]) -> int:
        """Expose covered-byte counting.

        Args:
            ranges: Ranges.

        Returns:
            Result of the operation.

        """
        return self._covered_bytes(ranges=ranges)

    def split_ranges(
        self,
        *,
        size: int,
        count: int,
    ) -> tuple[tuple[int, int], ...]:
        """Expose range splitting.

        Args:
            size: Size.
            count: Count.

        Returns:
            Result of the operation.

        """
        return self._split_ranges(size=size, count=count)

    def bytes_text(self, *, value: int) -> str:
        """Expose byte formatting.

        Args:
            value: Value.

        Returns:
            Result of the operation.

        """
        return self._bytes(value=value)

    def speed_text(self, *, value: float) -> str:
        """Expose speed formatting.

        Args:
            value: Value.

        Returns:
            Result of the operation.

        """
        return self._speed(value=value)

    def duration_text(self, *, seconds: float | None) -> str:
        """Expose duration formatting.

        Args:
            seconds: Seconds.

        Returns:
            Result of the operation.

        """
        return self._duration(seconds=seconds)

    def learn_domain(
        self,
        *,
        remote: dm.RemoteFile,
        connections: int,
        bytes_per_second: float,
    ) -> None:
        """Expose domain learning.

        Args:
            remote: Remote.
            connections: Connections.
            bytes_per_second: Bytes per second.

        """
        self._learn_domain(
            remote=remote,
            connections=connections,
            bytes_per_second=bytes_per_second,
        )

    def domain(self, *, remote: dm.RemoteFile) -> str:
        """Expose domain normalization.

        Args:
            remote: Remote.

        Returns:
            Result of the operation.

        """
        return self._domain(remote=remote)

    def domain_weight(
        self,
        *,
        remote: dm.RemoteFile,
        connections: int,
    ) -> float:
        """Expose domain weighting.

        Args:
            remote: Remote.
            connections: Connections.

        Returns:
            Result of the operation.

        """
        return self._domain_weight(remote=remote, connections=connections)

    def connection_allocation(
        self,
        *,
        files: tuple[dm.RemoteFile, ...],
        progress: tuple[int, ...],
    ) -> dict[int, int]:
        """Expose ETA allocation.

        Args:
            files: Files.
            progress: Progress.

        Returns:
            Result of the operation.

        """
        return self._connection_allocation(files=files, progress=progress)

    def drain_events(
        self,
        *,
        events: Queue[dm.ProgressEvent],
        views: list[dm.WorkerView],
        progress: list[int],
        sizes: list[int | None],
    ) -> None:
        """Expose event draining.

        Args:
            events: Events.
            views: Views.
            progress: Progress.
            sizes: Sizes.

        """
        self._drain_events(
            events=events,
            views=views,
            progress=progress,
            sizes=sizes,
        )

    def render(self, **kwargs: Unpack[RenderKwargs]) -> None:
        """Expose rendering.

        Args:
            kwargs: Kwargs.

        """
        self._render(state=dm.RenderState(**kwargs))

    def widths(self, *, files: tuple[dm.RemoteFile, ...]) -> dm.Widths:
        """Expose width calculation.

        Args:
            files: Files.

        Returns:
            Result of the operation.

        """
        return self._widths(files=files)

    def bar(self, **kwargs: Unpack[BarKwargs]) -> str:
        """Expose progress-bar rendering.

        Args:
            kwargs: Kwargs.

        Returns:
            Result of the operation.

        """
        return self._bar(state=dm.BarState(**kwargs))

    def paint(self, *, text: str, style: str) -> str:
        """Expose ANSI painting.

        Args:
            text: Text.
            style: Style.

        Returns:
            Result of the operation.

        """
        return self._paint(text=text, style=style)

    def atomic_text(self, *, path: Path, text: str) -> None:
        """Expose atomic text output.

        Args:
            path: Path.
            text: Text.

        """
        self._atomic_text(path=path, text=text)

    def serialize_report(
        self,
        *,
        files: tuple[dm.RemoteFile, ...],
        paths: tuple[Path, ...],
        elapsed: float,
    ) -> str:
        """Expose report serialization.

        Args:
            files: Files.
            paths: Paths.
            elapsed: Elapsed.

        Returns:
            Result of the operation.

        """
        return self._serialize_report(
            files=files,
            paths=paths,
            elapsed=elapsed,
        )

    def set_rendering(self, *, ansi: bool, unicode: bool) -> None:
        """Set deterministic rendering capabilities.

        Args:
            ansi: Ansi.
            unicode: Unicode.

        """
        self._ansi = ansi
        self._unicode = unicode

    def start_report_clock(self) -> None:
        """Initialize the report clock from the injected clock."""
        self._started_clock = self._clock()


class Handler(BaseHTTPRequestHandler):
    """Configurable deterministic loopback HTTP fixture.

    Attributes:
        files: Files.
        head_status: Head status.
        advertise_ranges: Advertise ranges.
        omit_head_length: Omit head length.
        omit_get_length: Omit get length.
        corrupt_range: Corrupt range.
        redirects: Redirect targets by path; ``None`` omits ``Location``.
        required_header: Header every request must carry, else 403.

    """

    required_header: ClassVar[tuple[str, str] | None] = None
    redirects: ClassVar[dict[str, str | None]] = {}
    files: ClassVar[dict[str, bytes]] = {}
    head_status: ClassVar[int] = Constants.http_ok
    advertise_ranges: ClassVar[bool] = True
    omit_head_length: ClassVar[bool] = False
    omit_get_length: ClassVar[bool] = False
    corrupt_range: ClassVar[bool] = False

    def forbidden(self) -> bool:
        """Refuse requests that lack the configured header.

        Returns:
            Whether the request was refused.

        """
        if self.required_header is None:
            return False
        name, value = self.required_header
        if self.headers.get(name) == value:
            return False
        self.send_error(code=403)
        return True

    def redirect(self) -> bool:
        """Answer a configured redirect, like a real server would.

        Returns:
            Whether the request path was a configured redirect.

        """
        if self.path not in self.redirects:
            return False
        target: str | None = self.redirects[self.path]
        body: bytes = b"<html>301 Moved Permanently</html>"
        self.send_response(code=301)
        if target is not None:
            self.send_header(keyword="Location", value=target)
        self.send_header(keyword="Content-Length", value=str(object=len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
        return True

    def do_head(self) -> None:
        """Serve configurable metadata."""
        if self.forbidden() or self.redirect():
            return
        data: bytes | None = self.files.get(self.path)
        if data is None:
            self.send_error(code=404)
            return
        if self.head_status != Constants.http_ok:
            self.send_error(code=self.head_status)
            return
        self.send_response(code=Constants.http_ok)
        if not self.omit_head_length:
            self.send_header(
                keyword="Content-Length",
                value=str(object=len(data)),
            )
        if self.advertise_ranges:
            self.send_header(keyword="Accept-Ranges", value="bytes")
        self.end_headers()

    def do_get(self) -> None:
        """Serve full or ranged fixture bytes."""
        if self.forbidden() or self.redirect():
            return
        data: bytes | None = self.files.get(self.path)
        if data is None:
            self.send_error(code=404)
            return
        start: int = 0
        end: int = len(data) - 1
        header: str | None = self.headers.get("Range")
        if header is not None:
            match: Match[str] | None = fullmatch(
                pattern="bytes=(\\d+)-(\\d+)",
                string=header,
            )
            if match is None:
                self.send_error(code=416)
                return
            start, end = (int(value) for value in match.groups())
            end = min(end, len(data) - 1)
            self.send_response(code=200 if self.corrupt_range else 206)
            if not self.corrupt_range:
                self.send_header(
                    keyword="Content-Range",
                    value=(f"bytes {start}-{end}/{len(data)}"),
                )
        else:
            self.send_response(code=Constants.http_ok)
        body: bytes = data[start : end + 1]
        if not self.omit_get_length:
            self.send_header(
                keyword="Content-Length",
                value=str(object=len(body)),
            )
        self.end_headers()
        self.wfile.write(body)

    def __getattr__(self, name: str) -> object:
        """Delegate the handler's uppercase dispatch name to do_get or do_head.

        Args:
            name: Attribute being resolved.

        Returns:
            The ``do_get`` or ``do_head`` handlers for ``do_GET``
            and ``do_HEAD`` respectively.

        Raises:
            AttributeError: For every other missing attribute.

        """
        if name == "do_GET":
            return self.do_get
        if name == "do_HEAD":
            return self.do_head
        raise AttributeError(name)


class Server(ThreadingTCPServer):
    """Reusable threaded test server.

    Attributes:
        allow_reuse_address: Allow reuse address.
        daemon_threads: Daemon threads.

    """

    allow_reuse_address: bool = True
    daemon_threads: bool = True


@dataclass(frozen=True, slots=True, kw_only=True)
class ServerOptions:
    """Configure exceptional fixture-server behavior.

    Attributes:
        head_status: Head status.
        advertise_ranges: Advertise ranges.
        omit_head_length: Omit head length.
        omit_get_length: Omit get length.
        corrupt_range: Corrupt range.
        required_header: Header every request must carry, else 403.

    """

    head_status: int = 200
    advertise_ranges: bool = True
    omit_head_length: bool = False
    omit_get_length: bool = False
    corrupt_range: bool = False
    required_header: tuple[str, str] | None = None


@final
class ServerDefaults:
    """Group the fixture server's default settings.

    Attributes:
        options: Behavior of a server that needs nothing unusual.

    """

    options: Final[ServerOptions] = ServerOptions()


@contextmanager
def server(
    *,
    files: dict[str, bytes],
    options: ServerOptions = ServerDefaults.options,
    redirects: dict[str, str | None] | None = None,
) -> Generator[str]:
    """Yield the base URL of an isolated loopback fixture.

    Args:
        files: Files.
        options: Options.
        redirects: Redirect targets by path; ``None`` omits ``Location``.

    Yields:
        Generated value.

    """
    handler: type[Handler] = type(
        "ConfiguredHandler",
        (Handler,),
        {
            "files": files,
            "redirects": redirects or {},
            "head_status": options.head_status,
            "advertise_ranges": options.advertise_ranges,
            "omit_head_length": options.omit_head_length,
            "omit_get_length": options.omit_get_length,
            "corrupt_range": options.corrupt_range,
            "required_header": options.required_header,
        },
    )
    instance: Server = Server(("127.0.0.1", 0), handler)
    thread: Thread = Thread(target=instance.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{instance.server_address[1]}"
    finally:
        instance.shutdown()
        instance.server_close()
        thread.join(timeout=2.0)


def manager(
    tmp_path: Path,
    *,
    parallel: int = 5,
    max_connections: int = 5,
    activity: bool = False,
    report: Path | None = None,
) -> ArachHarness:
    """Build a quiet manager for tests.

    Args:
        tmp_path: Tmp path.
        parallel: Parallel.
        max_connections: Max connections.
        activity: Activity.
        report: Report.

    Returns:
        Result of the operation.

    """
    return ArachHarness(
        output_dir=tmp_path,
        parallel=parallel,
        max_connections=max_connections,
        options=dm.DownloadOptions(
            refresh_interval=0.001,
            activity=activity,
            report=report,
        ),
    )


def test_configuration_and_empty_download(tmp_path: Path) -> None:
    """Validate configuration and the empty public contract.

    Args:
        tmp_path: Tmp path.

    """
    with pytest.raises(expected_exception=ValueError, match="parallel"):
        dm.DownloadManager(parallel=0)
    with pytest.raises(expected_exception=ValueError, match="refresh"):
        dm.DownloadManager(options=dm.DownloadOptions(refresh_interval=0.0))
    subject: ArachHarness = manager(tmp_path=tmp_path)
    check(condition=subject.download(links=()) == ())
    check(condition=loads(s=subject.json)["files"] == 0)


@pytest.mark.parametrize(
    ("url", "filename"),
    [
        ("ftp://example/a", None),
        ("http:///missing-host", None),
        ("http://example/", None),
        ("http://example/a", "../bad"),
        ("http://example/a", "bad/name"),
        ("http://example/a", "bad\\name"),
    ],
)
def test_invalid_download_metadata(
    tmp_path: Path,
    url: str,
    filename: str | None,
) -> None:
    """Reject unsafe or unsupported download metadata before transfer.

    Args:
        tmp_path: Tmp path.
        url: Url.
        filename: Filename.

    """
    with pytest.raises(expected_exception=dm.DownloadError):
        manager(tmp_path=tmp_path).inspect(
            download=dm.Download(url=url, filename=filename),
            index=0,
        )


def test_head_and_range_metadata_paths(tmp_path: Path) -> None:
    """Resolve normal HEAD metadata and HEAD-error range fallback.

    Args:
        tmp_path: Tmp path.

    """
    payload: bytes = b"x" * 4096
    with server(files={"/a.bin": payload}) as base:
        remote: dm.RemoteFile = manager(tmp_path=tmp_path).inspect(
            download=dm.Download(url=(f"{base}/a.bin")),
            index=0,
        )
        check(condition=remote.size == len(payload))
        check(condition=remote.range_supported)
    with server(
        files={"/a.bin": payload},
        options=ServerOptions(head_status=405),
    ) as base:
        remote = manager(tmp_path=tmp_path).inspect(
            download=dm.Download(url=(f"{base}/a.bin")),
            index=0,
        )
        check(condition=remote.size == len(payload))
        check(condition=remote.range_supported)


def test_range_metadata_without_size_fails(tmp_path: Path) -> None:
    """Reject a server exposing neither Content-Range nor Content-Length.

    Args:
        tmp_path: Tmp path.

    """
    with (
        server(
            files={"/a.bin": b"abc"},
            options=ServerOptions(
                head_status=405,
                corrupt_range=True,
                omit_get_length=True,
            ),
        ) as base,
        pytest.raises(expected_exception=dm.DownloadError),
    ):
        manager(tmp_path=tmp_path).inspect(
            download=dm.Download(url=(f"{base}/a.bin")),
            index=0,
        )


def test_range_math_and_formatters(tmp_path: Path) -> None:
    """Cover deterministic interval, unit, speed, and ETA helpers.

    Args:
        tmp_path: Tmp path.

    """
    check(condition=manager(tmp_path=tmp_path).merge_ranges(ranges=[]) == ())
    check(
        condition=manager(tmp_path=tmp_path).merge_ranges(
            ranges=[(5, 7), (0, 2), (2, 5), (10, 11)],
        )
        == ((0, 7), (10, 11)),
    )
    check(
        condition=manager(tmp_path=tmp_path).covered_bytes(
            ranges=((0, 7), (10, 11)),
        )
        == Constants.expected_covered_bytes,
    )
    check(
        condition=manager(tmp_path=tmp_path).split_ranges(size=10, count=3)
        == ((0, 3), (4, 6), (7, 9)),
    )
    check(
        condition=manager(tmp_path=tmp_path).bytes_text(value=1024)
        == "1.0 KiB",
    )
    check(
        condition=manager(tmp_path=tmp_path).speed_text(value=-1.0)
        == "0.0 B/s",
    )
    check(
        condition=manager(tmp_path=tmp_path).duration_text(seconds=None)
        == "--:--",
    )
    check(
        condition=manager(tmp_path=tmp_path).duration_text(seconds=65.0)
        == "01:05",
    )
    check(
        condition=manager(tmp_path=tmp_path).duration_text(seconds=3661.0)
        == "1:01:01",
    )


def test_domain_learning_changes_eta_allocation(tmp_path: Path) -> None:
    """Allocate spare connections by ETA reduction.

    Args:
        tmp_path: Tmp path.

    """
    subject: ArachHarness = manager(
        tmp_path=tmp_path,
        parallel=2,
        max_connections=4,
    )
    slow: dm.RemoteFile = dm.RemoteFile(
        index=0,
        download=dm.Download(url="http://slow.test/a"),
        size=100000000,
        filename="a",
        range_supported=True,
    )
    scalable: dm.RemoteFile = dm.RemoteFile(
        index=1,
        download=dm.Download(url="http://fast.test/b"),
        size=60000000,
        filename="b",
        range_supported=True,
    )
    subject.learn_domain(
        remote=slow,
        connections=1,
        bytes_per_second=10000000.0,
    )
    subject.learn_domain(
        remote=slow,
        connections=2,
        bytes_per_second=10500000.0,
    )
    subject.learn_domain(
        remote=scalable,
        connections=1,
        bytes_per_second=8000000.0,
    )
    subject.learn_domain(
        remote=scalable,
        connections=2,
        bytes_per_second=14000000.0,
    )
    subject.learn_domain(
        remote=scalable,
        connections=2,
        bytes_per_second=16000000.0,
    )
    check(condition=subject.domain(remote=slow) == "slow.test")
    check(
        condition=subject.domain_weight(remote=scalable, connections=2)
        > Constants.scalable_threshold,
    )
    allocation: dict[int, int] = subject.connection_allocation(
        files=(slow, scalable),
        progress=(0, 0),
    )
    check(condition=allocation == {0: 1, 1: 3})


def test_progress_event_drain(tmp_path: Path) -> None:
    """Apply queued immutable worker events to renderer-owned state.

    Args:
        tmp_path: Tmp path.

    """
    subject: ArachHarness = manager(tmp_path=tmp_path)
    events: Queue[dm.ProgressEvent] = Queue()
    events.put(
        item=dm.ProgressEvent(
            worker=0,
            file_index=0,
            filename="a",
            size=10,
            downloaded=4,
            speed=2.0,
            done=False,
            phase="size",
            intervals=((0, 3),),
        ),
    )
    views: list[dm.WorkerView] = [dm.WorkerView()]
    progress: list[int] = [0]
    sizes: list[int | None] = [None]
    subject.drain_events(
        events=events,
        views=views,
        progress=progress,
        sizes=sizes,
    )
    check(condition=progress == [4])
    check(condition=sizes == [10])
    check(condition=views[0].intervals == ((0, 3),))


def test_single_stream_download_report_and_activity(tmp_path: Path) -> None:
    """Download non-range files and produce both JSON outputs.

    Args:
        tmp_path: Tmp path.

    """
    payloads: dict[str, bytes] = {"/a.bin": b"a" * 5000, "/b.bin": b"b" * 7000}
    with server(
        files=payloads,
        options=ServerOptions(advertise_ranges=False),
    ) as base:
        subject: ArachHarness = manager(
            tmp_path=tmp_path,
            parallel=2,
            max_connections=3,
            activity=True,
            report=tmp_path / "report.json",
        )
        with redirect_stdout(StringIO()):
            paths: tuple[Path, ...] = subject.download(
                links=((f"{base}/a.bin"), (f"{base}/b.bin")),
            )
    check(
        condition=[path.read_bytes() for path in paths]
        == [payloads["/a.bin"], payloads["/b.bin"]],
    )
    report: dict[str, object] = loads(s=subject.json)
    check(condition=report["files"] == Constants.expected_files)
    check(condition=report["bytes"] == Constants.expected_total_bytes)
    check(condition=loads(s=(tmp_path / "report.json").read_text()) == report)
    activity: dict[str, object] = loads(
        s=(tmp_path / "@activity.json").read_text(),
    )
    check(condition=activity["status"] == "completed")


def test_multi_range_download_integrity_and_domain_sample(
    tmp_path: Path,
) -> None:
    """Reassemble multiple byte ranges exactly and learn aggregate throughput.

    Args:
        tmp_path: Tmp path.

    """
    payload: bytes = bytes(range(251)) * 20000
    with server(files={"/large.bin": payload}) as base:
        subject: ArachHarness = manager(
            tmp_path=tmp_path,
            parallel=1,
            max_connections=4,
        )
        with redirect_stdout(StringIO()):
            (path,) = subject.download(links=(f"{base}/large.bin",))
    check(condition=path.read_bytes() == payload)
    weights: dict[str, dict[int, dm.DomainSample]] = subject.domain_samples
    check(condition="127.0.0.1" in weights)
    check(
        condition=any(
            sample.samples >= 1 for sample in weights["127.0.0.1"].values()
        ),
    )


def test_duplicate_filenames_fail(tmp_path: Path) -> None:
    """Reject downloads that would overwrite the same destination.

    Args:
        tmp_path: Tmp path.

    """
    with server(files={"/a.bin": b"x"}) as base:
        subject: ArachHarness = manager(tmp_path=tmp_path)
        with pytest.raises(
            expected_exception=dm.DownloadError,
            match="unique",
        ):
            subject.download(
                links=(
                    dm.Download(url=(f"{base}/a.bin"), filename="same.bin"),
                    dm.Download(url=(f"{base}/a.bin"), filename="same.bin"),
                ),
            )


def test_corrupt_range_response_fails_and_cleans_partial(
    tmp_path: Path,
) -> None:
    """Reject a server that advertises ranges but stops honoring them.

    Args:
        tmp_path: Tmp path.

    """
    payload: bytes = b"x" * (2 * 1024 * 1024)
    with server(
        files={"/a.bin": payload},
        options=ServerOptions(corrupt_range=True),
    ) as base:
        subject: ArachHarness = manager(
            tmp_path=tmp_path,
            parallel=1,
            max_connections=2,
        )
        with (
            redirect_stdout(StringIO()),
            pytest.raises(expected_exception=dm.DownloadError),
        ):
            subject.download(links=(f"{base}/a.bin",))
    check(condition=not (tmp_path / ".a.bin.part").exists())


def test_rendering_responsive_rows_and_segmented_bar(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Render active rows and segmented progress.

    Args:
        tmp_path: Tmp path.
        monkeypatch: Monkeypatch.

    """
    subject: ArachHarness = manager(
        tmp_path=tmp_path,
        parallel=3,
        max_connections=3,
    )
    subject.set_rendering(ansi=False, unicode=False)
    monkeypatch.setattr(
        target=dm,
        name="get_terminal_size",
        value=narrow_terminal_size,
    )
    files: tuple[dm.RemoteFile, ...] = tuple(
        (
            dm.RemoteFile(
                index=index,
                download=dm.Download(url=(f"http://x/{name}")),
                size=100,
                filename=name,
                range_supported=True,
            )
            for index, name in enumerate(iterable=("a.bin", "b.bin"))
        ),
    )
    views: list[dm.WorkerView] = [
        dm.WorkerView(
            file_index=0,
            filename="a.bin",
            size=100,
            downloaded=20,
            speed=10.0,
            phase="download",
            intervals=((0, 9), (50, 59)),
        ),
        dm.WorkerView(
            file_index=1,
            filename="b.bin",
            size=100,
            downloaded=80,
            speed=20.0,
            phase="download",
            intervals=((0, 79),),
        ),
    ]
    output: StringIO = StringIO()
    monkeypatch.setattr(target=dm, name="stdout", value=output)
    subject.render(
        views=views,
        progress=[20, 80],
        sizes=[100, 100],
        files=files,
        widths=subject.widths(files=files),
        initial=True,
    )
    text: str = output.getvalue()
    check(condition="\\x1b[" not in text)
    check(condition="\\\\n" not in text)
    check(condition="SPEED" in text)
    check(condition=text.index("b.bin") < text.index("a.bin"))
    check(
        condition="["
        in subject.bar(
            ratio=0.2,
            aggregate=False,
            idle=False,
            complete=False,
            indeterminate=False,
            frame=0,
            intervals=((0, 9), (50, 59)),
            total=100,
        ),
    )


def test_ansi_and_indeterminate_rendering(tmp_path: Path) -> None:
    """Cover ANSI painting and indeterminate/idle bar branches.

    Args:
        tmp_path: Tmp path.

    """
    subject: ArachHarness = manager(tmp_path=tmp_path)
    subject.set_rendering(ansi=True, unicode=True)
    check(condition="\x1b[" in subject.paint(text="x", style=dm.Ansi.GREEN))
    check(
        condition="━"
        in subject.bar(
            ratio=0.0,
            aggregate=True,
            idle=False,
            complete=False,
            indeterminate=True,
            frame=3,
            intervals=(),
            total=None,
        ),
    )
    check(
        condition="─"
        in subject.bar(
            ratio=0.0,
            aggregate=False,
            idle=True,
            complete=False,
            indeterminate=False,
            frame=0,
            intervals=(),
            total=100,
        ),
    )


def test_atomic_text_and_report_serialization(tmp_path: Path) -> None:
    """Write atomically and serialize a typed final report.

    Args:
        tmp_path: Tmp path.

    """
    target: Path = tmp_path / "nested" / "x.json"
    manager(tmp_path=tmp_path).atomic_text(path=target, text="ok")
    check(condition=target.read_text() == "ok")
    subject: ArachHarness = manager(tmp_path=tmp_path)
    subject.start_report_clock()
    path: Path = tmp_path / "a"
    path.write_bytes(data=b"abc")
    remote: dm.RemoteFile = dm.RemoteFile(
        index=0,
        download=dm.Download(url="http://example/a"),
        size=3,
        filename="a",
        range_supported=False,
    )
    report: dict[str, object] = loads(
        s=subject.serialize_report(
            files=(remote,),
            paths=(path,),
            elapsed=1.0,
        ),
    )
    check(condition=report["bytes"] == Constants.expected_report_bytes)
    check(
        condition=report["average_bytes_per_second"]
        == Constants.expected_report_speed,
    )


def test_main_cli_downloads(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise the CLI including report/activity switches.

    Args:
        tmp_path: Tmp path.
        monkeypatch: Monkeypatch.

    """
    with server(files={"/a.bin": b"cli"}) as base:
        monkeypatch.setattr(
            target=cli_mod,
            name="argv",
            value=[
                "tools/arach/core.py",
                (f"{base}/a.bin"),
                "-o",
                str(object=tmp_path),
                "-j",
                "1",
                "-c",
                "1",
                "--activity",
                "--report",
                str(object=tmp_path / "cli-report.json"),
            ],
        )
        with redirect_stdout(StringIO()):
            cli_mod.main()
    check(condition=(tmp_path / "a.bin").read_bytes() == b"cli")
    check(condition=(tmp_path / "cli-report.json").exists())
    check(condition=(tmp_path / "@activity.json").exists())


def test_unexpected_head_http_error_propagates(tmp_path: Path) -> None:
    """Do not hide non-fallback HTTP metadata failures.

    Args:
        tmp_path: Tmp path.

    """
    with (
        server(
            files={"/a": b"x"},
            options=ServerOptions(head_status=404),
        ) as base,
        pytest.raises(expected_exception=dm.DownloadError, match="HTTP 404"),
    ):
        manager(tmp_path=tmp_path).inspect(
            download=dm.Download(url=(f"{base}/a")),
            index=0,
        )


def test_redirect_is_followed_for_multi_range_downloads(
    tmp_path: Path,
) -> None:
    """A 301 is followed and the real file is fetched, not the redirect page.

    Args:
        tmp_path: Tmp path.

    """
    payload: bytes = bytes(range(251)) * 4000
    with server(
        files={"/final/large.bin": payload},
        redirects={"/old/large.bin": "/final/large.bin"},
    ) as base:
        subject: ArachHarness = manager(
            tmp_path=tmp_path,
            parallel=1,
            max_connections=4,
        )
        with redirect_stdout(StringIO()):
            (path,) = subject.download(links=(f"{base}/old/large.bin",))
    check(condition=path.name == "large.bin")
    check(condition=path.read_bytes() == payload)


def test_absolute_and_chained_redirects_are_followed(tmp_path: Path) -> None:
    """Absolute ``Location`` values and multi-hop chains resolve.

    Args:
        tmp_path: Tmp path.

    """
    payload: bytes = b"z" * 9000
    with (
        server(
            files={"/real.bin": payload},
            options=ServerOptions(advertise_ranges=False),
        ) as base,
        server(
            files={},
            redirects={
                "/hop1.bin": "/hop2.bin",
                "/hop2.bin": (f"{base}/real.bin"),
            },
        ) as other,
    ):
        subject: ArachHarness = manager(tmp_path=tmp_path)
        with redirect_stdout(StringIO()):
            (path,) = subject.download(links=(f"{other}/hop1.bin",))
    check(condition=path.read_bytes() == payload)


def test_redirect_without_location_is_an_error(tmp_path: Path) -> None:
    """A 3xx that cannot be followed is never treated as a download.

    Args:
        tmp_path: Tmp path.

    """
    with (
        server(files={}, redirects={"/moved": None}) as base,
        pytest.raises(expected_exception=dm.DownloadError, match="HTTP 301"),
    ):
        manager(tmp_path=tmp_path).inspect(
            download=dm.Download(url=(f"{base}/moved")),
            index=0,
        )


def test_redirect_loop_stops_at_the_hop_limit(tmp_path: Path) -> None:
    """A redirect cycle fails clearly instead of looping forever.

    Args:
        tmp_path: Tmp path.

    """
    with (
        server(files={}, redirects={"/loop": "/loop"}) as base,
        pytest.raises(
            expected_exception=dm.DownloadError,
            match="Too many redirects",
        ),
    ):
        manager(tmp_path=tmp_path).inspect(
            download=dm.Download(url=(f"{base}/loop")),
            index=0,
        )


def test_redirect_to_a_non_http_scheme_is_rejected(tmp_path: Path) -> None:
    """Redirects may not leave ``http`` and ``https``.

    Args:
        tmp_path: Tmp path.

    """
    with (
        server(files={}, redirects={"/file": "file:///etc/passwd"}) as base,
        pytest.raises(
            expected_exception=dm.DownloadError,
            match="Unsupported or invalid URL",
        ),
    ):
        manager(tmp_path=tmp_path).inspect(
            download=dm.Download(url=(f"{base}/file")),
            index=0,
        )


@pytest.mark.parametrize("connections", [1, 4])
def test_download_headers_reach_every_request(
    tmp_path: Path,
    connections: int,
) -> None:
    """Per-download headers are sent for metadata, ranges and plain GETs.

    Args:
        tmp_path: Tmp path.
        connections: Connections allowed, selecting single or ranged GETs.

    """
    payload: bytes = bytes(range(251)) * 4000
    options: ServerOptions = ServerOptions(
        required_header=("Cookie", "AssetToken=secret"),
    )
    with server(files={"/asset.bin": payload}, options=options) as base:
        subject: ArachHarness = manager(
            tmp_path=tmp_path,
            parallel=1,
            max_connections=connections,
        )
        with redirect_stdout(StringIO()):
            (path,) = subject.download(
                links=(
                    dm.Download(
                        url=(f"{base}/asset.bin"),
                        headers=(("Cookie", "AssetToken=secret"),),
                    ),
                ),
            )
    check(condition=path.read_bytes() == payload)


@pytest.mark.parametrize("connections", [1, 4])
def test_refused_download_raises_and_saves_nothing(
    tmp_path: Path,
    connections: int,
) -> None:
    """An HTTP error is an error, never a saved error page.

    Args:
        tmp_path: Tmp path.
        connections: Connections allowed, selecting single or ranged GETs.

    """
    payload: bytes = b"x" * 3000000
    options: ServerOptions = ServerOptions(
        required_header=("Cookie", "AssetToken=secret"),
    )
    with (
        server(files={"/asset.bin": payload}, options=options) as base,
        redirect_stdout(StringIO()),
        pytest.raises(expected_exception=dm.DownloadError, match="HTTP 403"),
    ):
        manager(
            tmp_path=tmp_path,
            parallel=1,
            max_connections=connections,
        ).download(links=((f"{base}/asset.bin"),))
    check(condition=not any(tmp_path.iterdir()))
