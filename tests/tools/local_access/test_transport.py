# Copyright (c) 2026 Project contributors.
"""Tests for the listener isolation adapters."""

from __future__ import annotations

from ipaddress import IPv4Address
from pathlib import Path
from shutil import rmtree
from socket import AF_UNIX, SOCK_STREAM, socket
from tempfile import mkdtemp
from typing import TYPE_CHECKING, Final, final

import pytest
from local_access.errors import LocalAccessError
from local_access.transport import (
    ListenerProof,
    TransportConstants,
    UnixSocketProof,
    listener_diagnostics,
    private_listener,
    public_listener,
)

from .helpers import expect

if TYPE_CHECKING:
    from collections.abc import Iterator

    from starlette.types import ASGIApp, Message, Receive, Scope, Send


@final
class Constants:
    """Group the fixtures of this module.

    Attributes:
        private: Address of the isolated listener.

    """

    private: Final[str] = "192.168.1.23"


class Recorder:
    """ASGI application remembering the scope it was called with."""

    def __init__(self) -> None:
        """Start without a scope."""
        self.scope: Scope = {}

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        """Store the scope.

        Args:
            scope: Connection scope.
            receive: Unused.
            send: Unused.

        """
        del receive, send
        self.scope = scope


async def _receive() -> Message:
    """Provide no messages.

    Returns:
        An empty disconnect message.

    """
    return {"type": "http.disconnect"}


async def _send(message: Message) -> None:
    """Discard a message.

    Args:
        message: Ignored.

    """
    del message


def _scope(*, server: object, kind: str = "http") -> Scope:
    """Build a scope carrying a forged destination claim.

    Args:
        server: Value for the ``server`` entry.
        kind: Scope type.

    Returns:
        The scope.

    """
    return {
        "type": kind,
        "server": server,
        "extensions": {TransportConstants.extension: "6.6.6.6"},
    }


@pytest.mark.anyio
@pytest.mark.parametrize(
    argnames=("server", "kind", "vouched"),
    argvalues=[
        ((Constants.private, 80), "http", Constants.private),
        (("10.0.0.9", 80), "http", None),
        (None, "http", None),
        ((Constants.private, 80), "websocket", None),
    ],
)
async def test_private_listener_vouches_only_its_own_address(
    server: object,
    kind: str,
    vouched: str | None,
) -> None:
    """Forged claims are stripped; only a matching server address is kept.

    Args:
        server: ASGI ``server`` value.
        kind: Scope type.
        vouched: Expected destination extension.

    """
    inner: Recorder = Recorder()
    adapter: ASGIApp = private_listener(app=inner, address=Constants.private)
    await adapter(_scope(server=server, kind=kind), _receive, _send)
    expect(
        actual=inner.scope["extensions"].get(TransportConstants.extension),
        expected=vouched,
    )


@pytest.mark.anyio
async def test_public_listener_never_vouches() -> None:
    """A public adapter strips claims and adds none."""
    inner: Recorder = Recorder()
    adapter: ListenerProof = public_listener(
        app=inner,
        address=Constants.private,
    )
    await adapter(
        scope=_scope(server=(Constants.private, 80)),
        receive=_receive,
        send=_send,
    )
    expect(actual=inner.scope["extensions"], expected={})
    expect(
        actual=listener_diagnostics(adapter=adapter),
        expected={
            "address": Constants.private,
            "asserted_isolated": False,
            "network_isolation_verified": False,
        },
    )


@pytest.mark.parametrize(
    argnames="address",
    argvalues=[
        "127.0.0.1",
        "169.254.0.1",
        str(object=IPv4Address(address=0)),
        "8.8.8.8",
        "224.0.0.1",
    ],
)
def test_unsafe_listener_addresses_are_rejected(address: str) -> None:
    """Only private unicast addresses may be vouched for.

    Args:
        address: Candidate listener address.

    """
    with pytest.raises(expected_exception=LocalAccessError, match="private"):
        _ = private_listener(app=Recorder(), address=address)


@pytest.fixture
def socket_dir() -> Iterator[Path]:
    """Provide a short private directory (AF_UNIX paths are length-limited).

    Yields:
        The directory.

    """
    directory: Path = Path(mkdtemp(prefix="la", dir=Path("/") / "tmp"))
    directory.chmod(mode=0o700)
    try:
        yield directory
    finally:
        rmtree(path=directory)


def _chmod(*, path: Path, mode: int) -> None:
    """Change permissions outside any event loop.

    Args:
        path: File to change.
        mode: Permission bits.

    """
    path.chmod(mode=mode)


def _touch(*, path: Path) -> None:
    """Create a small regular file outside any event loop.

    Args:
        path: File to create.

    """
    _ = path.write_text(data="x", encoding="utf-8")


@pytest.mark.anyio
async def test_unix_socket_is_trusted_only_when_protected(
    socket_dir: Path,
) -> None:
    """A user-only socket in a user-only directory is vouched for.

    Args:
        socket_dir: Private directory.

    """
    path: Path = socket_dir / "s"
    listener: socket = socket(family=AF_UNIX, type=SOCK_STREAM)
    try:
        listener.bind(str(object=path))
        _chmod(path=path, mode=0o600)
        inner: Recorder = Recorder()
        adapter: ASGIApp = UnixSocketProof(
            app=inner,
            socket_path=path,
            destination=Constants.private,
        )
        await adapter(_scope(server=None), _receive, _send)
        expect(
            actual=inner.scope["extensions"][TransportConstants.extension],
            expected=Constants.private,
        )
        _chmod(path=path, mode=0o666)
        await adapter(_scope(server=None), _receive, _send)
        expect(actual=inner.scope["extensions"], expected={})
        await adapter(_scope(server=None, kind="websocket"), _receive, _send)
        expect(actual=inner.scope["extensions"], expected={})
    finally:
        listener.close()


@pytest.mark.anyio
async def test_missing_or_non_socket_paths_are_untrusted(
    socket_dir: Path,
) -> None:
    """A missing path or a regular file earns no proof.

    Args:
        socket_dir: Private directory.

    """
    inner: Recorder = Recorder()
    regular: Path = socket_dir / "file"
    _touch(path=regular)
    for path in (socket_dir / "absent", regular):
        adapter: ASGIApp = UnixSocketProof(
            app=inner,
            socket_path=path,
            destination=Constants.private,
        )
        await adapter(_scope(server=None), _receive, _send)
        expect(actual=inner.scope["extensions"], expected={})
    with pytest.raises(expected_exception=LocalAccessError):
        _ = UnixSocketProof(
            app=inner,
            socket_path=regular,
            destination="127.0.0.1",
        )
