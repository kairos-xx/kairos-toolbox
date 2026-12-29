# Copyright (c) 2026 Project contributors.
"""Receiver-side host descriptor and persistent tunnel client tests."""

from __future__ import annotations

from base64 import urlsafe_b64encode
from io import StringIO
from json import dumps
from typing import TYPE_CHECKING, cast
from unittest.mock import patch
from zlib import compress

from district.invitation import host_descriptor
from district.product import state_directory
from district.remote_client import HostRoute, RemoteReceiver

from .helpers import check, expect

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    import pytest
    from district.json_config import JsonValue


class FakeResponse:
    """Stand in for ``http.client.HTTPResponse`` in tunnel tests."""

    def __init__(self, *, status: int, body: bytes) -> None:
        """Record one canned status and payload.

        Args:
            status: HTTP status returned by ``getresponse``.
            body: Payload returned by ``read``.

        """
        self.status: int = status
        self._body: bytes = body

    def read(self) -> bytes:
        """Return the canned payload.

        Returns:
            Response body bytes.

        """
        return self._body


class FakeConnection:
    """Record tunnel requests and answer with canned responses.

    Attributes:
        requests: Recorded ``request`` call arguments.
        answer: Response returned by ``getresponse``.
        error: Optional failure raised by ``request``.
        closed: Whether ``close`` was called.

    """

    def __init__(
        self,
        *,
        answer: FakeResponse,
        error: OSError | None = None,
    ) -> None:
        """Bind the fake to one canned outcome.

        Args:
            answer: Canned response.
            error: Optional failure for ``request``.

        """
        self.answer: FakeResponse = answer
        self.error: OSError | None = error
        self.requests: list[dict[str, object]] = []
        self.closed: bool = False

    def request(
        self,
        *,
        method: str,
        url: str,
        body: bytes,
        headers: dict[str, str],
    ) -> None:
        """Record one request or raise the configured failure.

        Args:
            method: HTTP method.
            url: Request path.
            body: Encoded request body.
            headers: Request headers.

        Raises:
            OSError: When the fake was configured to fail.

        """
        self.requests.append(
            {"method": method, "url": url, "body": body, "headers": headers},
        )
        if self.error is not None:
            raise self.error

    def getresponse(self) -> FakeResponse:
        """Return the canned response.

        Returns:
            The configured response.

        """
        return self.answer

    def close(self) -> None:
        """Mark the connection closed."""
        self.closed = True


def _bound(*, connection: FakeConnection) -> Callable[..., FakeConnection]:
    """Return a constructor stub bound to one fake connection.

    Args:
        connection: Fake returned for every construction.

    Returns:
        A callable returning the same fake.

    """

    def build(*_args: object, **_kwargs: object) -> FakeConnection:
        """Return the bound fake.

        Args:
            *_args: Positional constructor arguments intentionally ignored.
            **_kwargs: Keyword constructor arguments intentionally ignored.

        Returns:
            The configured connection.

        """
        return connection

    return build


class Responder:
    """Queue canned tunnel responses for ``RemoteReceiver._request``.

    Attributes:
        calls: Recorded request arguments.

    """

    def __init__(self, *, answers: list[dict[str, JsonValue]]) -> None:
        """Bind the canned response queue.

        Args:
            answers: Responses returned in order.

        """
        self._answers: list[dict[str, JsonValue]] = answers
        self.calls: list[dict[str, object]] = []

    def __call__(
        self,
        *,
        url: str,
        body: dict[str, JsonValue],
        token: str | None,
    ) -> dict[str, JsonValue]:
        """Record and answer one request.

        Args:
            url: Endpoint URL.
            body: Request body.
            token: Bearer token.

        Returns:
            The next canned response.

        """
        self.calls.append({"url": url, "body": body, "token": token})
        return self._answers.pop(0)


def _raised(*, action: Callable[[], object]) -> bool:
    """Return whether calling ``action`` raises a validation error.

    Args:
        action: Zero-argument callable under test.

    Returns:
        Whether a ``TypeError``, ``ValueError`` or ``OSError`` was raised.

    """
    try:
        _ = action()
    except (TypeError, ValueError, OSError):
        return True
    return False


def _token(*, document: dict[str, object]) -> str:
    """Encode one route document the way hosts mint it.

    Args:
        document: Descriptor fields to compress.

    Returns:
        A ``dlh1`` host token.

    """
    raw: bytes = dumps(obj=document, separators=(",", ":")).encode(
        encoding="utf-8",
    )
    encoded: str = urlsafe_b64encode(s=compress(raw)).decode(encoding="ascii")
    return "dlh1." + encoded.rstrip("=")


def _grant_path(*, home: Path, session_id: str) -> Path:
    """Return the receiver file written for one shell.

    Args:
        home: Receiver home directory.
        session_id: Remote shell identifier.

    Returns:
        Private grant file path.

    """
    return (
        state_directory(home=home) / "remote-receivers" / f"{session_id}.json"
    )


def test_host_route_decodes_a_real_descriptor() -> None:
    """A minted descriptor yields its base URL and invitation."""
    token: str = host_descriptor(
        address="203.0.113.10",
        port=8443,
        invitation="invite-9",
        scheme="https",
    )
    route: HostRoute = HostRoute.decode(token=token)
    expect(actual=route.base_url, expected="https://203.0.113.10:8443")
    expect(actual=route.invitation, expected="invite-9")


def test_host_route_rejects_malformed_descriptors() -> None:
    """Wrong prefixes, tables and routes fail closed."""
    bad_prefix: str = "nope"
    check(
        condition=_raised(action=lambda: HostRoute.decode(token=bad_prefix)),
        reason="foreign tokens are rejected",
    )
    no_metadata: str = _token(document={"address": "127.0.0.1", "port": 1})
    check(
        condition=_raised(action=lambda: HostRoute.decode(token=no_metadata)),
        reason="missing metadata is rejected",
    )
    no_route: str = _token(document={"metadata": {"invitation": "i"}})
    check(
        condition=_raised(action=lambda: HostRoute.decode(token=no_route)),
        reason="missing routes are rejected",
    )
    bad_scheme: str = _token(
        document={
            "address": "127.0.0.1",
            "port": 1,
            "metadata": {"invitation": "i", "scheme": "ftp"},
        },
    )
    check(
        condition=_raised(action=lambda: HostRoute.decode(token=bad_scheme)),
        reason="foreign schemes are rejected",
    )


def test_receiver_connect_saves_the_grant_document(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A redeem round trip persists the scoped grant.

    Args:
        monkeypatch: Fixture patching attributes.
        tmp_path: Scratch home directory.

    """
    receiver: RemoteReceiver = RemoteReceiver(home=tmp_path)
    answer: Responder = Responder(
        answers=[
            {
                "invitation": {
                    "grant": {
                        "session": "s1",
                        "token": "tok",
                        "expiresAt": "2999-01-01T00:00:00+00:00",
                    },
                },
            },
        ],
    )
    monkeypatch.setattr(
        target=RemoteReceiver,
        name="_request",
        value=staticmethod(answer),
    )
    token: str = host_descriptor(
        address="127.0.0.1",
        port=8080,
        invitation="inv-1",
        scheme="http",
    )
    document: dict[str, JsonValue] = receiver.connect(
        session_id="s1",
        host=token,
    )
    check(
        condition=receiver.has(session_id="s1"),
        reason="the grant was saved",
    )
    expect(actual=document["baseUrl"], expected="http://127.0.0.1:8080")
    expect(
        actual=answer.calls[0]["url"],
        expected="http://127.0.0.1:8080/api/invitations/inv-1/redeem",
    )


def test_receiver_connect_rejects_missing_and_foreign_grants(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Malformed redeem answers fail closed.

    Args:
        monkeypatch: Fixture patching attributes.
        tmp_path: Scratch home directory.

    """
    receiver: RemoteReceiver = RemoteReceiver(home=tmp_path)
    token: str = host_descriptor(
        address="127.0.0.1",
        port=8080,
        invitation="inv-1",
    )
    monkeypatch.setattr(
        target=RemoteReceiver,
        name="_request",
        value=staticmethod(Responder(answers=[{"invitation": "nope"}])),
    )
    check(
        condition=_raised(
            action=lambda: receiver.connect(session_id="s1", host=token),
        ),
        reason="missing grant payloads are rejected",
    )
    monkeypatch.setattr(
        target=RemoteReceiver,
        name="_request",
        value=staticmethod(
            Responder(
                answers=[{"invitation": {"grant": {"session": "other"}}}],
            ),
        ),
    )
    check(
        condition=_raised(
            action=lambda: receiver.connect(session_id="s1", host=token),
        ),
        reason="grants for other shells are rejected",
    )


def test_receiver_awaits_approval_then_saves(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Pending answers show the code, poll, then persist the grant.

    Args:
        monkeypatch: Fixture patching attributes.
        tmp_path: Scratch home directory.

    """
    receiver: RemoteReceiver = RemoteReceiver(home=tmp_path)
    approved: Responder = Responder(
        answers=[
            {"requestId": "r1", "code": "654321", "pending": True},
            {"pending": False, "invitation": {"grant": {"session": "s1"}}},
        ],
    )
    monkeypatch.setattr(
        target=RemoteReceiver,
        name="_request",
        value=staticmethod(approved),
    )
    monkeypatch.setattr(target="district.remote_client.sleep", name=_idle)
    token: str = host_descriptor(
        address="127.0.0.1",
        port=8080,
        invitation="inv-1",
    )
    stream: StringIO = StringIO()
    with patch(target="district.remote_client.stdout", new=stream):
        receiver.connect(session_id="s1", host=token)
    check(
        condition="Approval code: 654321" in stream.getvalue(),
        reason="the approval code is displayed",
    )
    check(
        condition=receiver.has(session_id="s1"),
        reason="the approved grant was saved",
    )


def _idle(_seconds: float) -> None:
    """Pretend to wait without sleeping.

    Args:
        _seconds: Requested delay (ignored).

    """


def test_receiver_approval_times_out(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A permanently pending invitation gives up at the deadline.

    Args:
        monkeypatch: Fixture patching attributes.
        tmp_path: Scratch home directory.

    """
    receiver: RemoteReceiver = RemoteReceiver(home=tmp_path)
    hanging: Responder = Responder(
        answers=[
            {"requestId": "r2", "code": "1", "pending": True},
            {"requestId": "r2", "pending": True},
        ],
    )
    monkeypatch.setattr(
        target=RemoteReceiver,
        name="_request",
        value=staticmethod(hanging),
    )
    times: Iterator[float] = iter([100.0, 200.0, 500.0])

    def _clock() -> float:
        """Return successive fake timestamps.

        Returns:
            The next queued timestamp.

        """
        return next(times)

    monkeypatch.setattr(target="district.remote_client.monotonic", name=_clock)
    token: str = host_descriptor(
        address="127.0.0.1",
        port=8080,
        invitation="inv-1",
    )
    timed_out: bool = False
    with patch(target="district.remote_client.stdout", new=StringIO()):
        try:
            receiver.connect(session_id="s1", host=token)
        except TimeoutError:
            timed_out = True
    check(condition=timed_out, reason="a pending invitation times out")


def test_receiver_execute_posts_argv_and_streams_output(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Saved grants authorize argv requests and stream the output.

    Args:
        monkeypatch: Fixture patching attributes.
        tmp_path: Scratch home directory.

    """
    _ = RemoteReceiver(home=tmp_path)
    grant_path: Path = _grant_path(home=tmp_path, session_id="s1")
    _ = grant_path.write_text(
        data=dumps(
            obj={
                "baseUrl": "http://127.0.0.1:8080",
                "grant": {
                    "token": "tok",
                    "expiresAt": "2999-01-01T00:00:00+00:00",
                },
            },
        ),
        encoding="utf-8",
    )
    receiver: RemoteReceiver = RemoteReceiver(home=tmp_path)
    answer: Responder = Responder(
        answers=[{"stdout": "out", "stderr": "err", "exitCode": 5}],
    )
    monkeypatch.setattr(
        target=RemoteReceiver,
        name="_request",
        value=staticmethod(answer),
    )
    out_stream: StringIO = StringIO()
    err_stream: StringIO = StringIO()
    with (
        patch(target="district.remote_client.stdout", new=out_stream),
        patch(target="district.remote_client.stderr", new=err_stream),
    ):
        status: int = receiver.execute(
            session_id="s1",
            arguments=("pwd",),
            cwd="/work",
        )
    expect(actual=status, expected=5)
    expect(actual=out_stream.getvalue(), expected="out")
    expect(actual=err_stream.getvalue(), expected="err")
    expect(actual=answer.calls[0]["token"], expected="tok")
    expect(
        actual=answer.calls[0]["body"],
        expected={"arguments": ["pwd"], "cwd": "/work"},
    )
    missing_status: Responder = Responder(answers=[{}])
    monkeypatch.setattr(
        target=RemoteReceiver,
        name="_request",
        value=staticmethod(missing_status),
    )
    expect(actual=receiver.execute(session_id="s1", arguments=()), expected=1)


def test_receiver_execute_rejects_bad_or_expired_grants(
    tmp_path: Path,
) -> None:
    """Malformed, incomplete and expired grants fail closed.

    Args:
        tmp_path: Scratch home directory.

    """
    _ = RemoteReceiver(home=tmp_path)
    grant_path: Path = _grant_path(home=tmp_path, session_id="s1")
    _ = grant_path.write_text(data=dumps(obj={}), encoding="utf-8")
    receiver: RemoteReceiver = RemoteReceiver(home=tmp_path)
    check(
        condition=_raised(
            action=lambda: receiver.execute(
                session_id="s1",
                arguments=("ls",),
            ),
        ),
        reason="malformed grants are rejected",
    )
    _ = grant_path.write_text(
        data=dumps(
            obj={
                "baseUrl": "http://x",
                "grant": {"token": 1, "expiresAt": "x"},
            },
        ),
        encoding="utf-8",
    )
    check(
        condition=_raised(
            action=lambda: receiver.execute(
                session_id="s1",
                arguments=("ls",),
            ),
        ),
        reason="incomplete grants are rejected",
    )
    _ = grant_path.write_text(
        data=dumps(
            obj={
                "baseUrl": "http://x",
                "grant": {
                    "token": "t",
                    "expiresAt": "2000-01-01T00:00:00+00:00",
                },
            },
        ),
        encoding="utf-8",
    )
    check(
        condition=_raised(
            action=lambda: receiver.execute(
                session_id="s1",
                arguments=("ls",),
            ),
        ),
        reason="expired grants are rejected",
    )


def test_receiver_shell_runs_commands_until_exit(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """The local prompt forwards argv until EOF or ``exit``.

    Args:
        monkeypatch: Fixture patching attributes.
        tmp_path: Scratch home directory.

    """
    receiver: RemoteReceiver = RemoteReceiver(home=tmp_path)
    executed: list[tuple[str, ...]] = []

    def record(
        *,
        session_id: str,
        arguments: tuple[str, ...],
        cwd: str = "",
    ) -> int:
        """Record executed argv.

        Args:
            session_id: Remote shell identifier.
            arguments: Remote command arguments.
            cwd: Optional remote working directory.

        Returns:
            A fixed exit status.

        """
        _ = session_id, cwd
        executed.append(arguments)
        return 0

    monkeypatch.setattr(target=receiver, name="execute", value=record)
    input_stream: StringIO = StringIO(initial_value="echo hi\n\nexit\n")
    output_stream: StringIO = StringIO()
    with (
        patch(target="district.remote_client.stdin", new=input_stream),
        patch(target="district.remote_client.stdout", new=output_stream),
    ):
        status: int = receiver.shell(session_id="s1")
    expect(actual=status, expected=0)
    expect(actual=executed, expected=[("echo", "hi")])
    check(
        condition="district s1>" in output_stream.getvalue(),
        reason="the prompt names the shell",
    )


def test_receiver_request_posts_json_and_validates_the_reply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The tunnel posts JSON, checks status and requires objects.

    Args:
        monkeypatch: Fixture patching attributes.

    """
    check(
        condition=_raised(
            action=lambda: _post(
                url="ftp://example.test/",
                body={},
                token=None,
            ),
        ),
        reason="non-HTTP tunnel URLs are rejected",
    )
    connection: FakeConnection = FakeConnection(
        answer=FakeResponse(status=200, body=b'{"ok": true}'),
    )
    monkeypatch.setattr(
        target="district.remote_client.HTTPSConnection",
        name=_bound(connection=connection),
    )
    bearer: str = "tok"
    result: dict[str, JsonValue] = _post(
        url="https://example.test:8443/api",
        body={"a": 1},
        token=bearer,
    )
    expect(actual=result, expected={"ok": True})
    headers: object = connection.requests[0]["headers"]
    sent: dict[str, object] = (
        dict(cast(typ="dict[str, object]", val=headers))
        if isinstance(headers, dict)
        else {}
    )
    expect(actual=sent["Authorization"], expected="Bearer tok")
    check(condition=connection.closed, reason="connections are closed")
    http_connection: FakeConnection = FakeConnection(
        answer=FakeResponse(status=200, body=b"{}"),
    )
    monkeypatch.setattr(
        target="district.remote_client.HTTPConnection",
        name=_bound(connection=http_connection),
    )
    _ = _post(url="http://example.test", body={}, token=None)
    refused: FakeConnection = FakeConnection(
        answer=FakeResponse(status=500, body=b"{}"),
    )
    monkeypatch.setattr(
        target="district.remote_client.HTTPConnection",
        name=_bound(connection=refused),
    )
    check(
        condition=_raised(
            action=lambda: _post(
                url="http://example.test/",
                body={},
                token=None,
            ),
        ),
        reason="refusals raise",
    )
    broken: FakeConnection = FakeConnection(
        answer=FakeResponse(status=200, body=b"[]"),
        error=OSError("down"),
    )
    monkeypatch.setattr(
        target="district.remote_client.HTTPConnection",
        name=_bound(connection=broken),
    )
    check(
        condition=_raised(
            action=lambda: _post(
                url="http://example.test/",
                body={},
                token=None,
            ),
        ),
        reason="network failures raise",
    )
    malformed: FakeConnection = FakeConnection(
        answer=FakeResponse(status=200, body=b"[1]"),
    )
    monkeypatch.setattr(
        target="district.remote_client.HTTPConnection",
        name=_bound(connection=malformed),
    )
    check(
        condition=_raised(
            action=lambda: _post(
                url="http://example.test/",
                body={},
                token=None,
            ),
        ),
        reason="non-object payloads raise",
    )


def _post(
    *,
    url: str,
    body: dict[str, JsonValue],
    token: str | None,
) -> dict[str, JsonValue]:
    """POST through the receiver's private transport for direct tests.

    Args:
        url: Endpoint URL.
        body: Request body.
        token: Bearer token.

    Returns:
        The decoded response object.

    """
    transport: Callable[..., dict[str, JsonValue]] = vars(RemoteReceiver)[
        "_request"
    ]
    return transport(url=url, body=body, token=token)
