# Copyright (c) 2026 Project contributors.
"""Exercise the in-memory URI shortener's full API and failure paths."""

from __future__ import annotations

from typing import TYPE_CHECKING

from bowman.errors import SessionError
from bowman.shortener import Constants, UriShortener

from .helpers import check, expect

if TYPE_CHECKING:
    import pytest


def test_create_resolve_delete_and_list() -> None:
    """Generated codes round-trip through resolve, list, and delete."""
    shortener: UriShortener = UriShortener()
    code: str = shortener.create(uri="district://run/abc")
    expect(actual=len(code), expected=Constants.code_length)
    expect(
        actual=shortener.unshorten(code=code),
        expected="district://run/abc",
    )
    expect(actual=shortener.items(), expected=((code, "district://run/abc"),))
    expect(actual=shortener.delete(code=code), expected="district://run/abc")
    expect(actual=shortener.items(), expected=())


def test_alias_registration_and_conflicts() -> None:
    """Aliases are validated, stored, and protected from reuse."""
    shortener: UriShortener = UriShortener()
    expect(
        actual=shortener.create(uri="https://example.com/x", alias="go1"),
        expected="go1",
    )
    expect(
        actual=shortener.unshorten(code="go1"),
        expected="https://example.com/x",
    )
    for alias in ("1abc", "has space", "a" * (Constants.max_alias + 1)):
        raised: bool = False
        try:
            shortener.create(uri="https://example.com/y", alias=alias)
        except SessionError:
            raised = True
        check(condition=raised, reason="invalid aliases must be rejected")
    raised = False
    try:
        shortener.create(uri="https://example.com/z", alias="go1")
    except SessionError:
        raised = True
    check(condition=raised, reason="taken aliases must be rejected")


def test_unusable_targets_and_unknown_codes() -> None:
    """Unusable URIs and unknown codes raise ``SessionError``."""
    shortener: UriShortener = UriShortener()
    for uri in ("no-scheme", "https://"):
        raised: bool = False
        try:
            shortener.create(uri=uri)
        except SessionError:
            raised = True
        check(condition=raised, reason="unusable URIs must be rejected")
    raised = False
    try:
        shortener.unshorten(code="absent")
    except SessionError:
        raised = True
    check(condition=raised, reason="unknown codes must fail to resolve")
    raised = False
    try:
        shortener.delete(code="absent")
    except SessionError:
        raised = True
    check(condition=raised, reason="unknown codes must fail to delete")


def test_mint_retries_and_exhausts(monkeypatch: pytest.MonkeyPatch) -> None:
    """Colliding mints retry until the attempt budget runs out.

    Args:
        monkeypatch: Fixture patching attributes.

    """

    def seed_stub(**_kwargs: object) -> str:
        """Return a constant mint seed to force collisions.

        Args:
            _kwargs: Ignored token-generation keyword arguments.

        Returns:
            The constant seed.

        """
        return "seed"

    monkeypatch.setattr(
        target="bowman.shortener.token_urlsafe",
        name=seed_stub,
    )
    shortener: UriShortener = UriShortener()
    first: str = shortener.create(uri="district://run/abc")
    check(condition=bool(first), reason="the first mint should succeed")
    raised: bool = False
    try:
        shortener.create(uri="district://run/abc")
    except SessionError:
        raised = True
    check(
        condition=raised,
        reason="colliding mints must exhaust their retries",
    )
