# Copyright (c) 2026 Project contributors.
"""Persist and shorten the public web route represented by a hook QR."""

from __future__ import annotations

from dataclasses import dataclass
from http.client import HTTPResponse, HTTPSConnection
from json import JSONDecodeError, dumps, loads
from typing import TYPE_CHECKING, Final, TypedDict, cast, final
from urllib.parse import quote, urlsplit

from .product import state_directory

if TYPE_CHECKING:
    from pathlib import Path
    from urllib.parse import SplitResult
type PublicState = dict[str, str]


class _ShortenResponse(TypedDict, total=False):
    """Represent the only shortener response field District consumes.

    Attributes:
        short_url: Shortened URL returned by the shortener.

    """

    short_url: str


@final
class Constants:
    """Group public-link persistence and endpoint constants.

    Attributes:
        public_base_name: State file name advertising the public base URL.
        shortener_host: URL shortener service host.
        shortener_path: Shortener API request path.
        timeout_seconds: Shortener request timeout in seconds.
        created: HTTP status expected from the shortener.

    """

    public_base_name: Final[str] = "public-web-url"
    shortener_host: Final[str] = "shrtr.top"
    shortener_path: Final[str] = "/api/v1/shorten"
    timeout_seconds: Final[float] = 5.0
    created: Final[int] = 201


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class PublicSessionLink:
    """Long and shortened HTTPS routes for one public District session.

    Attributes:
        url: Full public URL for the session.
        short_url: Shortened public URL for the session.

    """

    url: str
    short_url: str


def public_base_path(*, home: Path) -> Path:
    """Return the private file advertising a live public web base.

    Args:
        home: Home directory owning District state.

    Returns:
        Public-base state path.

    """
    return state_directory(home=home) / Constants.public_base_name


def publish_base(*, home: Path, url: str, lan_url: str) -> None:
    """Atomically advertise a live HTTPS exposure to hook processes.

    Args:
        home: Home directory owning District state.
        url: Public HTTPS base assigned by Charter.
        lan_url: Private-network base listened to by District.

    Raises:
        ValueError: When the URL is not public HTTPS.

    """
    parts: SplitResult = urlsplit(url=url)
    if parts.scheme != "https" or not parts.hostname:
        msg: str = f"public District base must be HTTPS: {url!r}"
        raise ValueError(msg)
    path: Path = public_base_path(home=home)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary: Path = path.with_suffix(suffix=".tmp")
    _ = temporary.write_text(
        data=dumps(
            obj={"public_url": url.rstrip("/"), "lan_url": lan_url},
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    temporary.chmod(mode=0o600)
    _ = temporary.replace(target=path)


def clear_base(*, home: Path) -> None:
    """Remove the public-base advertisement.

    Args:
        home: Home directory owning District state.

    """
    public_base_path(home=home).unlink(missing_ok=True)


def _state(*, home: Path) -> PublicState | None:
    """Read the advertised public base.

    Args:
        home: Home directory owning District state.

    Returns:
        The advertisement, or ``None`` when no exposure is live.

    """
    try:
        return cast(
            typ="PublicState",
            val=loads(
                s=public_base_path(home=home).read_text(encoding="utf-8"),
            ),
        )
    except (OSError, JSONDecodeError):
        return None


def public_base(*, home: Path) -> str | None:
    """Return the live public HTTPS origin, if one is advertised.

    Args:
        home: Home directory owning District state.

    Returns:
        The origin without a trailing slash, or ``None``.

    """
    state: PublicState | None = _state(home=home)
    return (state or {}).get("public_url") or None


def session_link(*, home: Path, session_id: str) -> PublicSessionLink | None:
    """Return path-preserving public and shortened session URLs.

    Args:
        home: Home directory owning District state.
        session_id: Public District session identifier.

    Returns:
        Public link, or ``None`` when no live exposure is advertised. The
        path-preserving URL remains available when shortening fails.

    """
    if (state := _state(home=home)) is None:
        return None
    public_url: str = state.get("public_url", "")
    lan_url: str = state.get("lan_url", "")
    if not public_url or not lan_url:
        return None
    url: str = (
        f"{public_url.rstrip('/')}/district/session/v1/"
        f"{quote(string=session_id, safe='')}"
    )
    try:
        short_url: str = _shorten(url=url)
    except (OSError, ValueError, JSONDecodeError):
        short_url = url
    return PublicSessionLink(url=url, short_url=short_url)


def invitation_link(
    *,
    home: Path,
    invitation_id: str,
) -> PublicSessionLink | None:
    """Return the path-preserving public and short invitation URLs.

    Args:
        home: Home owning the active public exposure.
        invitation_id: High-entropy invitation identifier.

    Returns:
        Public invitation link when exposure is active.

    """
    if (state := _state(home=home)) is None:
        return None
    public_url: str = state.get("public_url", "")
    if not public_url:
        return None
    url: str = (
        f"{public_url.rstrip('/')}/district/invitation/v1/"
        f"{quote(string=invitation_id, safe='')}"
    )
    try:
        short_url: str = _shorten(url=url)
    except (OSError, ValueError, JSONDecodeError):
        short_url = url
    return PublicSessionLink(url=url, short_url=short_url)


def _shorten(*, url: str) -> str:
    """Create one anonymous HTTPS short link.

    Args:
        url: Public District console URL.

    Returns:
        HTTPS short URL.

    Raises:
        OSError: When the request fails.
        ValueError: When the service rejects or malforms the response.
        JSONDecodeError: When the response body is invalid JSON.

    """
    connection: HTTPSConnection = HTTPSConnection(
        host=Constants.shortener_host,
        timeout=Constants.timeout_seconds,
    )
    body: bytes = dumps(obj={"url": url}).encode(encoding="utf-8")
    try:
        connection.request(
            method="POST",
            url=Constants.shortener_path,
            body=body,
            headers={"Content-Type": "application/json"},
        )
        response: HTTPResponse = connection.getresponse()
        payload: bytes = response.read()
        if response.status != Constants.created:
            msg: str = f"shortener returned HTTP {response.status}"
            raise ValueError(msg)
    finally:
        connection.close()
    document: _ShortenResponse = cast(
        typ="_ShortenResponse",
        val=loads(s=payload.decode(encoding="utf-8")),
    )
    short_url: str | None = document.get("short_url")
    if not isinstance(short_url, str) or not short_url.startswith("https://"):
        msg = "shortener response did not contain an HTTPS short URL"
        raise ValueError(msg)
    return short_url
