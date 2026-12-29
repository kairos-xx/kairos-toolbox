"""Tests for the loopback script server used to feed a guest."""

from __future__ import annotations

from http.client import HTTPConnection, HTTPResponse
from socket import AF_INET, SOCK_STREAM, socket
from threading import enumerate as live_threads
from urllib.parse import SplitResult, urlsplit

import pytest

from tools.conjure.script_server import Constants, ScriptServer

from .helpers import check, expect


def _get(*, url: str) -> tuple[int, bytes]:
    """Fetch one URL from the server.

    Args:
        url: Absolute ``http://127.0.0.1`` URL.

    Returns:
        The status code and the response body.

    """
    parts: SplitResult = urlsplit(url=url)
    connection: HTTPConnection = HTTPConnection(
        host=str(object=parts.hostname),
        port=parts.port,
        timeout=5,
    )
    try:
        connection.request(method="GET", url=parts.path)
        response: HTTPResponse = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def test_a_published_script_is_served_verbatim() -> None:
    """The exact bytes of the script come back, including odd characters."""
    text: str = "echo 'héllo' && printf '%s\\n' \"$HOME\"\n"
    with ScriptServer(scripts={"account": text}) as server:
        status, body = _get(url=server.host_url(name="account"))
    expect(actual=status, expected=200)
    expect(actual=body.decode(encoding="utf-8"), expected=text)


def test_every_script_gets_its_own_unguessable_path() -> None:
    """Two scripts never share a path, and paths carry random tokens."""
    with ScriptServer(scripts={"a": "one", "b": "two"}) as server:
        first: str = server.host_url(name="a")
        second: str = server.host_url(name="b")
        check(condition=first != second, reason="scripts share a path")
        check(
            condition=len(urlsplit(url=first).path) > Constants.token_bytes,
            reason="the path is too short to be unguessable",
        )
        expect(actual=_get(url=first)[1], expected=b"one")
        expect(actual=_get(url=second)[1], expected=b"two")


def test_other_paths_and_methods_get_nothing() -> None:
    """Guessing a path, or asking for the index, yields 404 and no data."""
    with ScriptServer(scripts={"account": "secret"}) as server:
        base: str = f"http://{Constants.loopback}:{server.port}"
        for path in ("/", "/account", "/../etc/passwd", "/x" * 40):
            status, body = _get(url=f"{base}{path}")
            expect(actual=status, expected=404)
            expect(actual=body, expected=b"")


def test_the_guest_url_uses_the_user_mode_gateway() -> None:
    """The guest reaches the host's loopback through 10.0.2.2."""
    with ScriptServer(scripts={"account": "x"}) as server:
        host: str = server.host_url(name="account")
        guest: str = server.guest_url(name="account")
    expect(
        actual=guest,
        expected=host.replace(Constants.loopback, Constants.guest_host),
    )


def test_the_server_stops_and_releases_its_port() -> None:
    """After the context closes nothing listens and the thread is gone."""
    with ScriptServer(scripts={"account": "x"}) as server:
        port: int = server.port
    probe: socket = socket(family=AF_INET, type=SOCK_STREAM)
    try:
        probe.settimeout(1)
        refused: int = probe.connect_ex((Constants.loopback, port))
    finally:
        probe.close()
    check(condition=refused != 0, reason="the port is still accepting")
    check(
        condition=not any(
            thread.name == "conjure-script-server" for thread in live_threads()
        ),
        reason="the server thread outlived the context",
    )


def _fail_inside_the_server() -> None:
    """Raise from inside an open script server.

    Raises:
        RuntimeError: Always, to prove the server closes on errors.

    """
    with ScriptServer(scripts={"account": "x"}):
        msg: str = "boom"
        raise RuntimeError(msg)


def test_the_server_stops_when_the_body_raises() -> None:
    """An error inside the context still shuts the server down."""
    with pytest.raises(expected_exception=RuntimeError, match="boom"):
        _fail_inside_the_server()
    check(
        condition=not any(
            thread.name == "conjure-script-server" for thread in live_threads()
        ),
        reason="the server thread outlived a failing context",
    )


def test_the_port_is_unavailable_outside_the_context() -> None:
    """Asking for the port of a stopped server is an error."""
    server: ScriptServer = ScriptServer(scripts={"account": "x"})
    with pytest.raises(expected_exception=RuntimeError, match="not running"):
        _ = server.port
