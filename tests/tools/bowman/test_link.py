# Copyright (c) 2026 Project contributors.
"""Tests for transport-neutral Bowman link presentations."""

from __future__ import annotations

from typing import Final, final

import pytest
from bowman.errors import AuthorizationError
from bowman.link import (
    LinkEndpoint,
    LinkKind,
    LinkPresentation,
    SignedLink,
    SignedLinkManager,
)
from bowman.security import NonceStore
from bowman.uri import SignedURIManager, SignedURIRequest

from .helpers import check, expect


@final
class Constants:
    """Group module-level constants.

    Attributes:
        qr_value_limit: Grouped module constant.

    """

    qr_value_limit: Final[int] = 96


def _manager() -> SignedLinkManager:
    """Build a link manager with local, LAN, and public endpoints.

    Returns:
        A manager with one endpoint of each web kind registered.

    """
    return SignedLinkManager(
        uris=SignedURIManager(
            scheme="district",
            issuer="district",
            audience="host-1",
            key=b"l" * 32,
            nonces=NonceStore(),
        ),
        endpoints=(
            LinkEndpoint(
                name="local",
                origin="http://127.0.0.1:8765",
                kind=LinkKind.local,
            ),
            LinkEndpoint(
                name="lan",
                origin="http://192.168.1.7:8765",
                kind=LinkKind.lan,
            ),
            LinkEndpoint(
                name="public",
                origin="https://district.example",
                kind=LinkKind.public,
            ),
        ),
    )


def test_every_presentation_keeps_one_request_identity() -> None:
    """Native, local, remote, and QR presentations are one request."""
    manager: SignedLinkManager = _manager()
    link: SignedLink = manager.create(
        operation="district.pair",
        values={"kind": "lan"},
        subject="owner",
    )
    native: LinkPresentation = manager.native(link=link)
    local: LinkPresentation = manager.web(link=link, endpoint="local")
    public: LinkPresentation = manager.web(link=link, endpoint="public")
    qr: LinkPresentation = manager.web(link=link, endpoint="lan", qr=True)
    expect(
        actual={
            native.request_id,
            local.request_id,
            public.request_id,
            qr.request_id,
        },
        expected={link.request.request_id},
    )
    expect(actual=qr.kind, expected=LinkKind.qr)
    check(
        condition=qr.value.startswith("http://192.168.1.7:8765/b/v1/"),
        reason=qr.value,
    )
    check(
        condition=len(qr.value) < Constants.qr_value_limit,
        reason="QR presentations must stay compact",
    )
    for presentation in (native, local, public, qr):
        request: SignedURIRequest = manager.validate(
            value=presentation.value,
            consume=False,
        )
        expect(actual=request.request_id, expected=link.request.request_id)


def test_redeeming_one_presentation_spends_all_presentations() -> None:
    """A copied URL cannot replay the request consumed through its QR."""
    manager: SignedLinkManager = _manager()
    link: SignedLink = manager.create(operation="district.pair")
    qr: LinkPresentation = manager.web(link=link, endpoint="lan", qr=True)
    _ = manager.validate(value=qr.value)
    with pytest.raises(expected_exception=AuthorizationError):
        manager.validate(value=link.uri)


def test_unregistered_or_modified_endpoint_is_refused() -> None:
    """Moving a presentation to another authority does not preserve trust."""
    manager: SignedLinkManager = _manager()
    link: SignedLink = manager.create(operation="artifact.read")
    local: LinkPresentation = manager.web(link=link, endpoint="local")
    moved: str = local.value.replace("127.0.0.1:8765", "attacker.example")
    with pytest.raises(expected_exception=AuthorizationError):
        manager.validate(value=moved, consume=False)
    with pytest.raises(expected_exception=AuthorizationError):
        manager.validate(value=local.value + "?changed=1", consume=False)


@pytest.mark.parametrize(
    ("origin", "kind"),
    [
        ("file:///tmp", LinkKind.local),
        ("http://name:secret@localhost", LinkKind.local),
        ("http://localhost/path", LinkKind.local),
        ("http://localhost?query=1", LinkKind.local),
        ("http://localhost#fragment", LinkKind.local),
        ("http://localhost", LinkKind.native),
    ],
)
def test_endpoint_registration_refuses_ambiguous_origins(
    origin: str,
    kind: LinkKind,
) -> None:
    """Only exact HTTP(S) origins can carry web presentations.

    Args:
        origin: Candidate endpoint origin.
        kind: Candidate endpoint kind.

    """
    with pytest.raises(expected_exception=ValueError, match="exact HTTP"):
        _ = LinkEndpoint(name="bad", origin=origin, kind=kind)


def test_endpoint_names_and_origins_are_unique() -> None:
    """Presentation lookup is deterministic."""
    uri_manager: SignedURIManager = SignedURIManager(
        scheme="district",
        issuer="district",
        audience="host-1",
        key=b"l" * 32,
        nonces=NonceStore(),
    )
    endpoint: LinkEndpoint = LinkEndpoint(
        name="local",
        origin="http://127.0.0.1:8765",
        kind=LinkKind.local,
    )
    with pytest.raises(expected_exception=ValueError, match="must be unique"):
        _ = SignedLinkManager(uris=uri_manager, endpoints=(endpoint, endpoint))
