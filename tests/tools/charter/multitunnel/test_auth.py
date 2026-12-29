# Copyright (c) 2026 MultiTunnel contributors.
"""Authentication, OAuth state, OIDC verification, and revocation tests."""

from __future__ import annotations

from dataclasses import replace
from json import loads as json_loads
from secrets import token_urlsafe
from time import time
from typing import TYPE_CHECKING, cast

import pytest
from cryptography.hazmat.primitives.asymmetric.ec import (
    SECP256R1,
    generate_private_key,
)
from cryptography.hazmat.primitives.asymmetric.rsa import (
    generate_private_key as rsa_key,
)
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
)
from httpx import AsyncClient as httpx_AsyncClient
from httpx import MockTransport as httpx_MockTransport
from httpx import Request as httpx_Request
from httpx import Response as httpx_Response
from jwt import PyJWTError as jwt_PyJWTError
from jwt import decode as jwt_decode
from jwt import encode as jwt_encode
from jwt import get_unverified_header as jwt_get_unverified_header
from jwt.algorithms import RSAAlgorithm

from tools.charter.multitunnel import auth as auth_module
from tools.charter.multitunnel.auth import (
    Login,
    OAuthHandler,
    Principal,
    SessionStore,
    authorized,
    identity_credentials,
    issuer_url,
    metadata,
    pkce_challenge,
)
from tools.charter.multitunnel.config import Identity, Service

from .support import Constants, expect, service

if TYPE_CHECKING:
    from pathlib import Path

    from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
pytestmark: pytest.MarkDecorator = pytest.mark.anyio


def test_sessions_and_pending_state(*, tmp_path: Path) -> None:
    """Persist hashed sessions, revoke immediately.

    Persist hashed sessions, revoke immediately and prohibit OAuth state
    reuse.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    path: Path = tmp_path / "private" / "sessions.db"
    store: SessionStore = SessionStore(path=path)
    principal: Principal = Principal(
        subject="github:123",
        email="me@example.com",
    )
    secret: str = store.create(principal=principal)
    expect(
        condition=(store.get(secret=secret) == principal),
        expression="store.get(secret=secret) == principal",
    )
    expect(
        condition=(secret.encode(encoding="utf-8") not in path.read_bytes()),
        expression=(
            "not path.read_bytes().__contains__(secret.encode(encoding..."
        ),
    )
    expect(
        condition=(
            path.stat().st_mode & 0o777 == Constants.private_permissions
        ),
        expression="path.stat().st_mode & 0o777 == 0o600",
    )
    store.revoke(secret=secret)
    expect(
        condition=(store.get(secret=secret) is None),
        expression="store.get(secret=secret) is None",
    )
    expired: str = store.create(principal=principal, ttl=-1)
    expect(
        condition=(store.get(secret=expired) is None),
        expression="store.get(secret=expired) is None",
    )
    a: str = store.create(principal=principal)
    b: str = store.create(principal=principal)
    expect(
        condition=(store.revoke_all() == Constants.expected_three),
        expression="store.revoke_all() == 3",
    )
    expect(
        condition=(
            store.get(secret=a) is None and store.get(secret=b) is None
        ),
        expression=(
            "store.get(secret=a) is None and store.get(secret=b) is None"
        ),
    )
    login: Login = Login(
        verifier=token_urlsafe(nbytes=40),
        nonce="nonce",
        provider="google",
        browser_hash="",
        destination="/dashboard",
    )
    store.pending_create(state="state1", browser="b1", login=login)
    expect(
        condition=(
            store.pending_consume(
                state="state1",
                browser="b2",
                provider="google",
            )
            is None
        ),
        expression='store.pending_consume(state="state1", browser="b2",...',
    )
    expect(
        condition=(
            store.pending_consume(
                state="state1",
                browser="b1",
                provider="google",
            )
            is None
        ),
        expression='store.pending_consume(state="state1", browser="b1",...',
    )
    store.pending_create(state="state2", browser="b1", login=login)
    expect(
        condition=(
            store.pending_consume(
                state="state2",
                browser="b1",
                provider="github",
            )
            is None
        ),
        expression='store.pending_consume(state="state2", browser="b1",...',
    )
    store.pending_create(state="state3", browser="b1", login=login)
    record: Login | None = store.pending_consume(
        state="state3",
        browser="b1",
        provider="google",
    )
    expect(
        condition=(
            record is not None
            and record.verifier == login.verifier
            and record.destination == "/dashboard"
        ),
        expression=(
            "record is not None\n        and record.verifier == login.v..."
        ),
    )
    expect(
        condition=(
            store.pending_consume(
                state="state3",
                browser="b1",
                provider="google",
            )
            is None
        ),
        expression='store.pending_consume(state="state3", browser="b1",...',
    )


def test_policy_and_challenge() -> None:
    """Evaluate public/authenticated/allowlisted identities.

    Evaluate public/authenticated/allowlisted identities and PKCE
    challenge.
    """
    public: Service = service(policy="public")
    private: Service = service(policy="restricted")
    expect(
        condition=(authorized(service=public, principal=None)),
        expression="authorized(service=public, principal=None)",
    )
    expect(
        condition=(not authorized(service=private, principal=None)),
        expression="not authorized(service=private, principal=None)",
    )
    expect(
        condition=(
            authorized(
                service=private,
                principal=Principal(
                    subject="github:999",
                    email="me@example.com",
                ),
            )
        ),
        expression=(
            "authorized(\n        service=private, principal=Principal(..."
        ),
    )
    expect(
        condition=(
            authorized(
                service=private,
                principal=Principal(subject="github:123", email=""),
            )
        ),
        expression=(
            'authorized(service=private, principal=Principal(subject="...'
        ),
    )
    expect(
        condition=(
            not authorized(
                service=private,
                principal=Principal(
                    subject="github:999",
                    email="not-me@example.com",
                ),
            )
        ),
        expression=(
            "not authorized(\n        service=private, principal=Princi..."
        ),
    )
    expect(
        condition=(
            authorized(
                service=replace(private, policy="authenticated"),
                principal=Principal(subject="google:999", email=""),
            )
        ),
        expression=(
            'authorized(\n        service=replace(private, policy="auth...'
        ),
    )
    expect(
        condition=(
            len(pkce_challenge(verifier="a" * 60))
            == Constants.pkce_challenge_length
        ),
        expression='len(pkce_challenge(verifier="a" * 60)) == 43',
    )


def test_identity_credentials(
    *,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Use explicit environment references.

    Use explicit environment references and generate ephemeral Apple
    client secrets.

    Args:
        monkeypatch: Pytest fixture used to isolate dependency changes.
        tmp_path: Temporary directory supplied by pytest.

    """
    apple: Identity = Identity(
        name="apple",
        client_id_env="OAUTH_APPLE_CLIENT_ID",
        client_secret_env=Constants.apple_credential_variable,
    )
    with pytest.raises(expected_exception=ValueError, match="Missing"):
        _ = identity_credentials(identity=apple)
    monkeypatch.setenv(
        name="OAUTH_APPLE_CLIENT_ID",
        value="com.example.services",
    )
    monkeypatch.setenv(name="OAUTH_APPLE_TEAM_ID", value="MYTEAMID")
    monkeypatch.setenv(name="OAUTH_APPLE_KEY_ID", value="MYKEYID")
    signing_key: Path = tmp_path / "apple.p8"
    _ = signing_key.write_bytes(
        data=generate_private_key(curve=SECP256R1()).private_bytes(
            encoding=Encoding.PEM,
            format=PrivateFormat.PKCS8,
            encryption_algorithm=NoEncryption(),
        ),
    )
    monkeypatch.setenv(
        name="OAUTH_APPLE_PRIVATE_KEY_PATH",
        value=str(object=signing_key),
    )
    client_id, secret = identity_credentials(identity=apple)
    expect(
        condition=(client_id == "com.example.services"),
        expression='client_id == "com.example.services"',
    )
    expect(
        condition=(
            cast(
                typ="dict[str, str]",
                val=jwt_get_unverified_header(jwt=secret),
            )["kid"]
            == "MYKEYID"
        ),
        expression='jwt_get_unverified_header(jwt=secret)["kid"] == "M...',
    )
    expect(
        condition=(
            cast(
                typ="dict[str, str]",
                val=jwt_decode(
                    jwt=secret,
                    options={"verify_signature": False},
                    algorithms=["ES256"],
                ),
            )["aud"]
            == "https://appleid.apple.com"
        ),
        expression='jwt_decode(jwt=secret, options={"verify_signature"...',
    )
    monkeypatch.setenv(name="OAUTH_APPLE_CLIENT_SECRET", value="manual-secret")
    expect(
        condition=(identity_credentials(identity=apple)[1] == "manual-secret"),
        expression=(
            'identity_credentials(identity=apple)[1] == "manual-secret"'
        ),
    )


@pytest.mark.parametrize(
    ("provider", "expected"),
    [
        ("google", "https://accounts.google.com"),
        ("apple", "https://appleid.apple.com"),
        ("microsoft", "https://login.microsoftonline.com"),
    ],
)
def test_issuer_url(*, provider: str, expected: str) -> None:
    """Discovery is pinned to provider endpoints.

    Args:
        expected: Expected validated result.
        provider: Selected provider identifier.

    """
    identity: Identity = Identity(
        name=provider,
        client_id_env="A",
        client_secret_env=Constants.dummy_credential_variable,
        tenant="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
    )
    expect(
        condition=(issuer_url(identity=identity).startswith(expected)),
        expression="issuer_url(identity=identity).startswith(expected)",
    )
    with pytest.raises(
        expected_exception=ValueError,
        match="GitHub OAuth requires",
    ):
        _ = issuer_url(identity=replace(identity, name="github"))


async def test_discovery_validation() -> None:
    """Reject malformed discovery metadata and wrong trust issuers."""
    identity: Identity = Identity(
        name="google",
        client_id_env="A",
        client_secret_env=Constants.dummy_credential_variable,
    )
    responses: list[dict[str, str]] = [
        {
            "issuer": "https://evil.example.com",
            "authorization_endpoint": "https://idp.example.com/a",
            "token_endpoint": "https://idp.example.com/t",
            "jwks_uri": "https://idp.example.com/j",
        },
        {
            "issuer": "https://accounts.google.com",
            "authorization_endpoint": "http://insecure.example.com/a",
            "token_endpoint": "https://idp.example.com/t",
            "jwks_uri": "https://idp.example.com/j",
        },
        {
            "issuer": "https://accounts.google.com",
            "authorization_endpoint": "https://idp.example.com/a",
            "token_endpoint": "https://idp.example.com/t",
            "jwks_uri": "https://idp.example.com/j",
        },
    ]

    async def handle(request: httpx_Request) -> httpx_Response:
        """Return controlled test metadata in sequence.

        Args:
            request: Inbound HTTP request.

        Returns:
            The generated HTTP response.

        """
        expect(
            condition=(request.method == "GET"),
            expression='request.method == "GET"',
        )
        return httpx_Response(status_code=200, json=responses.pop(0))

    async with httpx_AsyncClient(
        transport=httpx_MockTransport(handler=handle),
    ) as http:
        with pytest.raises(
            expected_exception=ValueError,
            match="issuer mismatch",
        ):
            _ = await metadata(identity=identity, http=http)
        with pytest.raises(expected_exception=ValueError, match="Malformed"):
            _ = await metadata(identity=identity, http=http)
        result: dict[str, str] = await metadata(identity=identity, http=http)
    expect(
        condition=(result["issuer"] == "https://accounts.google.com"),
        expression='result["issuer"] == "https://accounts.google.com"',
    )


async def test_oidc_token_verification(
    *,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify signed JWT audience/issuer/nonce and deny modified identities.

    Args:
        monkeypatch: Pytest fixture used to isolate dependency changes.
        tmp_path: Temporary directory supplied by pytest.

    """
    original: type[httpx_AsyncClient]
    secret: RSAPrivateKey
    google: Identity = Identity(
        name="google",
        client_id_env="OAUTH_GOOGLE_CLIENT_ID",
        client_secret_env=Constants.google_credential_variable,
    )
    monkeypatch.setenv(
        name="OAUTH_GOOGLE_CLIENT_ID",
        value="example-client-id",
    )
    monkeypatch.setenv(
        name="OAUTH_GOOGLE_CLIENT_SECRET",
        value="example-secret",
    )
    secret = rsa_key(public_exponent=65537, key_size=2048)
    key: dict[str, str] = cast(
        typ="dict[str, str]",
        val=json_loads(s=RSAAlgorithm.to_jwk(key_obj=secret.public_key())),
    )
    key.update({"kid": "test-signing-key", "alg": "RS256"})
    issued: int = int(time())
    claims: dict[str, str | int | bool] = {
        "iss": "https://accounts.google.com",
        "sub": "123456",
        "aud": "example-client-id",
        "exp": issued + 600,
        "iat": issued,
        "nonce": "expected-nonce",
        "email": "me@example.com",
        "email_verified": True,
    }
    encoded: str = jwt_encode(
        payload=claims,
        key=secret,
        algorithm="RS256",
        headers={"kid": "test-signing-key"},
    )
    variants: list[str] = [
        encoded,
        jwt_encode(
            payload={**claims, "nonce": "wrong"},
            key=secret,
            algorithm="RS256",
            headers={"kid": "test-signing-key"},
        ),
        jwt_encode(
            payload={**claims, "aud": "wrong-client"},
            key=secret,
            algorithm="RS256",
            headers={"kid": "test-signing-key"},
        ),
        jwt_encode(
            payload={
                **claims,
                "aud": ["example-client-id", "other-audience"],
                "azp": "other",
            },
            key=secret,
            algorithm="RS256",
            headers={"kid": "test-signing-key"},
        ),
    ]
    urls: dict[str, str] = {
        "issuer": "https://accounts.google.com",
        "authorization_endpoint": "https://idp.example.org/authorize",
        "token_endpoint": "https://idp.example.org/token",
        "jwks_uri": "https://idp.example.org/keys",
    }

    async def handler(request: httpx_Request) -> httpx_Response:
        """Simulate metadata, token exchange, and JWK fetching.

        Args:
            request: Inbound HTTP request.

        Returns:
            The generated HTTP response.

        """
        if request.url.path.endswith("openid-configuration"):
            return httpx_Response(status_code=200, json=urls)
        if request.url.path == "/keys":
            return httpx_Response(status_code=200, json={"keys": [key]})
        return httpx_Response(status_code=200, json={"id_token": variants[0]})

    original = httpx_AsyncClient

    def factory(**kwargs: str | int | bool) -> httpx_AsyncClient:
        """Inject a fully isolated OIDC transport.

        Args:
            kwargs: Additional keyword arguments supplied by the caller.

        Returns:
            The resulting validated value.

        """
        expect(
            condition=("trust_env" in kwargs),
            expression='"trust_env" in kwargs',
        )
        return original(transport=httpx_MockTransport(handler=handler))

    monkeypatch.setattr(
        target=auth_module,
        name="httpx_AsyncClient",
        value=factory,
    )
    auth: OAuthHandler = OAuthHandler(
        service=service(identities=("google",)),
        identities=(google,),
        store=SessionStore(path=tmp_path / "sessions.sqlite"),
    )
    login: Login = Login(
        verifier="a" * 64,
        nonce="expected-nonce",
        provider="google",
        browser_hash="",
        destination="/",
    )
    principal: Principal = await auth.exchange(
        identity=google,
        code="valid-code",
        login=login,
    )
    expect(
        condition=(
            principal
            == Principal(subject="google:123456", email="me@example.com")
        ),
        expression=(
            'principal == Principal(subject="google:123456", email="me...'
        ),
    )
    for index, variant in enumerate(iterable=variants[1:]):
        variants[0] = variant
        with pytest.raises(
            expected_exception=jwt_PyJWTError if index == 1 else ValueError,
        ):
            _ = await auth.exchange(
                identity=google,
                code="valid-code",
                login=login,
            )
    variants[0] = jwt_encode(
        payload={
            **claims,
            "aud": ["example-client-id", "other-audience"],
            "azp": "example-client-id",
        },
        key=secret,
        algorithm="RS256",
        headers={"kid": "test-signing-key"},
    )
    expect(
        condition=(
            await auth.exchange(
                identity=google,
                code="valid-code",
                login=login,
            )
            == principal
        ),
        expression=(
            'await auth.exchange(identity=google, code="valid-code", l...'
        ),
    )


async def test_github_verified_email(
    *,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Trust only GitHub's immutable account ID.

    Trust only GitHub's immutable account ID and separately verified
    email list.

    Args:
        monkeypatch: Pytest fixture used to isolate dependency changes.
        tmp_path: Temporary directory supplied by pytest.

    """
    original: type[httpx_AsyncClient]
    github: Identity = Identity(
        name="github",
        client_id_env="GITHUB_ID",
        client_secret_env=Constants.github_example_variable,
    )
    monkeypatch.setenv(name="GITHUB_ID", value="some-client")
    monkeypatch.setenv(name="GITHUB_SECRET", value="some-secret")
    verified: bool = True

    async def handler(request: httpx_Request) -> httpx_Response:
        """Provide OAuth token and account-verified identity endpoints.

        Args:
            request: Inbound HTTP request.

        Returns:
            The generated HTTP response.

        """
        if request.url.path.endswith("access_token"):
            return httpx_Response(
                status_code=200,
                json={"access_token": "test-token"},
            )
        if request.url.path == "/user":
            return httpx_Response(status_code=200, json={"id": 123})
        return httpx_Response(
            status_code=200,
            json=[
                {
                    "email": "Me@Example.com",
                    "primary": True,
                    "verified": verified,
                },
            ],
        )

    original = httpx_AsyncClient

    def factory(**kwargs: str | int | bool) -> httpx_AsyncClient:
        """Return an isolated HTTP client for GitHub OAuth tests.

        Args:
            kwargs: Additional keyword arguments supplied by the caller.

        Returns:
            The resulting validated value.

        """
        expect(
            condition=("trust_env" in kwargs),
            expression='"trust_env" in kwargs',
        )
        return original(transport=httpx_MockTransport(handler=handler))

    monkeypatch.setattr(
        target=auth_module,
        name="httpx_AsyncClient",
        value=factory,
    )
    auth: OAuthHandler = OAuthHandler(
        service=service(),
        identities=(github,),
        store=SessionStore(path=tmp_path / "db.sqlite"),
    )
    login: Login = Login(
        verifier="verifier",
        nonce="nonce",
        provider="github",
        browser_hash="",
        destination="/",
    )
    expect(
        condition=(
            await auth.exchange(identity=github, code="code", login=login)
            == Principal(subject="github:123", email="me@example.com")
        ),
        expression=(
            'await auth.exchange(identity=github, code="code", login=l...'
        ),
    )
    verified = False
    expect(
        condition=(
            await auth.exchange(identity=github, code="code", login=login)
            == Principal(subject="github:123", email="")
        ),
        expression=(
            'await auth.exchange(identity=github, code="code", login=l...'
        ),
    )
