# Copyright (c) 2026 Project contributors.
"""Keep the advertised public route alive, and stop advertising a dead one.

A public tunnel can die without the dashboard noticing: free tunnels expire,
a laptop sleeps, a provider drops the connection. The route written to the
public-base advertisement then goes on appearing in session QR codes and
short links, and every one of them fails. :class:`ExposureWatch` probes the
route through the tunnel itself, withdraws the advertisement while it is
down, reopens the exposure, and advertises the new route once it answers.
"""

from __future__ import annotations

from http.client import HTTPResponse, HTTPSConnection
from json import JSONDecodeError, loads
from threading import Event, Thread
from typing import TYPE_CHECKING, Final, final
from urllib.parse import SplitResult, urlsplit

from .exposure import ExposureError

if TYPE_CHECKING:
    from collections.abc import Callable

    from .exposure import PublicEndpoint


@final
class Constants:
    """Group the watchdog's timing and decision constants.

    Attributes:
        interval_seconds: Time between two probes of the public route.
        failures_before_reopen: Consecutive failed probes that count as a
            dead route; one dropped request is not enough to change the URL.
        probe_timeout_seconds: How long one probe may take.
        join_seconds: How long stopping waits for an in-flight check.
        health_path: Unauthenticated path that identifies the host.
        gone: HTTP status an edge answers when its tunnel is not connected.
        server_error: First HTTP status that means the origin is unavailable.
        ok: HTTP status of a healthy answer.

    """

    interval_seconds: Final[float] = 30.0
    failures_before_reopen: Final[int] = 3
    probe_timeout_seconds: Final[float] = 5.0
    join_seconds: Final[float] = 60.0
    health_path: Final[str] = "/health"
    gone: Final[int] = 404
    server_error: Final[int] = 500
    ok: Final[int] = 200


def public_route_answers(*, url: str, host_id: str, timeout: float) -> bool:
    """Tell whether a public route still reaches this host.

    Only clear evidence counts as down, because reopening a tunnel changes
    its URL: a refused or timed-out connection, a ``404`` or ``5xx`` from
    the tunnel edge, or another host answering. A page that is neither of
    those, such as a provider interstitial, is treated as up.

    Args:
        url: Public origin to probe.
        host_id: Identity this host reports on ``/health``.
        timeout: How long to wait for the answer, in seconds.

    Returns:
        Whether the route should be considered alive.

    """
    parts: SplitResult = urlsplit(url=url)
    if parts.scheme != "https" or not parts.hostname:
        return False
    connection: HTTPSConnection = HTTPSConnection(
        host=parts.hostname,
        port=parts.port,
        timeout=timeout,
    )
    try:
        connection.request(method="GET", url=Constants.health_path)
        response: HTTPResponse = connection.getresponse()
        body: bytes = response.read(65_536)
        status: int = response.status
    except OSError:
        return False
    finally:
        connection.close()
    if status == Constants.gone or status >= Constants.server_error:
        return False
    if status != Constants.ok:
        return True
    try:
        document: object = loads(s=body.decode(encoding="utf-8"))
    except (UnicodeDecodeError, JSONDecodeError):
        return True
    return not (
        isinstance(document, dict)
        and "hostId" in document
        and document["hostId"] != host_id
    )


@final
class ExposureWatch:
    """Probe a public route and keep it, and its advertisement, truthful."""

    def __init__(
        self,
        *,
        endpoint: PublicEndpoint,
        reopen: Callable[[], PublicEndpoint],
        publish: Callable[[PublicEndpoint], None],
        withdraw: Callable[[], None],
        probe: Callable[[str], bool],
    ) -> None:
        """Watch one running endpoint.

        The caller owns the thread this runs on, and must call
        :meth:`close` before closing the final endpoint.

        Args:
            endpoint: The endpoint that is currently advertised.
            reopen: Opens a fresh endpoint; raises ``ExposureError`` when
                the exposure cannot be restored.
            publish: Advertises an endpoint.
            withdraw: Stops advertising the public route.
            probe: Tells whether a public origin reaches this host.

        """
        self.endpoint: PublicEndpoint = endpoint
        self._reopen: Callable[[], PublicEndpoint] = reopen
        self._publish: Callable[[PublicEndpoint], None] = publish
        self._withdraw: Callable[[], None] = withdraw
        self._probe: Callable[[str], bool] = probe
        self._failures: int = 0
        self._withdrawn: bool = False
        self._closed: bool = False
        self._stop: Event = Event()
        self._thread: Thread | None = None

    def start(self) -> None:
        """Begin probing on a background thread until :meth:`close`."""
        self._thread = Thread(
            target=self._loop,
            name="district-exposure-watch",
            daemon=True,
        )
        self._thread.start()

    def close(self) -> None:
        """Stop probing and release any endpoint opened late.

        Waits for an in-flight check, so the caller can rely on
        :attr:`endpoint` being final afterwards.
        """
        self._closed = True
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=Constants.join_seconds)

    def check(self) -> None:
        """Probe once, and recover or withdraw the route when it is down."""
        if self._probe(self.endpoint.charter_url):
            self._failures = 0
            if self._withdrawn:
                self._publish(self.endpoint)
                self._withdrawn = False
            return
        self._failures += 1
        if self._failures < Constants.failures_before_reopen:
            return
        if not self._withdrawn:
            self._withdraw()
            self._withdrawn = True
        try:
            replacement: PublicEndpoint = self._reopen()
        except ExposureError:
            return
        if self._closed:
            replacement.charter.close()
            return
        self.endpoint.charter.close()
        self.endpoint = replacement
        self._failures = 0

    def _loop(self) -> None:
        """Probe at a fixed interval until stopped."""
        while not self._stop.wait(timeout=Constants.interval_seconds):
            self.check()
