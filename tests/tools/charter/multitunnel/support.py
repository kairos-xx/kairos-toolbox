# Copyright (c) 2026 MultiTunnel contributors.
"""Typed test factories for isolated manager services."""

from __future__ import annotations

from subprocess import CompletedProcess
from typing import TYPE_CHECKING, Final, TypedDict, Unpack, final

import pytest

from tools.charter.multitunnel import discovery as discovery_module
from tools.charter.multitunnel.config import Config, Identity, Service

if TYPE_CHECKING:
    from pathlib import Path


@final
class Constants:
    """Group module-level constants.

    Attributes:
        default_emails: Grouped module constant.
        expected_two: Grouped module constant.
        expected_three: Grouped module constant.
        expected_four: Grouped module constant.
        pkce_challenge_length: Grouped module constant.
        private_permissions: Grouped module constant.
        websocket_unauthenticated: Grouped module constant.
        websocket_forbidden: Grouped module constant.
        github_credential_variable: Grouped module constant.
        google_credential_variable: Grouped module constant.
        apple_credential_variable: Grouped module constant.
        microsoft_credential_variable: Grouped module constant.
        dummy_credential_variable: Grouped module constant.
        github_example_variable: Grouped module constant.

    """

    default_emails: Final[frozenset[str]] = frozenset({"me@example.com"})
    expected_two: Final[int] = 2
    expected_three: Final[int] = 3
    expected_four: Final[int] = 4
    pkce_challenge_length: Final[int] = 43
    private_permissions: Final[int] = 384
    websocket_unauthenticated: Final[int] = 4401
    websocket_forbidden: Final[int] = 4403
    github_credential_variable: Final[str] = "OAUTH_GITHUB_CLIENT_SECRET"
    google_credential_variable: Final[str] = "OAUTH_GOOGLE_CLIENT_SECRET"
    apple_credential_variable: Final[str] = "OAUTH_APPLE_CLIENT_SECRET"
    microsoft_credential_variable: Final[str] = "OAUTH_MICROSOFT_CLIENT_SECRET"
    dummy_credential_variable: Final[str] = "B"
    github_example_variable: Final[str] = "GITHUB_SECRET"


class ServiceOverrides(TypedDict, total=False):
    """Typed per-service test overrides.

    Attributes:
        hostname: Public DNS name.
        gateway_port: Authentication gateway port.
        upstream_port: Local application port.
        allow_emails: Authorized email identities.
        identities: Configured OAuth providers.
        tunnel: Cloudflare tunnel identifier.
        credentials_file: Cloudflare credential file.
        public_port: Tailscale Funnel port.
        namespace: zrok namespace.
        reserved_name: zrok reserved name.
        reserve_ngrok: Whether ngrok registration is requested.
        max_body_bytes: Maximum request size.

    """

    hostname: str
    gateway_port: int
    upstream_port: int
    allow_emails: frozenset[str]
    identities: tuple[str, ...]
    tunnel: str
    credentials_file: str
    public_port: int
    namespace: str
    reserved_name: str
    reserve_ngrok: bool
    max_body_bytes: int


def service(
    *,
    name: str = "dashboard",
    provider: str = "ngrok",
    policy: str = "restricted",
    **options: Unpack[ServiceOverrides],
) -> Service:
    """Build an immutable service with type-checked optional overrides.

    Args:
        name: Service identifier.
        provider: Tunnel provider.
        policy: Access policy.
        **options: Optional provider, routing, and authorization settings.

    Returns:
        Isolated service definition.

    """
    return Service(
        name=name,
        provider=provider,
        policy=policy,
        hostname=options.get("hostname", "example.ngrok-free.dev"),
        gateway_port=options.get("gateway_port", 8100),
        upstream_port=options.get("upstream_port", 8020),
        allow_emails=options.get("allow_emails", Constants.default_emails),
        allow_subjects=frozenset({"github:123"}),
        identities=options.get("identities", ("github",)),
        tunnel=options.get("tunnel", "11111111-1111-4111-8111-111111111111"),
        credentials_file=options.get("credentials_file", ""),
        public_port=options.get("public_port", 443),
        namespace=options.get("namespace", "public"),
        reserved_name=options.get("reserved_name", ""),
        reserve_ngrok=options.get("reserve_ngrok", False),
        max_body_bytes=options.get("max_body_bytes", 100000),
    )


def config(
    *,
    tmp_path: Path,
    services: tuple[Service, ...] | None = None,
) -> Config:
    """Build test settings without private external credentials.

    Args:
        services: Services under test.
        tmp_path: Temporary directory supplied by pytest.

    Returns:
        The resulting validated value.

    """
    return Config(
        services=services or (service(),),
        identities=(
            Identity(
                name="github",
                client_id_env="OAUTH_GITHUB_CLIENT_ID",
                client_secret_env=Constants.github_credential_variable,
            ),
            Identity(
                name="google",
                client_id_env="OAUTH_GOOGLE_CLIENT_ID",
                client_secret_env=Constants.google_credential_variable,
            ),
            Identity(
                name="apple",
                client_id_env="OAUTH_APPLE_CLIENT_ID",
                client_secret_env=Constants.apple_credential_variable,
            ),
        ),
        state_dir=tmp_path / "private",
    )


def expect(*, condition: bool, expression: str) -> None:
    """Fail an explicit test expectation with its original expression.

    Args:
        condition: Boolean outcome of the expected invariant.
        expression: Source expression to display in a failure report.

    """
    if not condition:
        pytest.fail(reason=f"Expectation failed: {expression}")


def fake_docker(
    *,
    monkeypatch: pytest.MonkeyPatch,
    stdout: str = "",
    returncode: int = 1,
) -> None:
    """Replace the native runner so no real ``docker`` binary is started.

    Args:
        monkeypatch: Pytest patching helper.
        stdout: Output the fake daemon prints.
        returncode: Exit status the fake daemon reports.

    """

    def run_native(
        *,
        args: tuple[str, ...],
        timeout: float = 15.0,
    ) -> CompletedProcess[str]:
        """Return the canned Docker response.

        Args:
            args: Requested command line.
            timeout: Ignored time budget.

        Returns:
            The canned process result.

        """
        del timeout
        return CompletedProcess(
            args=args,
            returncode=returncode,
            stdout=stdout,
            stderr="",
        )

    monkeypatch.setattr(
        target=discovery_module,
        name="run_native",
        value=run_native,
    )
