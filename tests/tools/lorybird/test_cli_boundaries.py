# Copyright (c) 2026
"""Exercise actual local CLI parsing, scope, transport and file boundaries."""

from __future__ import annotations

from base64 import b64encode
from io import StringIO
from json import dumps, loads
from os import stat_result
from stat import S_IFSOCK
from time import time
from typing import TYPE_CHECKING, Final, Self, cast
from uuid import UUID

import pytest

from tools.lorybird import cli

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path
    from types import TracebackType

VM: Final[UUID] = UUID(hex="a7c92f10-1111-2222-3333-444444444444")
SESSION: Final[UUID] = UUID(hex="11111111-2222-3333-4444-555555555555")
TOKEN: Final[str] = "a" * 64
COPY_WAIT: Final[float] = 130.0
PNG: Final[bytes] = b"\x89PNG\r\n\x1a\nfixture"


def descriptor(*, path: Path, guest: bool = True) -> cli.Connection:
    """Create an in-memory scoped descriptor for a synthetic transport.

    Args:
        path: Isolated fixture location.
        guest: Whether the token is guest-bound.

    Returns:
        Synthetic connection, never opening its path.

    """
    return cli.Connection(
        socket_path=path / "rpc.sock",
        token=TOKEN,
        session=SESSION,
        expiry=time() + 60,
        vm_id=VM if guest else None,
    )


def fixture_session(
    *,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[Path, dict[str, object]]:
    """Construct a private descriptor and synthetic local socket metadata.

    Args:
        tmp_path: Isolated filesystem root.
        monkeypatch: Fixture controlling the temp directory and socket stat.

    Returns:
        Actual descriptor path and its JSON fields.

    """
    folder: Path = tmp_path / ("lory-" + str(object=SESSION).upper()[:12])
    folder.mkdir(mode=0o700)
    path: Path = folder / "session.json"
    endpoint: Path = folder / "rpc.sock"
    endpoint.touch(mode=0o600)
    real_lstat: Callable[[Path], stat_result] = type(endpoint).lstat

    def fake_lstat(value: Path) -> stat_result:
        """Represent one expected Unix socket without creating a listener.

        Args:
            value: Path inspected by the connection validator.

        Returns:
            Real metadata except for the exact synthetic socket mode.

        """
        info: stat_result = real_lstat(value)
        if value == endpoint:
            return stat_result((S_IFSOCK | 0o600, *info[1:]))
        return info

    monkeypatch.setattr(
        target=cli,
        name="gettempdir",
        value=lambda: str(object=tmp_path),
    )
    monkeypatch.setattr(target=type(endpoint), name="lstat", value=fake_lstat)
    fields: dict[str, object] = {
        "socket": str(object=endpoint),
        "token": TOKEN,
        "session": str(object=SESSION),
        "expiry": time() + 60 - cli.Constants.swift_epoch,
        "vmID": str(object=VM),
    }
    path.write_text(data=dumps(obj=fields), encoding="utf-8")
    path.chmod(mode=0o600)
    return path, fields


def test_verified_session(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Read an actual private descriptor with matching scoped metadata.

    Args:
        monkeypatch: Pytest scoped replacement fixture.
        tmp_path: Pytest private temporary directory.

    """
    path, _ = fixture_session(tmp_path=tmp_path, monkeypatch=monkeypatch)
    connection: cli.Connection = cli.connection(path=path)
    if connection.vm_id != VM or connection.session != SESSION:
        pytest.fail(reason="Session identity was not preserved.")


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("token", "bad", "Invalid session"),
        ("token", "g" * 64, "Invalid session"),
        ("session", 2, "Invalid session"),
        ("expiry", True, "Invalid session"),
        ("expiry", float("inf"), "Invalid session"),
        ("vmID", 5, "Invalid session"),
        ("expiry", 0, "Expired"),
        ("socket", "/unrelated/rpc.sock", "Expired"),
    ],
)
def test_invalid_session_fields(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    field: str,
    value: object,
    message: str,
) -> None:
    """Reject malformed, infinite, expired or wrongly scoped descriptors.

    Args:
        field: Exact request field under test.
        message: Expected diagnostic or response text.
        monkeypatch: Pytest scoped replacement fixture.
        tmp_path: Pytest private temporary directory.
        value: Exact input value under test.

    """
    path, fields = fixture_session(tmp_path=tmp_path, monkeypatch=monkeypatch)
    fields[field] = value
    path.write_text(data=dumps(obj=fields), encoding="utf-8")
    with pytest.raises(expected_exception=ValueError, match=message):
        cli.connection(path=path)


def test_wrong_descriptor_name(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject alternate descriptor filenames even with valid contents.

    Args:
        monkeypatch: Pytest scoped replacement fixture.
        tmp_path: Pytest private temporary directory.

    """
    path, _ = fixture_session(tmp_path=tmp_path, monkeypatch=monkeypatch)
    alternative: Path = path.with_name(name="other.json")
    path.rename(target=alternative)
    with pytest.raises(expected_exception=ValueError, match="Expired"):
        cli.connection(path=alternative)


class Transport:
    """A deterministic synthetic local transport, no socket is created."""

    def __init__(
        self,
        *,
        frames: tuple[dict[str, object], ...],
        tail: bytes = b"",
    ) -> None:
        """Initialize response templates and an optional invalid byte tail.

        Args:
            frames: Templates whose identity is filled from the sent request.
            tail: Unframed bytes appended for a negative control.

        """
        self.frames = frames
        self.tail = tail
        self.buffer = b""
        self.timeout = 0.0
        self.sent: dict[str, object] = {}

    def __enter__(self) -> Self:
        """Return the synthetic channel.

        Returns:
            The same synthetic context-managed peer.

        """
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Leave the synthetic channel without closing real resources.

        Args:
            exc_type: Exception type on context exit.
            exc_value: Exception value on context exit.
            traceback: Exception traceback on context exit.

        """

    def settimeout(self, value: float) -> None:
        """Record the client timeout for assertion.

        Args:
            value: Exact input value under test.

        """
        self.timeout = value

    @staticmethod
    def connect(address: str) -> None:
        """Observe the requested private local socket path.

        Args:
            address: Expected fixture endpoint address.

        """
        if not address.endswith("/rpc.sock"):
            pytest.fail(reason="Unexpected transport endpoint.")

    def sendall(self, body: bytes) -> None:
        """Echo request identity into deterministic frame templates.

        Args:
            body: Encoded request bytes.

        """
        value: object = loads(s=body)
        if not isinstance(value, dict):
            pytest.fail(reason="Request was not a JSON object.")
        self.sent = cast(typ="dict[str, object]", val=value)
        command: object = self.sent["command"]
        if not isinstance(command, dict):
            pytest.fail(reason="Request command was not a JSON object.")
        identity: object = cast(typ="dict[str, object]", val=command).get("id")
        self.buffer = (
            b"".join(
                (dumps(obj={"id": identity, **row}) + "\n").encode()
                for row in self.frames
            )
            + self.tail
        )

    def recv(self, size: int) -> bytes:
        """Read a bounded slice of the synthetic response.

        Args:
            size: Maximum fixture read size.

        Returns:
            Bounded synthetic response bytes.

        """
        chunk, self.buffer = self.buffer[:size], self.buffer[size:]
        return chunk


def patch_transport(
    *,
    monkeypatch: pytest.MonkeyPatch,
    transport: Transport,
) -> None:
    """Replace the socket boundary with a synthetic typed factory.

    Args:
        monkeypatch: Isolated test fixture.
        transport: Exact synthetic response channel.

    """

    def factory(**options: int) -> Transport:
        """Return the fixture for the expected local socket family.

        Args:
            options: Exact local socket family and type.

        Returns:
            Deterministic synthetic transport.

        """
        if options != {"family": cli.AF_UNIX, "type": cli.SOCK_STREAM}:
            pytest.fail(reason="Unexpected synthetic socket options.")
        return transport

    monkeypatch.setattr(target=cli, name="socket", value=factory)


def test_actual_request_progress(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Decode actual framed client protocol with progress and final receipt.

    Args:
        monkeypatch: Pytest scoped replacement fixture.
        tmp_path: Pytest private temporary directory.

    """
    transport: Transport = Transport(
        frames=(
            {
                "ok": True,
                "message": "progress",
                "progress": {
                    "bytesCopied": 2,
                    "filesVerified": 0,
                    "stage": "copy",
                },
            },
            {"ok": True, "message": "done", "copyResult": {"complete": True}},
        ),
    )
    patch_transport(monkeypatch=monkeypatch, transport=transport)
    output: StringIO = StringIO()
    monkeypatch.setattr(target=cli, name="stdout", value=output)
    result: dict[str, cli.WireValue] = cli.request(
        target=descriptor(path=tmp_path),
        action=cli.Action(
            operation="copy",
            copy={"timeoutSeconds": 120},
            emit_progress=True,
        ),
    )
    if (
        result["copyResult"] != {"complete": True}
        or transport.sent["token"] != TOKEN
        or transport.timeout != COPY_WAIT
        or "bytesCopied" not in output.getvalue()
    ):
        pytest.fail(reason="Client did not preserve framed transfer progress.")


@pytest.mark.parametrize(
    ("frames", "tail", "message"),
    [
        (
            ({"id": str(object=VM), "ok": True, "message": "bad"},),
            b"",
            "Mismatched",
        ),
        (({"ok": "yes", "message": "bad"},), b"", "Malformed"),
        (({"ok": True, "message": 4},), b"", "Malformed"),
        (({"ok": True, "message": "ok", "png": 42},), b"", "Malformed"),
        (({"ok": True, "message": "ok"},), b"extra", "Unexpected bytes"),
        (
            ({"ok": True, "message": "progress", "progress": "bad"},),
            b"",
            "Unexpected progress",
        ),
        ((), b"", "Missing or truncated"),
    ],
)
def test_malformed_transport(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    frames: tuple[dict[str, object], ...],
    tail: bytes,
    message: str,
) -> None:
    """Refuse invalid, mismatched and truncated responses without a socket.

    Args:
        frames: Deterministic response frames.
        message: Expected diagnostic or response text.
        monkeypatch: Pytest scoped replacement fixture.
        tail: Incomplete trailing frame.
        tmp_path: Pytest private temporary directory.

    """
    transport: Transport = Transport(frames=frames, tail=tail)
    patch_transport(monkeypatch=monkeypatch, transport=transport)
    with pytest.raises(expected_exception=ValueError, match=message):
        cli.request(
            target=descriptor(path=tmp_path),
            action=cli.Action(operation="status"),
        )


@pytest.mark.parametrize(
    ("guest", "action", "message"),
    [
        (False, cli.Action(operation="run"), "guest-specific"),
        (True, cli.Action(operation="expose"), "match guest"),
        (
            True,
            cli.Action(operation="status", target="deadbeef"),
            "match guest",
        ),
        (
            True,
            cli.Action(operation="run", run={"timeoutSeconds": 121}),
            "timeout",
        ),
        (
            True,
            cli.Action(operation="copy", copy={"timeoutSeconds": 601}),
            "timeout",
        ),
        (True, cli.Action(operation="unknown"), "Unsupported"),
    ],
)
def test_request_authority(
    tmp_path: Path,
    *,
    guest: bool,
    action: cli.Action,
    message: str,
) -> None:
    """Reject cross-instance authority and invalid bounded requests locally.

    Args:
        action: Exact operation payload.
        guest: Whether the fixture uses guest authority.
        message: Expected diagnostic or response text.
        tmp_path: Pytest private temporary directory.

    """
    with pytest.raises(expected_exception=ValueError, match=message):
        cli.validate_request(
            target=descriptor(path=tmp_path, guest=guest),
            action=action,
        )


def test_png_exact_bytes(tmp_path: Path) -> None:
    """Save exact screenshot bytes exclusively to the requested file.

    Args:
        tmp_path: Pytest private temporary directory.

    """
    path: Path = tmp_path / "output.png"
    value: str = b64encode(s=PNG).decode()
    if (
        cli.save_png(png=value, path=path) != str(object=path)
        or path.read_bytes() != PNG
    ):
        pytest.fail(reason="Screenshot bytes changed.")
    with pytest.raises(expected_exception=FileExistsError):
        cli.save_png(png=value, path=path)
    with pytest.raises(expected_exception=ValueError, match="Specify"):
        cli.save_png(png=value, path=None)
    with pytest.raises(expected_exception=ValueError, match="not a PNG"):
        cli.save_png(png=b64encode(s=b"bad").decode(), path=tmp_path / "bad")


def test_copy_bounds(tmp_path: Path) -> None:
    """Reject missing separator, unknown root and traversal.

    Args:
        tmp_path: Pytest private temporary directory.

    """
    for spec, message in (
        ("no-colon", "SOURCE:DESTINATION"),
        ("/absolute:file", "canonical exchange"),
        ("file:../escape", "relative"),
        ("a:", "relative"),
    ):
        with pytest.raises(expected_exception=ValueError, match=message):
            cli.copy_action(spec=spec, exchange_root=None)
    root: Path = tmp_path.resolve()
    action: cli.Action = cli.copy_action(
        spec=f"result:{root}/result",
        exchange_root=root,
        pulling=True,
    )
    if action.copy != {
        "source": "result",
        "destination": "result",
        "timeoutSeconds": 120,
        "direction": "pull",
    }:
        pytest.fail(reason="Guest pull direction or path changed.")
