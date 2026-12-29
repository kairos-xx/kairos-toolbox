# Copyright (c) 2026 Project contributors.
"""District lite host-token validation and receiver tunnel tests."""

from __future__ import annotations

from base64 import urlsafe_b64encode
from io import StringIO
from json import dumps
from typing import TYPE_CHECKING, ClassVar, cast
from unittest.mock import patch
from zlib import compress

from tools.district_lite.cli import (
    HostDescriptor,
    metadata,
    parser,
    remote_action,
    run,
    session_id,
    shell_command,
)
from tools.district_lite.remote import Receiver

from .helpers import check, expect

if TYPE_CHECKING:
    from argparse import Namespace
    from collections.abc import Callable, Iterator, Mapping
    from pathlib import Path

    import pytest

    from tools.district_lite.remote import JsonValue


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
        arguments: Constructor keyword arguments.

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
        self.arguments: dict[str, object] = {}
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
    """Queue canned tunnel responses for ``Receiver._request``.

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
    """Encode one descriptor document the way hosts mint it.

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
    """Return the lite receiver file written for one shell.

    Args:
        home: Receiver home directory.
        session_id: Remote shell identifier.

    Returns:
        Private grant file path.

    """
    return home / ".district" / "remote-receivers" / f"{session_id}.json"


def _missing(_name: str) -> None:
    """Report that no executable can be resolved.

    Args:
        _name: Executable name (ignored).

    """


def _unused_id(_size: int) -> str:
    """Return an id that would fail any real contract.

    Args:
        _size: Requested byte count (ignored).

    Returns:
        The sentinel id ``"unused"``.

    """
    return "unused"


def _no_exec(
    _executable: str,
    _command: tuple[str, ...],
    _environment: Mapping[str, str],
) -> int:
    """Pretend to replace the process without doing so.

    Args:
        _executable: Resolved executable path (ignored).
        _command: Full argv (ignored).
        _environment: Inherited environment (ignored).

    Returns:
        A fixed success status.

    """
    return 0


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
    transport: Callable[..., dict[str, JsonValue]] = vars(Receiver)["_request"]
    return transport(url=url, body=body, token=token)


def test_descriptor_decode_rejects_oversized_and_trailing_data() -> None:
    """Decompression bombs and appended bytes fail closed."""
    oversized: str = "dlh1." + urlsafe_b64encode(
        s=compress(dumps(obj={"pad": "x" * 10_000}).encode()),
    ).decode(encoding="ascii").rstrip("=")
    check(
        condition=_raised(
            action=lambda: HostDescriptor.decode(token=oversized),
        ),
        reason="oversized documents are rejected",
    )
    trailing: str = "dlh1." + urlsafe_b64encode(
        s=compress(b'{"v":1}') + b"junk",
    ).decode(encoding="ascii").rstrip("=")
    check(
        condition=_raised(
            action=lambda: HostDescriptor.decode(token=trailing),
        ),
        reason="trailing bytes are rejected",
    )
    unfinished: str = "dlh1." + urlsafe_b64encode(
        s=compress(b'{"v":1}')[:4],
    ).decode(encoding="ascii").rstrip("=")
    check(
        condition=_raised(
            action=lambda: HostDescriptor.decode(token=unfinished),
        ),
        reason="unfinished streams are rejected",
    )


def test_descriptor_decode_rejects_bad_versions_metadata_and_routes() -> None:
    """Version, metadata and route fields must decode to usable values."""
    wrong_version: str = _token(
        document={"v": 2, "address": "127.0.0.1", "port": 1},
    )
    check(
        condition=_raised(
            action=lambda: HostDescriptor.decode(token=wrong_version),
        ),
        reason="unsupported versions are rejected",
    )
    wrong_metadata: str = _token(
        document={
            "v": 1,
            "address": "127.0.0.1",
            "port": 1,
            "metadata": "text",
        },
    )
    check(
        condition=_raised(
            action=lambda: HostDescriptor.decode(token=wrong_metadata),
        ),
        reason="non-table metadata is rejected",
    )
    opaque_metadata: str = _token(
        document={
            "v": 1,
            "address": "127.0.0.1",
            "port": 1,
            "metadata": {"key": 1},
        },
    )
    check(
        condition=_raised(
            action=lambda: HostDescriptor.decode(token=opaque_metadata),
        ),
        reason="non-text metadata is rejected",
    )
    missing_route: str = _token(document={"v": 1, "metadata": {}})
    check(
        condition=_raised(
            action=lambda: HostDescriptor.decode(token=missing_route),
        ),
        reason="descriptors without a route are rejected",
    )


def test_descriptor_validation_rejects_bad_address_port_and_metadata() -> None:
    """Every untrusted field is bounded before the descriptor is used."""
    bad_address: HostDescriptor = HostDescriptor(
        address="not a host!!",
        port=443,
        metadata={},
    )
    check(
        condition=_raised(action=bad_address.validate),
        reason="garbage addresses are rejected",
    )
    bad_port: HostDescriptor = HostDescriptor(
        address="127.0.0.1",
        port=0,
        metadata={},
    )
    check(
        condition=_raised(action=bad_port.validate),
        reason="port zero is rejected",
    )
    crowded: HostDescriptor = HostDescriptor(
        address="127.0.0.1",
        port=443,
        metadata={f"k{i}": "v" for i in range(17)},
    )
    check(
        condition=_raised(action=crowded.validate),
        reason="metadata is bounded",
    )
    bad_key: HostDescriptor = HostDescriptor(
        address="127.0.0.1",
        port=443,
        metadata={"_bad": "v"},
    )
    check(
        condition=_raised(action=bad_key.validate),
        reason="metadata keys are validated",
    )
    long_value: HostDescriptor = HostDescriptor(
        address="127.0.0.1",
        port=443,
        metadata={"k" + "a" * 60: "v" * 257},
    )
    check(
        condition=_raised(action=long_value.validate),
        reason="metadata values are bounded",
    )
    hostname: HostDescriptor = HostDescriptor(
        address="district.example.com",
        port=443,
        metadata={},
    )
    hostname.validate()


def test_metadata_parsing_session_ids_and_shell_choice() -> None:
    """Small helpers validate input and pick the platform shell."""
    expect(
        actual=metadata(values=["a=b", "c=d=e"]),
        expected={"a": "b", "c": "d=e"},
    )
    check(
        condition=_raised(action=lambda: metadata(values=["broken"])),
        reason="metadata without '=' is rejected",
    )
    expect(
        actual=session_id(requested="abc123", create=_unused_id),
        expected="abc123",
    )
    expect(
        actual=session_id(requested=None, create=lambda size: "f" * size * 2),
        expected="ffffff",
    )
    check(
        condition=_raised(
            action=lambda: session_id(requested="bad id!", create=_unused_id),
        ),
        reason="unsafe shell ids are rejected",
    )
    with patch(target="tools.district_lite.cli.system") as platform_name:
        platform_name.return_value = "Windows"
        expect(actual=shell_command(environment={}), expected=("cmd.exe",))
        expect(
            actual=shell_command(environment={"COMSPEC": "pwsh.exe"}),
            expected=("pwsh.exe",),
        )


class FakeReceiver:
    """Record receiver calls made by ``remote_action``.

    Attributes:
        calls: Receiver operations recorded in invocation order.
        has_grant: Whether the fake receiver reports an active grant.

    """

    calls: ClassVar[list[tuple[str, object]]] = []
    has_grant: ClassVar[bool] = False

    def __init__(self, *, home: Path) -> None:
        """Record construction.

        Args:
            home: Receiver home directory.

        """
        _ = home
        type(self).calls.append(("init", None))

    def connect(
        self,
        *,
        session_id: str,
        address: str,
        port: int,
        metadata: dict[str, str],
    ) -> None:
        """Record one tunnel redemption.

        Args:
            session_id: Remote shell identifier.
            address: Host IP address.
            port: Host HTTP(S) port.
            metadata: Route metadata.

        """
        type(self).calls.append(
            ("connect", (session_id, address, port, dict(metadata))),
        )

    def execute(self, *, session_id: str, arguments: tuple[str, ...]) -> int:
        """Record one remote command.

        Args:
            session_id: Remote shell identifier.
            arguments: Remote command arguments.

        Returns:
            A fixed exit status.

        """
        type(self).calls.append(("execute", (session_id, arguments)))
        return 7

    def has(self, *, session_id: str) -> bool:
        """Report whether a grant was configured to exist.

        Args:
            session_id: Remote shell identifier.

        Returns:
            The configured grant presence.

        """
        _ = session_id
        return type(self).has_grant

    def shell(self, *, session_id: str) -> int:
        """Record one remote prompt.

        Args:
            session_id: Remote shell identifier.

        Returns:
            A fixed exit status.

        """
        type(self).calls.append(("shell", session_id))
        return 5


def _options(*, arguments: tuple[str, ...]) -> Namespace:
    """Parse lite arguments for ``remote_action`` tests.

    Args:
        arguments: Command-line arguments.

    Returns:
        Parsed options namespace.

    """
    return parser().parse_args(args=arguments)


def test_remote_action_connects_executes_or_opens_a_prompt(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Each receiver action dispatches to the matching tunnel call.

    Args:
        monkeypatch: Fixture patching attributes.
        tmp_path: Scratch home directory.

    """
    FakeReceiver.calls = []
    FakeReceiver.has_grant = False
    monkeypatch.setattr(
        target="tools.district_lite.cli.Receiver",
        name=FakeReceiver,
    )
    invited: HostDescriptor = HostDescriptor(
        address="127.0.0.1",
        port=8080,
        metadata={"invitation": "invite-1"},
    )
    stream: StringIO = StringIO()
    with patch(target="tools.district_lite.cli.stdout", new=stream):
        status: int | None = remote_action(
            options=_options(arguments=("s1", "--connect")),
            identifier="s1",
            descriptor=invited,
            environment={"HOME": str(object=tmp_path)},
        )
    expect(actual=status, expected=0)
    check(
        condition=any(call[0] == "connect" for call in FakeReceiver.calls),
        reason="the invitation is redeemed",
    )
    check(
        condition="Connected to district s1" in stream.getvalue(),
        reason="a connection is announced",
    )
    executed: int | None = remote_action(
        options=_options(arguments=("s1", "echo", "hi")),
        identifier="s1",
        descriptor=None,
        environment={"HOME": str(object=tmp_path)},
    )
    expect(actual=executed, expected=7)
    FakeReceiver.has_grant = True
    prompted: int | None = remote_action(
        options=_options(arguments=("s1",)),
        identifier="s1",
        descriptor=None,
        environment={"HOME": str(object=tmp_path)},
    )
    expect(actual=prompted, expected=5)
    connected: int | None = remote_action(
        options=_options(arguments=("s1", "--connect")),
        identifier="s1",
        descriptor=None,
        environment={"HOME": str(object=tmp_path)},
    )
    expect(actual=connected, expected=0)
    FakeReceiver.has_grant = False
    skipped: int | None = remote_action(
        options=_options(arguments=("s1",)),
        identifier="s1",
        descriptor=None,
        environment={"HOME": str(object=tmp_path)},
    )
    expect(actual=skipped, expected=None)


def test_lite_run_prints_host_tokens_and_returns_remote_status(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """--encode-host prints a token and remote actions short-circuit.

    Args:
        monkeypatch: Fixture patching attributes.
        tmp_path: Scratch home directory.

    """
    FakeReceiver.calls = []
    FakeReceiver.has_grant = True
    monkeypatch.setattr(
        target="tools.district_lite.cli.Receiver",
        name=FakeReceiver,
    )
    stream: StringIO = StringIO()
    with patch(target="tools.district_lite.cli.stdout", new=stream):
        encoded: int = run(
            arguments=(
                "--encode-host",
                "203.0.113.9",
                "8443",
                "--meta",
                "name=sandbox",
            ),
            environment={"HOME": str(object=tmp_path)},
            lookup=_missing,
            execute=_no_exec,
            create_id=_unused_id,
        )
    expect(actual=encoded, expected=0)
    token_value: str = stream.getvalue().strip()
    descriptor: HostDescriptor = HostDescriptor.decode(token=token_value)
    expect(actual=descriptor.address, expected="203.0.113.9")
    expect(actual=descriptor.port, expected=8443)
    expect(actual=descriptor.metadata, expected={"name": "sandbox"})
    remote: int = run(
        arguments=("s9", "ls"),
        environment={"HOME": str(object=tmp_path)},
        lookup=_missing,
        execute=_no_exec,
        create_id=_unused_id,
    )
    expect(actual=remote, expected=7)


def _receiver(*, home: Path) -> Receiver:
    """Build a lite receiver over a scratch home.

    Args:
        home: Receiver home directory.

    Returns:
        Receiver with private state under ``home``.

    """
    return Receiver(home=home)


def test_receiver_connect_redeems_and_saves_a_grant(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A redeem round trip persists the grant for the right shell.

    Args:
        monkeypatch: Fixture patching attributes.
        tmp_path: Scratch home directory.

    """
    receiver: Receiver = _receiver(home=tmp_path)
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
        target=Receiver,
        name="_request",
        value=staticmethod(answer),
    )
    receiver.connect(
        session_id="s1",
        address="127.0.0.1",
        port=8080,
        metadata={"invitation": "inv-1", "scheme": "http"},
    )
    check(
        condition=receiver.has(session_id="s1"),
        reason="the grant was saved",
    )
    expect(
        actual=answer.calls[0]["url"],
        expected="http://127.0.0.1:8080/api/invitations/inv-1/redeem",
    )


def test_receiver_connect_rejects_bad_input_and_grants(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Malformed descriptors and grants fail closed.

    Args:
        monkeypatch: Fixture patching attributes.
        tmp_path: Scratch home directory.

    """
    receiver: Receiver = _receiver(home=tmp_path)
    check(
        condition=_raised(
            action=lambda: receiver.connect(
                session_id="s1",
                address="127.0.0.1",
                port=1,
                metadata={},
            ),
        ),
        reason="missing invitations are rejected",
    )
    check(
        condition=_raised(
            action=lambda: receiver.connect(
                session_id="s1",
                address="127.0.0.1",
                port=1,
                metadata={"invitation": "i", "scheme": "ftp"},
            ),
        ),
        reason="foreign schemes are rejected",
    )
    monkeypatch.setattr(
        target=Receiver,
        name="_request",
        value=staticmethod(Responder(answers=[{"invitation": "nope"}])),
    )
    check(
        condition=_raised(
            action=lambda: receiver.connect(
                session_id="s1",
                address="127.0.0.1",
                port=1,
                metadata={"invitation": "i"},
            ),
        ),
        reason="missing grant payloads are rejected",
    )
    monkeypatch.setattr(
        target=Receiver,
        name="_request",
        value=staticmethod(
            Responder(
                answers=[{"invitation": {"grant": {"session": "other"}}}],
            ),
        ),
    )
    check(
        condition=_raised(
            action=lambda: receiver.connect(
                session_id="s1",
                address="127.0.0.1",
                port=1,
                metadata={"invitation": "i"},
            ),
        ),
        reason="grants for other shells are rejected",
    )


def test_receiver_connect_polls_until_approved_or_timed_out(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Pending invitations display a code and poll until decided.

    Args:
        monkeypatch: Fixture patching attributes.
        tmp_path: Scratch home directory.

    """
    receiver: Receiver = _receiver(home=tmp_path)
    approved: Responder = Responder(
        answers=[
            {"requestId": "r1", "code": "123456", "pending": True},
            {"pending": False, "invitation": {"grant": {"session": "s1"}}},
        ],
    )
    monkeypatch.setattr(
        target=Receiver,
        name="_request",
        value=staticmethod(approved),
    )

    def _idle(_seconds: float) -> None:
        """Pretend to wait without sleeping.

        Args:
            _seconds: Requested delay (ignored).

        """

    monkeypatch.setattr(target="tools.district_lite.remote.sleep", name=_idle)
    stream: StringIO = StringIO()
    with patch(target="tools.district_lite.remote.stdout", new=stream):
        receiver.connect(
            session_id="s1",
            address="127.0.0.1",
            port=1,
            metadata={"invitation": "i"},
        )
    check(
        condition="Approval code: 123456" in stream.getvalue(),
        reason="the approval code is displayed",
    )
    check(
        condition=receiver.has(session_id="s1"),
        reason="the approved grant was saved",
    )
    hanging: Responder = Responder(
        answers=[
            {"requestId": "r2", "code": "1", "pending": True},
            {"requestId": "r2", "pending": True},
        ],
    )
    monkeypatch.setattr(
        target=Receiver,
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

    monkeypatch.setattr(
        target="tools.district_lite.remote.monotonic",
        name=_clock,
    )
    timed_out: bool = False
    with patch(target="tools.district_lite.remote.stdout", new=StringIO()):
        try:
            receiver.connect(
                session_id="s2",
                address="127.0.0.1",
                port=1,
                metadata={"invitation": "i"},
            )
        except TimeoutError:
            timed_out = True
    check(condition=timed_out, reason="a pending invitation times out")


def test_receiver_execute_sends_argv_and_reports_status(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Saved grants authorize argv requests and stream the output.

    Args:
        monkeypatch: Fixture patching attributes.
        tmp_path: Scratch home directory.

    """
    _ = _receiver(home=tmp_path)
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
    receiver: Receiver = _receiver(home=tmp_path)
    answer: Responder = Responder(
        answers=[{"stdout": "out", "stderr": "err", "exitCode": 3}],
    )
    monkeypatch.setattr(
        target=Receiver,
        name="_request",
        value=staticmethod(answer),
    )
    out_stream: StringIO = StringIO()
    err_stream: StringIO = StringIO()
    with (
        patch(target="tools.district_lite.remote.stdout", new=out_stream),
        patch(target="tools.district_lite.remote.stderr", new=err_stream),
    ):
        status: int = receiver.execute(
            session_id="s1",
            arguments=("echo", "hi"),
        )
    expect(actual=status, expected=3)
    expect(actual=out_stream.getvalue(), expected="out")
    expect(actual=err_stream.getvalue(), expected="err")
    expect(actual=answer.calls[0]["token"], expected="tok")
    expect(
        actual=answer.calls[0]["url"],
        expected="http://127.0.0.1:8080/api/tunnel/v1/s1/command",
    )
    missing_status: Responder = Responder(answers=[{}])
    monkeypatch.setattr(
        target=Receiver,
        name="_request",
        value=staticmethod(missing_status),
    )
    with patch(target="tools.district_lite.remote.stdout", new=StringIO()):
        expect(
            actual=receiver.execute(session_id="s1", arguments=()),
            expected=1,
        )


def test_receiver_execute_rejects_bad_or_expired_grants(
    tmp_path: Path,
) -> None:
    """Malformed, incomplete and expired grants fail closed.

    Args:
        tmp_path: Scratch home directory.

    """
    _ = _receiver(home=tmp_path)
    grant_path: Path = _grant_path(home=tmp_path, session_id="s1")
    _ = grant_path.write_text(data=dumps(obj={}), encoding="utf-8")
    receiver: Receiver = _receiver(home=tmp_path)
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
    receiver: Receiver = _receiver(home=tmp_path)
    executed: list[tuple[str, ...]] = []

    def record(*, session_id: str, arguments: tuple[str, ...]) -> int:
        """Record executed argv.

        Args:
            session_id: Remote shell identifier.
            arguments: Remote command arguments.

        Returns:
            A fixed exit status.

        """
        _ = session_id
        executed.append(arguments)
        return 0

    monkeypatch.setattr(target=receiver, name="execute", value=record)
    input_stream: StringIO = StringIO(initial_value="echo hi\nquit\n")
    output_stream: StringIO = StringIO()
    with (
        patch(target="tools.district_lite.remote.stdin", new=input_stream),
        patch(target="tools.district_lite.remote.stdout", new=output_stream),
    ):
        status: int = receiver.shell(session_id="s1")
    expect(actual=status, expected=0)
    expect(actual=executed, expected=[("echo", "hi")])
    check(
        condition="district s1>" in output_stream.getvalue(),
        reason="the prompt names the shell",
    )
    with (
        patch(
            target="tools.district_lite.remote.stdin",
            new=StringIO(initial_value=""),
        ),
        patch(target="tools.district_lite.remote.stdout", new=StringIO()),
    ):
        expect(actual=receiver.shell(session_id="s1"), expected=0)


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
        target="tools.district_lite.remote.HTTPSConnection",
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
    check(
        condition=isinstance(headers, dict),
        reason="request headers were recorded",
    )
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
        target="tools.district_lite.remote.HTTPConnection",
        name=_bound(connection=http_connection),
    )
    _ = _post(url="http://example.test", body={}, token=None)
    anonymous: object = http_connection.requests[0]["headers"]
    plain: dict[str, object] = (
        dict(cast(typ="dict[str, object]", val=anonymous))
        if isinstance(anonymous, dict)
        else {}
    )
    check(
        condition="Authorization" not in plain,
        reason="anonymous requests send no bearer header",
    )
    refused: FakeConnection = FakeConnection(
        answer=FakeResponse(status=500, body=b"{}"),
    )
    monkeypatch.setattr(
        target="tools.district_lite.remote.HTTPConnection",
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
        target="tools.district_lite.remote.HTTPConnection",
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
        target="tools.district_lite.remote.HTTPConnection",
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
