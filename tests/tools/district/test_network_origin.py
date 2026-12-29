# Copyright (c) 2026 Project contributors.
"""Test public-address discovery and the tunnel's client address."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final, final

from district import network_origin
from district.network_origin import (
    PublicAddresses,
    discover_public_addresses,
    request_public_address,
)

from .helpers import expect

if TYPE_CHECKING:
    import pytest


def test_forwarded_address_identifies_the_browser() -> None:
    """A tunnel's first forwarded public address is the browser's."""
    expect(
        actual=request_public_address(
            headers={"x-forwarded-for": "8.8.8.8, 127.0.0.1"},
            direct_address="127.0.0.1",
        ),
        expected="8.8.8.8",
    )


def test_private_or_absent_client_addresses_are_not_public() -> None:
    """LAN, loopback and malformed values never count as public."""
    for headers, direct in (
        ({"x-forwarded-for": "192.168.1.20"}, "127.0.0.1"),
        ({"x-forwarded-for": "not-an-ip"}, "127.0.0.1"),
        ({}, "192.168.1.20"),
        ({}, ""),
    ):
        expect(
            actual=request_public_address(
                headers=headers,
                direct_address=direct,
            ),
            expected=None,
        )
    expect(
        actual=request_public_address(
            headers={"x-real-ip": "8.8.4.4"},
            direct_address="127.0.0.1",
        ),
        expected="8.8.4.4",
    )


class _Probe:
    """Answer scripted address sets and count how often it is asked."""

    def __init__(self, *, answers: list[frozenset[str]]) -> None:
        """Script the answers.

        Args:
            answers: One address set per probe, in order.

        """
        self.answers: list[frozenset[str]] = answers
        self.calls: int = 0

    def __call__(self) -> frozenset[str]:
        """Return the next scripted answer.

        Returns:
            The addresses this probe learned.

        """
        self.calls += 1
        return self.answers[min(self.calls, len(self.answers)) - 1]


class _Clock:
    """A clock the test advances by hand."""

    def __init__(self) -> None:
        """Start at zero."""
        self.now: float = 0.0

    def __call__(self) -> float:
        """Return the current time.

        Returns:
            Seconds on the hand-set clock.

        """
        return self.now


def test_addresses_are_learned_lazily_and_reused() -> None:
    """Nothing is probed until asked, and a fresh result is reused."""
    probe: _Probe = _Probe(answers=[frozenset({"8.8.8.8"})])
    clock: _Clock = _Clock()
    cache: PublicAddresses = PublicAddresses(
        probe=probe,
        clock=clock,
        refresh_seconds=60.0,
    )
    expect(actual=probe.calls, expected=0)
    expect(actual=cache.current(), expected=frozenset({"8.8.8.8"}))
    clock.now = 59.0
    expect(actual=cache.current(), expected=frozenset({"8.8.8.8"}))
    expect(actual=probe.calls, expected=1)


def test_a_rotated_address_is_relearned_after_the_interval() -> None:
    """An ISP address change is picked up without restarting District."""
    rotated: frozenset[str] = frozenset({"9.9.9.9", "2001:db8::1"})
    probe: _Probe = _Probe(answers=[frozenset({"8.8.8.8"}), rotated])
    clock: _Clock = _Clock()
    cache: PublicAddresses = PublicAddresses(
        probe=probe,
        clock=clock,
        refresh_seconds=60.0,
    )
    expect(actual=cache.current(), expected=frozenset({"8.8.8.8"}))
    clock.now = 60.0
    expect(actual=cache.current(), expected=rotated)


def test_a_failed_probe_keeps_the_last_known_addresses() -> None:
    """Going offline does not forget the host, and is not retried at once."""
    probe: _Probe = _Probe(answers=[frozenset({"8.8.8.8"}), frozenset()])
    clock: _Clock = _Clock()
    cache: PublicAddresses = PublicAddresses(
        probe=probe,
        clock=clock,
        refresh_seconds=60.0,
    )
    _ = cache.current()
    clock.now = 61.0
    expect(actual=cache.current(), expected=frozenset({"8.8.8.8"}))
    clock.now = 62.0
    _ = cache.current()
    expect(actual=probe.calls, expected=2)


@final
class _Answer:
    """One scripted reply from a discovery host."""

    def __init__(self, *, status: int, body: bytes) -> None:
        """Script the reply.

        Args:
            status: HTTP status to report.
            body: Response body.

        """
        self.status: int = status
        self._body: bytes = body

    def read(self) -> bytes:
        """Return the body.

        Returns:
            The scripted bytes.

        """
        return self._body


type Reply = _Answer | type[OSError]


@final
class _Hosts:
    """Stand in for ``HTTPSConnection`` against scripted discovery hosts.

    Attributes:
        replies: What each discovery host answers, or the error it raises.

    """

    replies: Final[dict[str, Reply]] = {}

    def __init__(self, *, host: str, timeout: float) -> None:
        """Remember which host is being asked.

        Args:
            host: Discovery host name.
            timeout: Ignored request timeout.

        """
        self.host: str = host
        _ = timeout

    def request(self, *, method: str, url: str) -> None:
        """Fail like a refused connection when the script says so.

        Args:
            method: Ignored HTTP method.
            url: Ignored request path.

        Raises:
            OSError: When this host is scripted to be unreachable.

        """
        _ = (method, url)
        reply: Reply = self.replies[self.host]
        if not isinstance(reply, _Answer):
            raise reply

    def getresponse(self) -> _Answer:
        """Return the scripted reply.

        Returns:
            The reply for this host.

        """
        reply: Reply = self.replies[self.host]
        if not isinstance(reply, _Answer):
            raise reply
        return reply

    def close(self) -> None:
        """Release nothing."""


def test_discovery_collects_both_ip_families(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A dual-stack host learns its IPv4 and IPv6 public addresses.

    Args:
        monkeypatch: Pytest patch helper.

    """
    _Hosts.replies.clear()
    _Hosts.replies.update(
        {
            "api.ipify.org": _Answer(status=200, body=b"8.8.8.8\n"),
            "api6.ipify.org": _Answer(status=200, body=b"2001:4860::8888"),
        },
    )
    monkeypatch.setattr(
        target=network_origin,
        name="HTTPSConnection",
        value=_Hosts,
    )
    expect(
        actual=discover_public_addresses(),
        expected=frozenset({"8.8.8.8", "2001:4860::8888"}),
    )


def test_discovery_skips_failed_unusable_and_private_replies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Errors, bad statuses and non-public answers add nothing.

    Args:
        monkeypatch: Pytest patch helper.

    """
    monkeypatch.setattr(
        target=network_origin,
        name="HTTPSConnection",
        value=_Hosts,
    )
    scripts: tuple[tuple[Reply, Reply], ...] = (
        (OSError, _Answer(status=500, body=b"8.8.8.8")),
        (_Answer(status=200, body=b"192.168.1.5"), OSError),
        (_Answer(status=200, body=b"\xff"), _Answer(status=200, body=b"x")),
    )
    for first, second in scripts:
        _Hosts.replies.clear()
        _Hosts.replies.update(
            {"api.ipify.org": first, "api6.ipify.org": second},
        )
        expect(actual=discover_public_addresses(), expected=frozenset[str]())
