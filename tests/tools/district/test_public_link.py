# Copyright (c) 2026 Project contributors.
"""Public link persistence and shortener tests."""

from __future__ import annotations

from typing import TYPE_CHECKING

from district.public_link import (
    PublicSessionLink,
    clear_base,
    invitation_link,
    public_base_path,
    publish_base,
    session_link,
)

from .helpers import check, expect

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import pytest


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


class FakeResponse:
    """Stand in for ``http.client.HTTPResponse``."""

    def __init__(self, *, status: int, body: bytes) -> None:
        """Record one canned status and payload.

        Args:
            status: HTTP status.
            body: Response payload.

        """
        self.status: int = status
        self._body: bytes = body

    def read(self) -> bytes:
        """Return the payload.

        Returns:
            Response body bytes.

        """
        return self._body


class FakeConnection:
    """Record shortener requests and answer with a canned response.

    Attributes:
        requests: Recorded ``request`` call arguments.
        answer: Response returned by ``getresponse``.
        closed: Whether ``close`` was called.

    """

    def __init__(self, *, answer: FakeResponse) -> None:
        """Bind the fake to one canned outcome.

        Args:
            answer: Canned response.

        """
        self.answer: FakeResponse = answer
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
        """Record one request.

        Args:
            method: HTTP method.
            url: Request path.
            body: Encoded request body.
            headers: Request headers.

        """
        self.requests.append(
            {"method": method, "url": url, "body": body, "headers": headers},
        )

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


def _short_ok(*, url: str) -> str:
    """Return a deterministic short URL.

    Args:
        url: Long URL.

    Returns:
        A fixed HTTPS short URL.

    """
    _ = url
    return "https://shrtr.example/abc"


def _short_broken(*, url: str) -> str:
    """Fail the way a dead shortener does.

    Args:
        url: Long URL.

    Returns:
        Nothing; always raises.

    Raises:
        OSError: Always.

    """
    _ = url
    msg: str = "offline"
    raise OSError(msg)


def test_publish_base_validates_https_and_writes_state(tmp_path: Path) -> None:
    """Only public HTTPS bases are advertised.

    Args:
        tmp_path: Scratch home directory.

    """
    check(
        condition=_raised(
            action=lambda: publish_base(
                home=tmp_path,
                url="http://insecure.example",
                lan_url="http://127.0.0.1",
            ),
        ),
        reason="plain HTTP bases are rejected",
    )
    publish_base(
        home=tmp_path,
        url="https://public.example/",
        lan_url="http://127.0.0.1:8000",
    )
    text: str = public_base_path(home=tmp_path).read_text(encoding="utf-8")
    check(
        condition='"public_url": "https://public.example"' in text,
        reason="the advertised base is persisted",
    )
    clear_base(home=tmp_path)
    check(
        condition=not public_base_path(home=tmp_path).exists(),
        reason="the advertisement is removed",
    )


def test_session_and_invitation_links_shorten_or_fall_back(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Links preserve the path and degrade when shortening fails.

    Args:
        monkeypatch: Fixture patching attributes.
        tmp_path: Scratch home directory.

    """
    expect(actual=session_link(home=tmp_path, session_id="s1"), expected=None)
    expect(
        actual=invitation_link(home=tmp_path, invitation_id="i1"),
        expected=None,
    )
    publish_base(
        home=tmp_path,
        url="https://public.example",
        lan_url="http://127.0.0.1",
    )
    monkeypatch.setattr(target="district.public_link._shorten", name=_short_ok)
    session: PublicSessionLink | None = session_link(
        home=tmp_path,
        session_id="a b",
    )
    check(condition=session is not None, reason="a session link is minted")
    if session is not None:
        expect(
            actual=session.url,
            expected=("https://public.example/district/session/v1/a%20b"),
        )
        expect(actual=session.short_url, expected="https://shrtr.example/abc")
    invited: PublicSessionLink | None = invitation_link(
        home=tmp_path,
        invitation_id="i9",
    )
    check(condition=invited is not None, reason="an invitation link is minted")
    if invited is not None:
        expect(
            actual=invited.url,
            expected="https://public.example/district/invitation/v1/i9",
        )
    monkeypatch.setattr(
        target="district.public_link._shorten",
        name=_short_broken,
    )
    degraded: PublicSessionLink | None = session_link(
        home=tmp_path,
        session_id="s1",
    )
    check(
        condition=degraded is not None and degraded.short_url == degraded.url,
        reason="the long URL survives a dead shortener",
    )
    degraded_invite: PublicSessionLink | None = invitation_link(
        home=tmp_path,
        invitation_id="i9",
    )
    check(
        condition=(
            degraded_invite is not None
            and degraded_invite.short_url == degraded_invite.url
        ),
        reason="the invitation URL survives a dead shortener",
    )
    path: Path = public_base_path(home=tmp_path)
    _ = path.write_text(data="not json", encoding="utf-8")
    expect(actual=session_link(home=tmp_path, session_id="s1"), expected=None)
    _ = path.write_text(data='{"public_url": "https://x"}', encoding="utf-8")
    expect(actual=session_link(home=tmp_path, session_id="s1"), expected=None)
    check(
        condition=invitation_link(home=tmp_path, invitation_id="i")
        is not None,
        reason="invitation links need only the public base",
    )
    _ = path.write_text(data='{"lan_url": "http://x"}', encoding="utf-8")
    expect(
        actual=invitation_link(home=tmp_path, invitation_id="i"),
        expected=None,
    )


def test_shortener_contract(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """The shortener POST decodes only HTTPS short URLs.

    Args:
        monkeypatch: Fixture patching attributes.
        tmp_path: Scratch home directory.

    """
    connection: FakeConnection = FakeConnection(
        answer=FakeResponse(status=201, body=b'{"short_url": "https://s/x"}'),
    )
    monkeypatch.setattr(
        target="district.public_link.HTTPSConnection",
        name=_bound(connection=connection),
    )
    publish_base(
        home=tmp_path,
        url="https://public.example",
        lan_url="http://127.0.0.1",
    )
    link: PublicSessionLink | None = session_link(
        home=tmp_path,
        session_id="s1",
    )
    check(condition=link is not None, reason="a link is minted")
    if link is not None:
        expect(actual=link.short_url, expected="https://s/x")
    check(condition=connection.closed, reason="connections are closed")
    refused: FakeConnection = FakeConnection(
        answer=FakeResponse(status=500, body=b"{}"),
    )
    monkeypatch.setattr(
        target="district.public_link.HTTPSConnection",
        name=_bound(connection=refused),
    )
    fallback: PublicSessionLink | None = session_link(
        home=tmp_path,
        session_id="s1",
    )
    check(
        condition=fallback is not None and fallback.short_url == fallback.url,
        reason="refusals fall back to the long URL",
    )
    bad_url: FakeConnection = FakeConnection(
        answer=FakeResponse(status=201, body=b'{"short_url": "http://s/x"}'),
    )
    monkeypatch.setattr(
        target="district.public_link.HTTPSConnection",
        name=_bound(connection=bad_url),
    )
    degraded: PublicSessionLink | None = session_link(
        home=tmp_path,
        session_id="s1",
    )
    check(
        condition=degraded is not None and degraded.short_url == degraded.url,
        reason="non-HTTPS answers are refused",
    )
