# Copyright (c) 2026 Project contributors.
"""Tests for District's Bowman pairing-link integration."""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import pytest
from bowman.errors import AuthorizationError
from district.links import DistrictLinks, PairingLink
from district.pairing import PairingKind

from .helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path


def _path_token(*, value: str) -> str:
    """Read the last path segment from a Bowman web presentation.

    Args:
        value: Bowman web presentation URL.

    Returns:
        The final path segment, which is the handoff token.

    """
    return urlsplit(url=value).path.rsplit(sep="/", maxsplit=1)[-1]


def test_qr_and_local_url_use_the_bowman_handoff_route(tmp_path: Path) -> None:
    """Pairing links are Bowman presentations rather than raw token URLs.

    Args:
        tmp_path: Isolated District home.

    """
    links: DistrictLinks = DistrictLinks(home=tmp_path)
    pairing_value: str = "n.expires.nonce.signature"
    pairing: PairingLink = links.pairing(
        base="http://192.168.1.7:8765/",
        pairing_token=pairing_value,
        pairing_kind=PairingKind.lan,
        qr=True,
    )
    check(
        condition=pairing.value.startswith("http://192.168.1.7:8765/b/v1/"),
        reason=pairing.value,
    )
    expect(
        actual=links.redeem_pairing(token=_path_token(value=pairing.value)),
        expected=pairing_value,
    )


def test_pairing_link_is_one_use_across_presentations(tmp_path: Path) -> None:
    """Redeeming a link consumes its shared Bowman request identity.

    Args:
        tmp_path: Isolated District home.

    """
    links: DistrictLinks = DistrictLinks(home=tmp_path)
    pairing_value: str = "l.expires.nonce.signature"
    pairing: PairingLink = links.pairing(
        base="http://127.0.0.1:8765/",
        pairing_token=pairing_value,
        pairing_kind=PairingKind.local,
        qr=False,
    )
    token: str = _path_token(value=pairing.value)
    _ = links.redeem_pairing(token=token)
    with pytest.raises(expected_exception=AuthorizationError, match="replay"):
        _ = links.redeem_pairing(token=token)


def test_public_presentation_uses_the_same_bowman_route(
    tmp_path: Path,
) -> None:
    """A Charter presentation uses the same Bowman redemption route.

    Args:
        tmp_path: Isolated District home.

    """
    links: DistrictLinks = DistrictLinks(home=tmp_path)
    pairing_value: str = "s.expires.nonce.signature"
    pairing: PairingLink = links.pairing(
        base="https://district.example/",
        pairing_token=pairing_value,
        pairing_kind=PairingKind.session,
        qr=False,
    )
    check(
        condition=pairing.value.startswith("https://district.example/b/v1/"),
        reason=pairing.value,
    )
