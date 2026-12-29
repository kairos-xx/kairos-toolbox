# Copyright (c) 2026 Project contributors.
"""Tests for the watchdog that keeps the public route advertisement true."""

from __future__ import annotations

from threading import Event
from typing import TYPE_CHECKING, ClassVar, final

from district import exposure_watch as watch_module
from district.exposure import ExposureError, PublicEndpoint
from district.exposure_watch import (
    Constants,
    ExposureWatch,
    public_route_answers,
)

from .helpers import check, expect

if TYPE_CHECKING:
    from collections.abc import Callable

    import pytest


@final
class FakeCharter:
    """Record ``close`` calls for the charter behind an endpoint."""

    def __init__(self) -> None:
        """Initialize the fake charter."""
        self.public_url: str = "https://route.example/"
        self.closes: int = 0

    def close(self) -> None:
        """Record the stop."""
        self.closes += 1


@final
class FakeResponse:
    """Scripted answer the tunnel edge returns for ``/health``."""

    def __init__(self, *, status: int, body: bytes) -> None:
        """Initialize the fake response.

        Args:
            status: HTTP status the edge answered.
            body: Response payload.

        """
        self.status: int = status
        self._body: bytes = body

    def read(self, amount: int = -1) -> bytes:
        """Return at most ``amount`` payload bytes.

        Args:
            amount: Maximum bytes to return; negative reads everything.

        Returns:
            The scripted payload, truncated when bounded.

        """
        if amount < 0:
            return self._body
        return self._body[:amount]


@final
class FakeConnection:
    """Stand in for the HTTPS probe to the tunnel edge.

    Attributes:
        answer: Status and body the next scripted response returns.
        error: Failure the next ``request`` raises, when set.
        made: Every connection created, in order.
        host: Host the production code connected to.
        port: Port the production code connected to.
        timeout: Timeout the production code requested.
        path: Path passed to ``request``.
        closed: Whether ``close`` ran.

    """

    answer: ClassVar[tuple[int, bytes]] = (Constants.ok, b"")
    error: ClassVar[OSError | None] = None
    made: ClassVar[list[FakeConnection]] = []

    def __init__(self, *, host: str, port: int | None, timeout: float) -> None:
        """Record the connection target.

        Args:
            host: Hostname being probed.
            port: Port being probed, when the URL carried one.
            timeout: Request timeout in seconds.

        """
        self.host: str = host
        self.port: int | None = port
        self.timeout: float = timeout
        self.method: str = ""
        self.path: str = ""
        self.closed: bool = False
        type(self).made.append(self)

    def request(self, *, method: str, url: str) -> None:
        """Record the request or raise the scripted failure.

        Args:
            method: HTTP method requested.
            url: Path requested.

        Raises:
            OSError: The scripted connection failure, when one is set.

        """
        self.method = method
        self.path = url
        error: OSError | None = type(self).error
        if error is not None:
            raise error

    def getresponse(self) -> FakeResponse:
        """Return the scripted answer.

        Returns:
            The scripted status and body.

        """
        status, body = type(self).answer
        return FakeResponse(status=status, body=body)

    def close(self) -> None:
        """Record that the connection was released."""
        self.closed = True


def _install(
    *,
    monkeypatch: pytest.MonkeyPatch,
    status: int = Constants.ok,
    body: bytes = b"",
    error: OSError | None = None,
) -> None:
    """Patch the module's HTTPS connection with a scripted outcome.

    Args:
        monkeypatch: Pytest patch helper.
        status: HTTP status the edge answers.
        body: Response payload the edge returns.
        error: Connection failure the probe should hit.

    """
    FakeConnection.answer = (status, body)
    FakeConnection.error = error
    FakeConnection.made.clear()
    monkeypatch.setattr(
        target=watch_module,
        name="HTTPSConnection",
        value=FakeConnection,
    )


def _endpoint(
    *,
    url: str = "https://route.example/",
    charter: FakeCharter | None = None,
) -> PublicEndpoint:
    """Build an endpoint with a recording charter.

    Args:
        url: Public origin the endpoint advertises.
        charter: Recording charter, or a fresh one.

    Returns:
        The endpoint under watch.

    """
    return PublicEndpoint(
        url=url,
        charter_url=url,
        charter=charter if charter is not None else FakeCharter(),
    )


def _watch(
    *,
    endpoint: PublicEndpoint,
    reopen: Callable[[], PublicEndpoint],
    probe: Callable[[str], bool],
    published: list[PublicEndpoint],
) -> tuple[ExposureWatch, list[str]]:
    """Build a watch with recording publish and withdraw callbacks.

    Args:
        endpoint: Currently advertised endpoint.
        reopen: Scripted replacement opener.
        probe: Scripted route answer.
        published: List that records every publish call.

    Returns:
        The watch and the list recording every withdraw call.

    """
    withdrawals: list[str] = []

    def withdraw() -> None:
        """Record that the route was hidden."""
        withdrawals.append("withdrawn")

    watch: ExposureWatch = ExposureWatch(
        endpoint=endpoint,
        reopen=reopen,
        publish=published.append,
        withdraw=withdraw,
        probe=probe,
    )
    return watch, withdrawals


def test_a_route_that_is_not_https_is_down() -> None:
    """The public route only counts when it is a secured origin."""
    expect(
        actual=public_route_answers(
            url="http://route.example/",
            host_id="host-1",
            timeout=1.0,
        ),
        expected=False,
    )


def test_a_route_without_a_host_is_down() -> None:
    """An HTTPS-looking URL with no hostname cannot reach this host."""
    expect(
        actual=public_route_answers(
            url="https:///route",
            host_id="host-1",
            timeout=1.0,
        ),
        expected=False,
    )


def test_a_refused_probe_is_down(monkeypatch: pytest.MonkeyPatch) -> None:
    """A connection failure is clear evidence the route is dead.

    Args:
        monkeypatch: Pytest patch helper.

    """
    _install(monkeypatch=monkeypatch, error=OSError("refused"))
    expect(
        actual=public_route_answers(
            url="https://route.example/",
            host_id="host-1",
            timeout=1.0,
        ),
        expected=False,
    )
    connection: FakeConnection = FakeConnection.made[-1]
    expect(actual=connection.path, expected=Constants.health_path)
    expect(actual=connection.closed, expected=True)


def test_a_gone_edge_answer_is_down(monkeypatch: pytest.MonkeyPatch) -> None:
    """The edge saying the tunnel is gone counts as down.

    Args:
        monkeypatch: Pytest patch helper.

    """
    _install(monkeypatch=monkeypatch, status=Constants.gone)
    expect(
        actual=public_route_answers(
            url="https://route.example/",
            host_id="host-1",
            timeout=1.0,
        ),
        expected=False,
    )


def test_a_server_error_is_down(monkeypatch: pytest.MonkeyPatch) -> None:
    """An origin failure at the edge counts as down.

    Args:
        monkeypatch: Pytest patch helper.

    """
    _install(monkeypatch=monkeypatch, status=Constants.server_error)
    expect(
        actual=public_route_answers(
            url="https://route.example/",
            host_id="host-1",
            timeout=1.0,
        ),
        expected=False,
    )


def test_an_interstitial_is_treated_as_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A redirect or splash page is not evidence the route died.

    Args:
        monkeypatch: Pytest patch helper.

    """
    _install(monkeypatch=monkeypatch, status=301)
    expect(
        actual=public_route_answers(
            url="https://route.example/",
            host_id="host-1",
            timeout=1.0,
        ),
        expected=True,
    )


def test_an_unreadable_health_answer_is_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A 200 answer that is not JSON cannot prove another host.

    Args:
        monkeypatch: Pytest patch helper.

    """
    _install(monkeypatch=monkeypatch, body=b"not json")
    expect(
        actual=public_route_answers(
            url="https://route.example/",
            host_id="host-1",
            timeout=1.0,
        ),
        expected=True,
    )


def test_a_health_answer_from_this_host_is_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The host's own identity on ``/health`` keeps the route live.

    Args:
        monkeypatch: Pytest patch helper.

    """
    _install(monkeypatch=monkeypatch, body=b'{"hostId": "host-1"}')
    expect(
        actual=public_route_answers(
            url="https://route.example/",
            host_id="host-1",
            timeout=1.0,
        ),
        expected=True,
    )


def test_a_health_answer_from_another_host_is_down(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A different ``hostId`` means the route no longer reaches us.

    Args:
        monkeypatch: Pytest patch helper.

    """
    _install(monkeypatch=monkeypatch, body=b'{"hostId": "someone-else"}')
    expect(
        actual=public_route_answers(
            url="https://route.example/",
            host_id="host-1",
            timeout=1.0,
        ),
        expected=False,
    )


def test_a_health_answer_without_identity_is_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """JSON without ``hostId`` cannot prove the route moved.

    Args:
        monkeypatch: Pytest patch helper.

    """
    _install(monkeypatch=monkeypatch, body=b'{"ok": true}')
    expect(
        actual=public_route_answers(
            url="https://route.example/",
            host_id="host-1",
            timeout=1.0,
        ),
        expected=True,
    )


def test_a_non_mapping_health_answer_is_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A JSON list carries no identity and cannot prove the route moved.

    Args:
        monkeypatch: Pytest patch helper.

    """
    _install(monkeypatch=monkeypatch, body=b"[1, 2]")
    expect(
        actual=public_route_answers(
            url="https://route.example/",
            host_id="host-1",
            timeout=1.0,
        ),
        expected=True,
    )


def test_a_live_probe_resets_failures_without_publishing() -> None:
    """While the route answers nothing is withdrawn or republished."""
    published: list[PublicEndpoint] = []
    watch, withdrawals = _watch(
        endpoint=_endpoint(),
        reopen=_endpoint,
        probe=lambda _url: True,
        published=published,
    )
    watch.check()
    expect(actual=withdrawals, expected=[])
    expect(actual=published, expected=[])


def test_failures_below_the_threshold_change_nothing() -> None:
    """One or two dead probes do not rewrite the advertisement."""
    answers: list[bool] = [False, False, True]
    published: list[PublicEndpoint] = []
    attempts: list[str] = []

    def reopen() -> PublicEndpoint:
        """Count a reopen that must never run.

        Returns:
            Nothing; the call must not happen.

        """
        attempts.append("reopened")
        return _endpoint(url="https://fresh.example/")

    watch, withdrawals = _watch(
        endpoint=_endpoint(),
        reopen=reopen,
        probe=lambda _url: answers.pop(0),
        published=published,
    )
    for _ in range(3):
        watch.check()
    expect(actual=withdrawals, expected=[])
    expect(actual=attempts, expected=[])


def test_a_dead_route_is_withdrawn_and_reopened() -> None:
    """A dead route is hidden and a fresh endpoint takes its place."""
    old_charter: FakeCharter = FakeCharter()
    new: PublicEndpoint = _endpoint(url="https://fresh.example/")
    answers: list[bool] = [False, False, False]
    published: list[PublicEndpoint] = []
    watch, withdrawals = _watch(
        endpoint=_endpoint(charter=old_charter),
        reopen=lambda: new,
        probe=lambda _url: answers.pop(0),
        published=published,
    )
    for _ in range(Constants.failures_before_reopen):
        watch.check()
    expect(actual=withdrawals, expected=["withdrawn"])
    expect(actual=watch.endpoint, expected=new)
    expect(actual=old_charter.closes, expected=1)
    expect(actual=published, expected=[])


def test_a_failed_reopen_stays_withdrawn_until_recovery() -> None:
    """An exposure that will not reopen keeps the link hidden."""
    endpoint: PublicEndpoint = _endpoint()
    answers: list[bool] = [False, False, False, False, True]
    published: list[PublicEndpoint] = []
    attempts: list[str] = []

    def reopen() -> PublicEndpoint:
        """Fail to reopen while the tunnel is down.

        Returns:
            Never returns.

        Raises:
            ExposureError: Always, the exposure cannot be restored.

        """
        attempts.append("tried")
        msg: str = "tunnel still down"
        raise ExposureError(msg)

    watch, withdrawals = _watch(
        endpoint=endpoint,
        reopen=reopen,
        probe=lambda _url: answers.pop(0),
        published=published,
    )
    for _ in range(4):
        watch.check()
    expect(actual=withdrawals, expected=["withdrawn"])
    expect(actual=len(attempts), expected=2)
    watch.check()
    expect(actual=published, expected=[endpoint])
    expect(actual=watch.endpoint, expected=endpoint)


def test_a_late_replacement_is_released_once_closed() -> None:
    """An endpoint opened during shutdown is closed, never advertised."""
    old: PublicEndpoint = _endpoint()
    replacement_charter: FakeCharter = FakeCharter()
    replacement: PublicEndpoint = _endpoint(
        url="https://fresh.example/",
        charter=replacement_charter,
    )
    answers: list[bool] = [False, False, False]
    published: list[PublicEndpoint] = []
    withdrawals: list[str] = []

    def reopen() -> PublicEndpoint:
        """Close the watch mid-recovery, as shutdown would.

        Returns:
            The endpoint the late probe opened.

        """
        watch.close()
        return replacement

    def withdraw() -> None:
        """Record that the route was hidden."""
        withdrawals.append("withdrawn")

    watch: ExposureWatch = ExposureWatch(
        endpoint=old,
        reopen=reopen,
        publish=published.append,
        withdraw=withdraw,
        probe=lambda _url: answers.pop(0),
    )
    for _ in range(Constants.failures_before_reopen):
        watch.check()
    expect(actual=watch.endpoint, expected=old)
    expect(actual=replacement_charter.closes, expected=1)
    expect(actual=withdrawals, expected=["withdrawn"])


def test_the_loop_probes_until_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """The thread probes on the interval until ``close`` stops it.

    Args:
        monkeypatch: Pytest patch helper.

    """
    monkeypatch.setattr(target=Constants, name="interval_seconds", value=0.01)
    fired: Event = Event()
    calls: list[str] = []

    def probe(url: str) -> bool:
        """Record the probed origin and report the route alive.

        Args:
            url: Public origin being probed.

        Returns:
            Always ``True``.

        """
        calls.append(url)
        fired.set()
        return True

    watch, withdrawals = _watch(
        endpoint=_endpoint(),
        reopen=_endpoint,
        probe=probe,
        published=[],
    )
    watch.start()
    check(
        condition=fired.wait(timeout=5.0),
        reason="the watch thread must probe the route",
    )
    watch.close()
    check(condition=calls != [], reason="at least one probe ran")
    expect(actual=withdrawals, expected=[])
