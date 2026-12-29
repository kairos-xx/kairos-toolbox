# Copyright (c) 2026 Project contributors.
"""Tests for build-piece identity and requirement fingerprints."""

from __future__ import annotations

from re import fullmatch
from typing import Final, final

import pytest

from tests.tools.stationer.helpers import check, expect
from tools.stationer.build_cache.pieces import (
    Piece,
    PieceKind,
    requirements_fingerprint,
)
from tools.stationer.partition.store import FormatError
from tools.stationer.partition.target import Platform


@final
class Constants:
    """Group module-level constants.

    Attributes:
        linux: Grouped module constant.
        macos: Grouped module constant.
        fingerprint: Grouped module constant.

    """

    linux: Final[Platform] = Platform(os="linux", arch="amd64", abi="glibc")
    macos: Final[Platform] = Platform(os="macos", arch="arm64", abi="native")
    fingerprint: Final[str] = "a" * 64


def _piece(
    *,
    kind: PieceKind = "pip-cache",
    platform: Platform = Constants.linux,
    version: str = "3.13",
    fingerprint: str = Constants.fingerprint,
) -> Piece:
    """Build a piece, defaulting every field.

    Args:
        kind: Piece kind.
        platform: Target platform.
        version: Piece version.
        fingerprint: Hex fingerprint.

    Returns:
        The piece.

    """
    return Piece(
        kind=kind,
        platform=platform,
        version=version,
        fingerprint=fingerprint,
    )


def test_name_is_stable_and_portable() -> None:
    """A piece name encodes kind, platform, version and a short digest."""
    expect(
        actual=_piece().name,
        expected="pip-cache-linux-amd64-glibc-3.13-aaaaaaaaaaaa",
    )


@pytest.mark.parametrize(
    argnames="other",
    argvalues=[
        _piece(kind="inno"),
        _piece(platform=Constants.macos),
        _piece(version="3.14"),
        _piece(fingerprint="b" * 64),
    ],
    ids=["kind", "platform", "version", "fingerprint"],
)
def test_every_field_changes_the_name(other: Piece) -> None:
    """Changing any identity field yields a different cache entry.

    Args:
        other: Piece differing from the default in exactly one field.

    """
    check(
        condition=other.name != _piece().name,
        reason=f"{other.name} collides with the default piece",
    )


@pytest.mark.parametrize(
    argnames="version",
    argvalues=["", "../x", "3 13", "a/b", ".hidden", "a\\b"],
)
def test_unsafe_versions_are_rejected(version: str) -> None:
    """Versions that could escape a path or break a name are refused.

    Args:
        version: Unsafe version text.

    """
    with pytest.raises(expected_exception=FormatError):
        _ = _piece(version=version).name


@pytest.mark.parametrize(
    argnames="fingerprint",
    argvalues=["", "abc", "g" * 64, "A" * 64],
)
def test_short_or_non_hex_fingerprints_are_rejected(fingerprint: str) -> None:
    """Fingerprints must be lowercase hex of at least twelve characters.

    Args:
        fingerprint: Invalid fingerprint text.

    """
    with pytest.raises(expected_exception=FormatError):
        _ = _piece(fingerprint=fingerprint).name


def test_fingerprint_ignores_order_case_space_and_comments() -> None:
    """Equivalent requirement sets produce one fingerprint."""
    first: str = requirements_fingerprint(
        requirements=["PyInstaller==6.1", "# note", "", "requests>=2"],
    )
    second: str = requirements_fingerprint(
        requirements=["  requests>=2 ", "pyinstaller==6.1"],
    )
    expect(actual=first, expected=second)


def test_fingerprint_changes_when_a_requirement_changes() -> None:
    """A different pin invalidates the cache entry."""
    expect(
        actual=requirements_fingerprint(requirements=["pyinstaller==6.1"])
        == requirements_fingerprint(requirements=["pyinstaller==6.2"]),
        expected=False,
    )


def test_fingerprint_of_nothing_is_stable_hex() -> None:
    """An empty requirement set still has a deterministic digest."""
    digest: str = requirements_fingerprint(requirements=[])
    check(
        condition=fullmatch(pattern="[0-9a-f]{64}", string=digest) is not None,
        reason=f"not a SHA-256 hex digest: {digest!r}",
    )
    expect(actual=digest, expected=requirements_fingerprint(requirements=[]))
