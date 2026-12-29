# Copyright (c) 2026 MultiTunnel contributors.
"""Provider-verified OAuth/OIDC login.

Provider-verified OAuth/OIDC login with durable revocable server-side
sessions.
"""

from __future__ import annotations

from base64 import urlsafe_b64encode
from dataclasses import dataclass
from hashlib import sha256 as hashlib_sha256
from hmac import compare_digest as hmac_compare_digest
from json import JSONDecodeError as json_JSONDecodeError
from os import environ
from pathlib import Path
from secrets import token_urlsafe
from sqlite3 import connect as sqlite3_connect
from textwrap import dedent
from time import time
from typing import TYPE_CHECKING, Final, cast, final
from urllib.parse import parse_qs, urlencode

from httpx import AsyncClient as httpx_AsyncClient
from httpx import HTTPError as httpx_HTTPError
from httpx import Response as httpx_Response
from jwt import PyJWK
from jwt import PyJWTError as jwt_PyJWTError
from jwt import decode as jwt_decode
from jwt import encode as jwt_encode
from jwt import get_unverified_header as jwt_get_unverified_header
from starlette.responses import JSONResponse, RedirectResponse, Response

from tools.charter.multitunnel.credentials import resolve

if TYPE_CHECKING:
    from cryptography.hazmat.primitives.asymmetric.ec import (
        EllipticCurvePublicKey,
    )
    from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
    from starlette.requests import Request

    from tools.charter.multitunnel.config import Identity, Service


@final
class Constants:
    """Authorization callback limits.

    Attributes:
        oauth_callback_limit: Maximum accepted form-post callback payload.

    """

    oauth_callback_limit: Final[int] = 8192


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Principal:
    """Verified identity held in a revocable session.

    Attributes:
        subject: Stable provider-qualified subject.
        email: Verified email address, or empty string.

    """

    subject: str
    email: str


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Login:
    """Single-use browser-bound PKCE transaction.

    Attributes:
        verifier: PKCE code verifier.
        nonce: OIDC nonce.
        provider: Identity provider name.
        browser_hash: Hash of the browser-bound authorization cookie.
        destination: Validated relative post-login path.

    """

    verifier: str
    nonce: str
    provider: str
    browser_hash: str
    destination: str


@final
class SessionStore:
    """SQLite-backed sessions and one-shot OAuth state, isolated by service."""

    def __init__(self, *, path: Path) -> None:
        """Initialize persistent storage.

        Initialize persistent storage with restrictive filesystem
        permissions.

        Args:
            path: Absolute or user-relative SQLite path.

        """
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.parent.chmod(mode=0o700)
        self.path: Path = path
        with sqlite3_connect(database=path, timeout=10.0) as db:
            _ = db.execute(
                dedent(
                    text=(
                        "    CREATE TABLE IF NOT EXISTS sessions (id TEXT"
                        " PRIMARY KEY,\n"
                        "                    subject TEXT NOT NULL, email"
                        " TEXT NOT NULL, expires INTEGER NOT NULL)"
                    ),
                ),
            )
            _ = db.execute(
                dedent(
                    text=(
                        "    CREATE TABLE IF NOT EXISTS pending (state"
                        " TEXT PRIMARY KEY,\n"
                        "                    provider TEXT NOT NULL,"
                        " verifier TEXT NOT NULL, nonce TEXT NOT NULL,\n"
                        "                    browser TEXT NOT NULL,"
                        " destination TEXT NOT NULL, expires INTEGER NOT"
                        " NULL)"
                    ),
                ),
            )
        path.chmod(mode=0o600)

    def pending_create(
        self,
        *,
        state: str,
        browser: str,
        login: Login,
    ) -> None:
        """Store one short-lived browser-bound PKCE transaction.

        Args:
            state: Opaque OAuth state token.
            browser: Browser-binding cookie value.
            login: PKCE transaction details.

        """
        with sqlite3_connect(database=self.path, timeout=10.0) as db:
            _ = db.execute(
                "DELETE FROM pending WHERE expires < ?",
                (int(time()),),
            )
            _ = db.execute(
                "INSERT INTO pending VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    self._digest(value=state),
                    login.provider,
                    login.verifier,
                    login.nonce,
                    self._digest(value=browser),
                    login.destination,
                    int(time()) + 600,
                ),
            )

    def pending_consume(
        self,
        *,
        state: str,
        browser: str,
        provider: str,
    ) -> Login | None:
        """Atomically consume state once, checking the browser binding.

        Args:
            state: Returned OAuth state token.
            browser: Browser-binding cookie value.
            provider: Provider associated with callback.

        Returns:
            Valid one-shot login record, otherwise None.

        """
        with sqlite3_connect(database=self.path, timeout=10.0) as db:
            _ = db.execute("BEGIN IMMEDIATE")
            row: tuple[str, str, str, str, str, int] | None = cast(
                typ="tuple[str, str, str, str, str, int] | None",
                val=db.execute(
                    (
                        dedent(
                            text="""\
    SELECT provider, verifier, nonce, browser, destination, expires
                        FROM pending WHERE state = ?""",
                        )
                    ),
                    (self._digest(value=state),),
                ).fetchone(),
            )
            _ = db.execute(
                "DELETE FROM pending WHERE state = ?",
                (self._digest(value=state),),
            )
        if (
            row is None
            or row[0] != provider
            or row[5] <= int(time())
            or not hmac_compare_digest(row[3], self._digest(value=browser))
        ):
            return None
        return Login(
            provider=row[0],
            verifier=row[1],
            nonce=row[2],
            browser_hash=row[3],
            destination=row[4],
        )

    def create(self, *, principal: Principal, ttl: int = 3600) -> str:
        """Create an opaque, persisted, revocable session token.

        Args:
            principal: Verified provider identity.
            ttl: Session lifetime in seconds.

        Returns:
            Cryptographically random bearer session token.

        """
        secret: str = token_urlsafe(nbytes=48)
        with sqlite3_connect(database=self.path, timeout=10.0) as db:
            _ = db.execute(
                "INSERT INTO sessions VALUES (?, ?, ?, ?)",
                (
                    self._digest(value=secret),
                    principal.subject,
                    principal.email,
                    int(time()) + ttl,
                ),
            )
        return secret

    def get(self, *, secret: str) -> Principal | None:
        """Read an unexpired session by bearer-token digest.

        Args:
            secret: Opaque browser session token.

        Returns:
            Verified identity, or None if absent, expired or revoked.

        """
        if not secret:
            return None
        with sqlite3_connect(database=self.path, timeout=10.0) as db:
            row: tuple[str, str] | None = cast(
                typ="tuple[str, str] | None",
                val=db.execute(
                    "SELECT subject, email FROM sessions "
                    "WHERE id = ? AND expires > ?",
                    (self._digest(value=secret), int(time())),
                ).fetchone(),
            )
        return Principal(subject=row[0], email=row[1]) if row else None

    def revoke(self, *, secret: str) -> None:
        """Immediately revoke the given opaque session token.

        Args:
            secret: Browser session bearer token.

        """
        with sqlite3_connect(database=self.path, timeout=10.0) as db:
            _ = db.execute(
                "DELETE FROM sessions WHERE id = ?",
                (self._digest(value=secret),),
            )

    def revoke_all(self) -> int:
        """Revoke all sessions for this service.

        Returns:
            Number of sessions revoked.

        """
        with sqlite3_connect(database=self.path, timeout=10.0) as db:
            count: int = cast(
                typ="int",
                val=db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0],
            )
            _ = db.execute("DELETE FROM sessions")
        return count

    @staticmethod
    def _digest(*, value: str) -> str:
        """Digest a bearer secret before persisting it.

        Args:
            value: Input value to validate or convert.

        Returns:
            The resulting validated value.

        """
        return hashlib_sha256(data=value.encode(encoding="utf-8")).hexdigest()


def authorized(*, service: Service, principal: Principal | None) -> bool:
    """Evaluate a service's public, authenticated or allowlisted access policy.

    Args:
        service: Service access policy.
        principal: Provider-verified identity, or None.

    Returns:
        Whether the requested identity may access the upstream.

    """
    return service.policy == "public" or (
        principal is not None
        and (
            service.policy == "authenticated"
            or principal.subject in service.allow_subjects
            or bool(
                principal.email and principal.email in service.allow_emails,
            )
        )
    )


def identity_credentials(*, identity: Identity) -> tuple[str, str]:
    """Resolve provider credentials without logging or storing secrets.

    Args:
        identity: Provider credential references.

    Returns:
        Client ID and secret.

    Raises:
        ValueError: Credentials were not configured.

    """
    msg: str
    client_id: str = resolve(reference=identity.client_id_env)
    client_secret: str = resolve(reference=identity.client_secret_env)
    if identity.name == "apple" and client_id and not client_secret:
        team: str = environ.get("OAUTH_APPLE_TEAM_ID", "")
        key_id: str = environ.get("OAUTH_APPLE_KEY_ID", "")
        key_path: str = environ.get("OAUTH_APPLE_PRIVATE_KEY_PATH", "")
        if team and key_id and key_path:
            issued: int = int(time())
            client_secret = jwt_encode(
                payload={
                    "iss": team,
                    "iat": issued,
                    "exp": issued + 3600,
                    "aud": "https://appleid.apple.com",
                    "sub": client_id,
                },
                key=Path(key_path).read_text(encoding="utf-8"),
                algorithm="ES256",
                headers={"kid": key_id},
            )
    if not client_id or not client_secret:
        msg = f"Missing OAuth environment settings for {identity.name}"
        raise ValueError(msg)
    return client_id, client_secret


def issuer_url(*, identity: Identity) -> str:
    """Return a fixed-provider discovery URL.

    Return a fixed-provider discovery URL, never derived from untrusted
    input.

    Args:
        identity: Supported provider name and Microsoft tenant.

    Returns:
        Official OIDC discovery URL.

    Raises:
        ValueError: A provider lacks OIDC metadata.

    """
    msg: str
    match identity.name:
        case "google":
            return (
                "https://accounts.google.com/.well-known/openid-configuration"
            )
        case "microsoft":
            return f"https://login.microsoftonline.com/{
                identity.tenant
            }/v2.0/.well-known/openid-configuration"
        case "apple":
            return "https://appleid.apple.com/.well-known/openid-configuration"
        case _:
            msg = (
                "GitHub OAuth requires GitHub identity APIs, "
                "not OIDC discovery"
            )
            raise ValueError(msg)


async def metadata(
    *,
    identity: Identity,
    http: httpx_AsyncClient,
) -> dict[str, str]:
    """Load and validate trusted OIDC metadata.

    Args:
        identity: Identity provider configuration.
        http: TLS-verifying HTTP client.

    Returns:
        Required discovery metadata fields.

    Raises:
        ValueError: Missing, insecure or inconsistent provider metadata.
        httpx_HTTPError: Discovery failed.

    """
    msg: str
    response: httpx_Response = await http.get(
        url=issuer_url(identity=identity),
    )
    _ = response.raise_for_status()
    raw: dict[str, str] = cast(typ="dict[str, str]", val=response.json())
    required: tuple[str, ...] = (
        "issuer",
        "authorization_endpoint",
        "token_endpoint",
        "jwks_uri",
    )
    if (
        not all(
            isinstance(raw.get(key), str) and raw[key].startswith("https://")
            for key in required
            if key != "issuer"
        )
        or not isinstance(raw.get("issuer"), str)
        or not raw["issuer"].startswith("https://")
    ):
        msg = "Malformed OIDC discovery metadata"
        raise ValueError(msg)
    expected: str = {
        "google": "https://accounts.google.com",
        "apple": "https://appleid.apple.com",
    }.get(
        identity.name,
        f"https://login.microsoftonline.com/{identity.tenant}/v2.0",
    )
    if raw["issuer"] != expected:
        msg = "OIDC metadata issuer mismatch"
        raise ValueError(msg)
    return raw


def pkce_challenge(*, verifier: str) -> str:
    """Compute an RFC 7636 S256 code challenge.

    Args:
        verifier: OAuth PKCE code verifier.

    Returns:
        The resulting validated value.

    """
    return (
        urlsafe_b64encode(
            s=hashlib_sha256(data=verifier.encode(encoding="ascii")).digest(),
        )
        .rstrip(b"=")
        .decode(encoding="ascii")
    )


@final
class OAuthHandler:
    """Service-specific OAuth/OIDC authorization and token verification."""

    def __init__(
        self,
        *,
        service: Service,
        identities: tuple[Identity, ...],
        store: SessionStore,
    ) -> None:
        """Bind provider configuration to one isolated service.

        Args:
            service: Service including allowed identity providers.
            identities: Globally configured providers.
            store: Service-specific persistent session store.

        """
        self.service: Service = service
        self.identities: dict[str, Identity] = {
            item.name: item
            for item in identities
            if item.name in service.identities
        }
        self.store: SessionStore = store

    async def login(self, *, request: Request, provider: str) -> Response:
        """Issue browser-bound state.

        Issue browser-bound state, nonce, PKCE, and redirect to the
        provider.

        Args:
            request: Incoming browser HTTP request.
            provider: Configured identity provider name.

        Returns:
            Safe browser redirect or diagnostic response.

        """
        identity: Identity | None = self.identities.get(provider)
        if identity is None:
            return JSONResponse(
                content={"error": "Identity provider unavailable"},
                status_code=404,
            )
        client_id: str = identity_credentials(identity=identity)[0]
        state: str = token_urlsafe(nbytes=40)
        browser: str = token_urlsafe(nbytes=40)
        verifier: str = token_urlsafe(nbytes=64)
        nonce: str = token_urlsafe(nbytes=40)
        destination: str = request.query_params.get("next", "/")
        if (
            not destination.startswith("/")
            or destination.startswith("//")
            or "\\" in destination
            or "\r" in destination
            or "\n" in destination
        ):
            destination = "/"
        self.store.pending_create(
            state=state,
            browser=browser,
            login=Login(
                provider=provider,
                verifier=verifier,
                nonce=nonce,
                browser_hash="",
                destination=destination,
            ),
        )
        async with httpx_AsyncClient(
            timeout=15.0,
            trust_env=False,
            follow_redirects=False,
        ) as http:
            data: dict[str, str] = (
                await metadata(identity=identity, http=http)
                if provider != "github"
                else {}
            )
        callback: str = f"{self.service.public_url}/_auth/callback/{provider}"
        arguments: dict[str, str] = {
            "client_id": client_id,
            "redirect_uri": callback,
            "response_type": "code",
            "state": state,
            "code_challenge": pkce_challenge(verifier=verifier),
            "code_challenge_method": "S256",
        }
        if provider == "github":
            endpoint: str = "https://github.com/login/oauth/authorize"
            arguments["scope"] = "read:user user:email"
        else:
            endpoint = data["authorization_endpoint"]
            arguments["scope"] = (
                "openid email profile"
                if provider != "apple"
                else "openid email name"
            )
            arguments["nonce"] = nonce
            if provider == "apple":
                arguments["response_mode"] = "form_post"
        redirect: RedirectResponse = RedirectResponse(
            url=f"{endpoint}?{urlencode(query=arguments)}",
            status_code=303,
        )
        redirect.set_cookie(
            key="mt_oauth",
            value=browser,
            max_age=600,
            httponly=True,
            secure=True,
            samesite="none",
            path="/_auth/callback",
        )
        return redirect

    async def callback(self, *, request: Request, provider: str) -> Response:
        """Consume a provider callback, verify identity, and rotate session.

        Args:
            request: OAuth redirect or Apple form-post callback.
            provider: Expected identity provider.

        Returns:
            Session redirect or explicit authentication error.

        """
        identity: Identity | None = self.identities.get(provider)
        if identity is None:
            return JSONResponse(
                content={"error": "Unknown identity provider"},
                status_code=404,
            )
        if request.method == "POST":
            result: dict[str, str] | Response = await self._post_arguments(
                request=request,
                provider=provider,
            )
            if isinstance(result, Response):
                return result
            arguments: dict[str, str] = result
        else:
            arguments = dict(request.query_params)
        state: str = arguments.get("state", "")
        code: str = arguments.get("code", "")
        browser: str = request.cookies.get("mt_oauth", "")
        login: Login | None = (
            self.store.pending_consume(
                state=state,
                browser=browser,
                provider=provider,
            )
            if state and browser
            else None
        )
        if login is None or not code or arguments.get("error"):
            return JSONResponse(
                content={
                    "error": "Invalid, expired or replayed authorization",
                },
                status_code=400,
            )
        try:
            principal: Principal = await self.exchange(
                identity=identity,
                code=code,
                login=login,
            )
        except (
            httpx_HTTPError,
            jwt_PyJWTError,
            ValueError,
            KeyError,
            TypeError,
            IndexError,
            json_JSONDecodeError,
        ):
            return JSONResponse(
                content={"error": "OAuth identity verification failed"},
                status_code=401,
            )
        if not authorized(service=self.service, principal=principal):
            return JSONResponse(
                content={"error": "Access denied"},
                status_code=403,
            )
        if old := request.cookies.get("mt_session", ""):
            self.store.revoke(secret=old)
        token: str = self.store.create(principal=principal)
        response: RedirectResponse = RedirectResponse(
            url=login.destination,
            status_code=303,
        )
        response.set_cookie(
            key="mt_session",
            value=token,
            max_age=3600,
            httponly=True,
            secure=True,
            samesite="lax",
            path="/",
        )
        response.delete_cookie(
            key="mt_oauth",
            path="/_auth/callback",
            secure=True,
            httponly=True,
            samesite="none",
        )
        return response

    async def exchange(
        self,
        *,
        identity: Identity,
        code: str,
        login: Login,
    ) -> Principal:
        """Redeem the authorization code and validate trusted identity claims.

        Args:
            identity: Trusted provider and credential names.
            code: Single-use authorization code.
            login: PKCE verifier and nonce from the server-side
                transaction.

        Returns:
            Cryptographically verified principal.

        Raises:
            ValueError: Token exchange or identity claims are
                untrustworthy.
            httpx_HTTPError: Identity endpoint request failed.
            jwt_PyJWTError: Signature, audience, issuer, nonce or expiry is
                invalid.

        """
        msg: str
        client_id, client_secret = identity_credentials(identity=identity)
        async with httpx_AsyncClient(
            timeout=15.0,
            trust_env=False,
            follow_redirects=False,
        ) as http:
            oidc: dict[str, str] = (
                await metadata(identity=identity, http=http)
                if identity.name != "github"
                else {}
            )
            endpoint: str = (
                oidc["token_endpoint"]
                if oidc
                else "https://github.com/login/oauth/access_token"
            )
            response: httpx_Response = await http.post(
                url=endpoint,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": (
                        f"{self.service.public_url}/_auth/callback/"
                        f"{identity.name}"
                    ),
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "code_verifier": login.verifier,
                },
                headers={"Accept": "application/json"},
            )
            _ = response.raise_for_status()
            tokens: dict[str, str] = cast(
                typ="dict[str, str]",
                val=response.json(),
            )
            if "error" in tokens:
                msg = "Provider rejected OAuth code"
                raise ValueError(msg)
            if identity.name == "github":
                return await self._github(
                    http=http,
                    access_token=tokens["access_token"],
                )
            encoded: str = tokens["id_token"]
            key_header: dict[str, str] = jwt_get_unverified_header(jwt=encoded)
            algorithm: str = key_header.get("alg", "")
            if algorithm not in {"RS256", "ES256"}:
                msg = "Disallowed OIDC signature algorithm"
                raise ValueError(msg)
            keys_response: httpx_Response = await http.get(
                url=oidc["jwks_uri"],
            )
            _ = keys_response.raise_for_status()
            jwks: dict[str, list[dict[str, str]]] = cast(
                typ="dict[str, list[dict[str, str]]]",
                val=keys_response.json(),
            )
            matches: list[dict[str, str]] = [
                key
                for key in jwks["keys"]
                if key.get("kid") == key_header.get("kid")
                and key.get("alg", algorithm) == algorithm
            ]
            if len(matches) != 1:
                msg = "Unrecognized OIDC signing key"
                raise ValueError(msg)
            decoded: dict[str, str | int | bool | list[str]] = jwt_decode(
                jwt=encoded,
                key=cast(
                    typ="RSAPublicKey | EllipticCurvePublicKey",
                    val=PyJWK.from_dict(obj=matches[0]).key,
                ),
                algorithms=[algorithm],
                audience=client_id,
                issuer=oidc["issuer"],
                options={"require": ["exp", "iat", "iss", "aud", "sub"]},
                leeway=30,
            )
            audiences: str | int | bool | list[str] | None = decoded.get("aud")
            if (
                isinstance(audiences, list)
                and len(audiences) > 1
                and decoded.get("azp") != client_id
            ):
                msg = "OIDC authorized party mismatch"
                raise ValueError(msg)
            if not hmac_compare_digest(
                str(object=decoded.get("nonce", "")),
                login.nonce,
            ):
                msg = "OIDC nonce mismatch"
                raise ValueError(msg)
            subject: str = str(object=decoded["sub"])
            verified: bool = decoded.get("email_verified") is True or (
                identity.name == "apple"
                and decoded.get("email_verified") == "true"
            )
            email: str = (
                str(object=decoded.get("email", "")).lower()
                if verified
                else ""
            )
            return Principal(subject=f"{identity.name}:{subject}", email=email)

    async def logout(self, *, request: Request) -> Response:
        """Immediately revoke the current browser session.

        Args:
            request: Browser request.

        Returns:
            Browser redirect without a session cookie.

        """
        self.store.revoke(secret=request.cookies.get("mt_session", ""))
        response: RedirectResponse = RedirectResponse(url="/", status_code=303)
        response.delete_cookie(
            key="mt_session",
            path="/",
            secure=True,
            httponly=True,
            samesite="lax",
        )
        return response

    @staticmethod
    async def _post_arguments(
        *,
        request: Request,
        provider: str,
    ) -> dict[str, str] | Response:
        """Validate one size-limited Apple form-post callback.

        Args:
            request: Incoming Apple callback request.
            provider: Claimed identity provider.

        Returns:
            Form values or a precise validation error response.

        """
        if (
            provider != "apple"
            or int(request.headers.get("content-length", "0"))
            > Constants.oauth_callback_limit
        ):
            return JSONResponse(
                content={"error": "Invalid OAuth callback"},
                status_code=400,
            )
        payload: bytes = await request.body()
        if len(payload) > Constants.oauth_callback_limit:
            return JSONResponse(
                content={"error": "OAuth callback exceeds request limit"},
                status_code=413,
            )
        fields: dict[str, list[str]] = parse_qs(
            qs=payload.decode(encoding="utf-8"),
            keep_blank_values=True,
        )
        arguments: dict[str, str] = {
            key: values[0]
            for key, values in fields.items()
            if len(values) == 1
        }
        return arguments

    @staticmethod
    async def _github(
        *,
        http: httpx_AsyncClient,
        access_token: str,
    ) -> Principal:
        """Resolve GitHub's immutable numeric ID and separately verified email.

        Args:
            http: TLS client.
            access_token: OAuth access token.

        Returns:
            GitHub-verified principal.

        Raises:
            ValueError: GitHub identity is missing.
            httpx_HTTPError: Identity request failed.

        """
        msg: str
        headers: dict[str, str] = {
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        profile: httpx_Response = await http.get(
            url="https://api.github.com/user",
            headers=headers,
        )
        _ = profile.raise_for_status()
        user: dict[str, int] = cast(typ="dict[str, int]", val=profile.json())
        identifier: int = user["id"]
        if identifier < 1:
            msg = "Invalid GitHub subject"
            raise ValueError(msg)
        emails_response: httpx_Response = await http.get(
            url="https://api.github.com/user/emails",
            headers=headers,
        )
        _ = emails_response.raise_for_status()
        emails: list[dict[str, str | bool]] = cast(
            typ="list[dict[str, str | bool]]",
            val=emails_response.json(),
        )
        email: str = next(
            (
                str(object=item["email"]).lower()
                for item in emails
                if item.get("primary") is True and item.get("verified") is True
            ),
            "",
        )
        return Principal(subject=f"github:{identifier}", email=email)
