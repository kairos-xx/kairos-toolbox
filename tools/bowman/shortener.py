# Copyright (c) 2026 Project contributors.
"""Short-code URI shortening and resolution."""

from __future__ import annotations

from hashlib import sha256
from secrets import token_urlsafe
from typing import Final, final
from urllib.parse import SplitResult, urlsplit

from .errors import SessionError


@final
class Constants:
    """Group module-level constants.

    Attributes:
        code_bytes: Grouped module constant.
        code_length: Grouped module constant.
        max_alias: Grouped module constant.

    """

    code_bytes: Final[int] = 4
    code_length: Final[int] = 6
    max_alias: Final[int] = 32


class UriShortener:
    """Map short codes to full URIs.

    In-memory store; pair with a persistence layer if codes must
    survive a restart.
    """

    def __init__(self) -> None:
        """Create an empty shortener."""
        self._links: dict[str, str] = {}

    def create(self, *, uri: str, alias: str | None = None) -> str:
        """Register a URI and return its short code.

        Args:
            uri: The absolute URI to shorten (``http``, ``https`` or
                ``district`` scheme).
            alias: Caller-chosen code; generated when omitted.

        Returns:
            The short code that resolves to ``uri``.

        Raises:
            SessionError: If the URI has no usable scheme/host, the
                alias is invalid, or the alias is taken.

        """
        if not alias:
            self._check_target(uri=uri)
            return self._mint(uri=uri)
        if (
            not alias.isalnum()
            or len(alias) > Constants.max_alias
            or (not alias[0].isalpha())
        ):
            msg: str = "aliases must be alphanumeric and start with a letter"
            raise SessionError(msg)
        if alias in self._links:
            msg = f"alias already taken: {alias}"
            raise SessionError(msg)
        self._check_target(uri=uri)
        self._links[alias] = uri
        return alias

    def unshorten(self, *, code: str) -> str:
        """Return the URI a short code resolves to.

        Args:
            code: The short code from ``create``.

        Returns:
            The full URI.

        Raises:
            SessionError: If the code is unknown.

        """
        try:
            return self._links[code]
        except KeyError as error:
            msg: str = f"unknown short code: {code}"
            raise SessionError(msg) from error

    def delete(self, *, code: str) -> str:
        """Remove a short code.

        Args:
            code: The short code to remove.

        Returns:
            The URI it pointed to.

        Raises:
            SessionError: If the code is unknown.

        """
        try:
            return self._links.pop(code)
        except KeyError as error:
            msg: str = f"unknown short code: {code}"
            raise SessionError(msg) from error

    def items(self) -> tuple[tuple[str, str], ...]:
        """List every ``(code, uri)`` pair in creation order.

        Returns:
            The stored mappings.

        """
        return tuple(self._links.items())

    @staticmethod
    def _check_target(*, uri: str) -> None:
        """Reject URIs that cannot resolve.

        Args:
            uri: The URI to validate.

        Raises:
            SessionError: If the URI lacks a scheme or host.

        """
        parts: SplitResult = urlsplit(url=uri)
        if not parts.scheme or (
            parts.scheme in {"http", "https"} and (not parts.netloc)
        ):
            msg: str = f"cannot shorten an unusable URI: {uri!r}"
            raise SessionError(msg)

    def _mint(self, *, uri: str) -> str:
        """Generate a fresh code, retrying on collisions.

        Args:
            uri: URI the new code will point at.

        Returns:
            An unused short code.

        Raises:
            SessionError: When no free code could be allocated.

        """
        for _ in range(Constants.max_alias):
            seed: str = token_urlsafe(nbytes=Constants.code_bytes) + uri
            code: str = sha256(string=seed.encode()).hexdigest()[
                : Constants.code_length
            ]
            if code not in self._links:
                self._links[code] = uri
                return code
        msg: str = "could not allocate a short code"
        raise SessionError(msg)
