# Copyright (c) 2026 Project contributors.
"""Present one signed Bowman request as a native URI, URL, or QR value."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Final, final
from urllib.parse import SplitResult, urlsplit

from .errors import AuthorizationError

if TYPE_CHECKING:
    from datetime import timedelta

    from .uri import SignedURIManager, SignedURIRequest, URIValues


class LinkKind(StrEnum):
    """Name a presentation of one canonical Bowman request.

    Attributes:
        native: Custom-scheme URI opened by the installed application.
        local: HTTP(S) URL on the loopback origin.
        lan: HTTP(S) URL reachable on the local network.
        public: HTTP(S) URL reachable from the public internet.
        qr: Value encoded as a scannable QR code.

    """

    native = "native"
    local = "local"
    lan = "lan"
    public = "public"
    qr = "qr"


@dataclass(frozen=True, slots=True, kw_only=True)
class LinkEndpoint:
    """Register one HTTP origin that may present Bowman requests.

    Attributes:
        name: Stable endpoint name.
        origin: Exact HTTP or HTTPS origin without path, query, or fragment.
        kind: Network reach of the endpoint.

    """

    name: str
    origin: str
    kind: LinkKind

    @property
    def normalized_origin(self) -> str:
        """Return the origin without a trailing slash.

        Returns:
            The origin with any trailing slash removed.

        """
        return self.origin.rstrip("/")

    def __post_init__(self) -> None:
        """Reject ambiguous or unsafe endpoint origins.

        Raises:
            ValueError: When the endpoint is not an exact HTTP(S) origin.

        """
        parsed: SplitResult = urlsplit(url=self.origin)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
            or self.kind is LinkKind.native
        ):
            msg: str = "A Bowman endpoint must be an exact HTTP(S) origin."
            raise ValueError(msg)


@dataclass(frozen=True, slots=True, kw_only=True)
class SignedLink:
    """One canonical signed request and its stable identity.

    Attributes:
        uri: Canonical native URI.
        request: Validated request without nonce consumption.

    """

    uri: str
    request: SignedURIRequest


@dataclass(frozen=True, slots=True, kw_only=True)
class LinkPresentation:
    """A copyable or scannable expression of one signed link.

    Attributes:
        request_id: Identity shared by every presentation.
        kind: Presentation kind.
        value: Native URI or HTTP(S) URL.
        endpoint: Registered endpoint name, if this is a web presentation.

    """

    request_id: str
    kind: LinkKind
    value: str
    endpoint: str | None = None


@final
class LinkConstants:
    """Group Bowman link protocol constants.

    Attributes:
        path: URL path prefix under which handoff tokens are served.
        retained_handoffs: Maximum number of handoffs kept for validation.

    """

    path: Final[str] = "/b/v1/"
    retained_handoffs: Final[int] = 4096


@final
class SignedLinkManager:
    """Create one request and render it through registered presentations."""

    def __init__(
        self,
        *,
        uris: SignedURIManager,
        endpoints: tuple[LinkEndpoint, ...] = (),
    ) -> None:
        """Bind the canonical URI manager and allowed web origins.

        Args:
            uris: Canonical signed URI manager.
            endpoints: Exact origins allowed to carry the request.

        Raises:
            ValueError: When endpoint names or origins are duplicated.

        """
        names: set[str] = {item.name for item in endpoints}
        origins: set[str] = {item.normalized_origin for item in endpoints}
        if len(names) != len(endpoints) or len(origins) != len(endpoints):
            msg: str = "Bowman link endpoints must be unique."
            raise ValueError(msg)
        self._uris: SignedURIManager = uris
        self._endpoints: dict[str, LinkEndpoint] = {
            item.name: item for item in endpoints
        }
        self._handoffs: dict[str, str] = {}

    @staticmethod
    def native(*, link: SignedLink) -> LinkPresentation:
        """Render a link as its native custom URI.

        Args:
            link: Signed link to present.

        Returns:
            The native presentation of the link.

        """
        return LinkPresentation(
            request_id=link.request.request_id,
            kind=LinkKind.native,
            value=link.uri,
        )

    def register_endpoint(self, *, endpoint: LinkEndpoint) -> None:
        """Register one exact endpoint for later web presentations.

        Re-registering the same endpoint is idempotent. Reusing its name for
        another origin is refused so an already issued presentation cannot be
        silently redirected.

        Args:
            endpoint: Exact HTTP(S) endpoint.

        Raises:
            ValueError: When the name or origin conflicts with a registration.

        """
        existing: LinkEndpoint | None = self._endpoints.get(endpoint.name)
        if existing is not None:
            if existing != endpoint:
                msg: str = "Bowman endpoint name is already registered."
                raise ValueError(msg)
            return
        if any(
            item.normalized_origin == endpoint.normalized_origin
            for item in self._endpoints.values()
        ):
            msg = "Bowman endpoint origin is already registered."
            raise ValueError(msg)
        self._endpoints[endpoint.name] = endpoint

    def create(
        self,
        *,
        operation: str,
        values: URIValues | None = None,
        subject: str = "local",
        ttl: timedelta | None = None,
        short: bool = False,
    ) -> SignedLink:
        """Create a canonical request without consuming it.

        Args:
            operation: Requested operation.
            values: Scalar operation values.
            subject: Authenticated/local subject label.
            ttl: Optional validity duration.
            short: Emit the link as a ``<scheme>://s/<code>`` short form.

        Returns:
            Canonical signed link.

        """
        uri: str = self._uris.create(
            operation=operation,
            values=values,
            subject=subject,
            ttl=ttl,
        )
        if short:
            uri = self._uris.shorten(uri=uri)
        return SignedLink(
            uri=uri,
            request=self._uris.validate(uri=uri, consume=False),
        )

    def web(
        self,
        *,
        link: SignedLink,
        endpoint: str,
        qr: bool = False,
    ) -> LinkPresentation:
        """Render a link on one registered HTTP(S) endpoint.

        Args:
            link: Canonical signed link.
            endpoint: Registered endpoint name.
            qr: Whether the URL will be rendered as a QR code.

        Returns:
            Web or QR presentation.

        Raises:
            KeyError: When the endpoint is not registered.

        """
        target: LinkEndpoint = self._endpoints[endpoint]
        self._handoffs[link.request.request_id] = link.uri
        if len(self._handoffs) > LinkConstants.retained_handoffs:
            oldest: str = next(iter(self._handoffs))
            del self._handoffs[oldest]
        return LinkPresentation(
            request_id=link.request.request_id,
            kind=LinkKind.qr if qr else target.kind,
            value=(
                target.normalized_origin
                + LinkConstants.path
                + link.request.request_id
            ),
            endpoint=target.name,
        )

    def validate(
        self,
        *,
        value: str,
        consume: bool = True,
    ) -> SignedURIRequest:
        """Validate a native or registered web presentation.

        Args:
            value: Native URI or registered HTTP(S) URL.
            consume: Whether to consume the request nonce.

        Returns:
            Validated canonical request.

        Raises:
            AuthorizationError: When the presentation is unregistered,
                malformed, forged, expired, or replayed.

        """
        parsed: SplitResult = urlsplit(url=value)
        if parsed.scheme == self._uris.scheme:
            return self._uris.validate(uri=value, consume=consume)
        endpoint: LinkEndpoint = self._web_endpoint(parsed=parsed)
        prefix: str = LinkConstants.path
        if (
            not parsed.path.startswith(prefix)
            or parsed.query
            or parsed.fragment
        ):
            msg: str = "Bowman web presentation is invalid."
            raise AuthorizationError(msg)
        encoded: str = parsed.path[len(prefix) :]
        if not encoded or "/" in encoded:
            msg = "Bowman web presentation token is invalid."
            raise AuthorizationError(msg)
        uri: str = self._handoff(token=encoded)
        request: SignedURIRequest = self._uris.validate(
            uri=uri,
            consume=consume,
        )
        _ = endpoint
        return request

    def validate_token(
        self,
        *,
        token: str,
        consume: bool = True,
    ) -> SignedURIRequest:
        """Validate the path token after FastAPI has selected its endpoint.

        Args:
            token: Opaque handoff token taken from the request path.
            consume: Whether a successful validation spends the request.

        Returns:
            The validated signed request.

        """
        return self._uris.validate(
            uri=self._handoff(token=token),
            consume=consume,
        )

    def _web_endpoint(self, *, parsed: SplitResult) -> LinkEndpoint:
        """Resolve the exact registered origin of a web presentation.

        Args:
            parsed: Split URL whose origin must match a registered endpoint.

        Returns:
            The registered endpoint that owns the origin.

        Raises:
            AuthorizationError: When no registered endpoint owns the origin.

        """
        origin: str = f"{parsed.scheme}://{parsed.netloc}"
        for endpoint in self._endpoints.values():
            if endpoint.normalized_origin == origin:
                return endpoint
        msg: str = "Bowman web presentation endpoint is not registered."
        raise AuthorizationError(msg)

    def _handoff(self, *, token: str) -> str:
        """Resolve an opaque handoff to its canonical signed URI.

        Args:
            token: Opaque handoff token.

        Returns:
            The canonical signed URI the token stands for.

        Raises:
            AuthorizationError: When the token is unknown.

        """
        try:
            return self._handoffs[token]
        except KeyError as error:
            msg: str = "Bowman web presentation handoff is unknown."
            raise AuthorizationError(msg) from error
