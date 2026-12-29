# Copyright (c) 2026 Project contributors.
"""Present District pairing requests through Bowman's link umbrella."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256
from typing import TYPE_CHECKING, Final, final
from urllib.parse import SplitResult, urlsplit

from bowman.link import (
    LinkEndpoint,
    LinkKind,
    LinkPresentation,
    SignedLink,
    SignedLinkManager,
)
from bowman.security import NonceStore
from bowman.uri import SignedURIManager, SignedURIRequest

from .identity import IdentityStore
from .pairing import PairingConstants, PairingKey, PairingKind
from .product import Product

if TYPE_CHECKING:
    from pathlib import Path


@final
class DistrictLinkConstants:
    """Group District's Bowman link protocol constants.

    Attributes:
        operation: Bowman operation name of a pairing request.
        subject: Bowman subject that owns a pairing request.
        proof_field: Request value that carries the pairing proof.
        domain: Signing domain that separates District links from others.

    """

    operation: Final[str] = "district.pair"
    subject: Final[str] = "district-owner"
    proof_field: Final[str] = "pairing-token"
    domain: Final[bytes] = b"\0district-bowman-link-v1"


@dataclass(frozen=True, slots=True, kw_only=True)
class PairingLink:
    """One pairing request and its copyable or scannable presentation.

    Attributes:
        request_id: Bowman request identity shared by every presentation.
        value: Native URI or reachable web URL.
        kind: Presentation kind.

    """

    request_id: str
    value: str
    kind: LinkKind


@final
class DistrictLinks:
    """Issue and redeem District links through a single Bowman manager."""

    def __init__(self, *, home: Path) -> None:
        """Create the link authority for one District profile.

        Args:
            home: User home containing District's pairing key and identity.

        """
        key: bytes = sha256(
            data=PairingKey.load(home=home) + DistrictLinkConstants.domain,
        ).digest()
        self._uris: SignedURIManager = SignedURIManager(
            scheme=Product.url_scheme,
            issuer="district",
            audience=IdentityStore(home=home).host_id(),
            key=key,
            nonces=NonceStore(),
            default_ttl=timedelta(seconds=PairingConstants.pairing_seconds),
        )
        self._links: SignedLinkManager = SignedLinkManager(uris=self._uris)

    def pairing(
        self,
        *,
        base: str,
        pairing_token: str,
        pairing_kind: PairingKind,
        qr: bool,
        short: bool = False,
    ) -> PairingLink:
        """Create one pairing request and render it for an HTTP endpoint.

        Args:
            base: Exact local, LAN, or Charter origin.
            pairing_token: Existing v1 pairing proof carried during migration.
            pairing_kind: Reach of the v1 pairing proof.
            qr: Whether the presentation is intended for a QR code.
            short: Emit a ``district://s/<code>`` short pairing link.

        Returns:
            Bowman-managed pairing link.

        """
        endpoint: LinkEndpoint = self._endpoint(
            base=base,
            pairing_kind=pairing_kind,
        )
        self._links.register_endpoint(endpoint=endpoint)
        link: SignedLink = self._links.create(
            operation=DistrictLinkConstants.operation,
            values={DistrictLinkConstants.proof_field: pairing_token},
            subject=DistrictLinkConstants.subject,
            ttl=timedelta(seconds=PairingConstants.pairing_seconds),
            short=short,
        )
        presentation: LinkPresentation = self._links.web(
            link=link,
            endpoint=endpoint.name,
            qr=qr,
        )
        return PairingLink(
            request_id=presentation.request_id,
            value=presentation.value,
            kind=presentation.kind,
        )

    def redeem_pairing(self, *, token: str) -> str:
        """Validate one Bowman path token and return its v1 pairing proof.

        Args:
            token: Encoded canonical link from `/b/v1/{token}`.

        Returns:
            Existing v1 pairing token.

        Raises:
            AuthorizationError: When the link is invalid or has been used.
            ValueError: When the link requests another operation or has no
                pairing proof.

        """
        request: SignedURIRequest = self._links.validate_token(token=token)
        if request.operation != DistrictLinkConstants.operation:
            msg: str = "Bowman link is not a District pairing request."
            raise ValueError(msg)
        value: object = request.values.get(DistrictLinkConstants.proof_field)
        if not isinstance(value, str) or not value:
            msg = "Bowman pairing link has no pairing proof."
            raise ValueError(msg)
        return value

    @staticmethod
    def _endpoint(*, base: str, pairing_kind: PairingKind) -> LinkEndpoint:
        """Build the exact registered origin for one presentation.

        Args:
            base: Base URL whose scheme and host form the origin.
            pairing_kind: Reach of the pairing, which selects the link kind.

        Returns:
            The endpoint registered for that origin.

        """
        parsed: SplitResult = urlsplit(url=base)
        origin: str = f"{parsed.scheme}://{parsed.netloc}"
        kind: LinkKind
        if pairing_kind is PairingKind.local:
            kind = LinkKind.local
        elif pairing_kind is PairingKind.lan:
            kind = LinkKind.lan
        else:
            kind = LinkKind.public
        return LinkEndpoint(name=pairing_kind.name, origin=origin, kind=kind)
