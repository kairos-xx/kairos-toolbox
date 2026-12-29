"""Tests for the job credential model and image-pinning policy."""

from __future__ import annotations

from typing import Final

import pytest

from tools.conjure.job_security import (
    Constants,
    Credentials,
    PolicyError,
    Principal,
    validate_image,
)

from .helpers import check, expect

ADMIN_KEY: Final[str] = "administrator-secret-0001"
ALICE_KEY: Final[str] = "alice-secret-value-0001"
BOB_KEY: Final[str] = "bob-secret-value-000001"


def _registry() -> Credentials:
    """Create a registry with an administrator and two tenants.

    Returns:
        The populated registry.

    """
    return Credentials(
        api_key=ADMIN_KEY,
        credentials=(
            f"alice|submit,read|{ALICE_KEY}",
            f"bob|read,cancel,artifacts|{BOB_KEY}",
        ),
    )


def test_keys_resolve_to_their_own_principal() -> None:
    """Each key yields the tenant and scopes it was registered with."""
    registry: Credentials = _registry()
    alice: Principal | None = registry.authenticate(token=ALICE_KEY)
    expect(
        actual=alice,
        expected=Principal(name="alice", scopes=frozenset({"submit", "read"})),
    )
    admin: Principal | None = registry.authenticate(token=ADMIN_KEY)
    check(
        condition=admin is not None and Constants.admin in admin.scopes,
        reason="the administrator key lost its scope",
    )


@pytest.mark.parametrize(argnames="token", argvalues=[None, "", "wrong-key"])
def test_unknown_or_missing_keys_are_rejected(token: str | None) -> None:
    """Anything that is not a registered key authenticates as nobody.

    Args:
        token: Presented key.

    """
    expect(actual=_registry().authenticate(token=token), expected=None)


def test_plaintext_secrets_are_not_retained() -> None:
    """Only fingerprints are stored, never the secrets themselves."""
    registry: Credentials = _registry()
    stored: str = " ".join(registry.entries)
    for secret in (ADMIN_KEY, ALICE_KEY, BOB_KEY):
        check(condition=secret not in stored, reason="a secret was stored")


def test_a_registry_without_keys_authenticates_nobody() -> None:
    """With no key configured every request is rejected."""
    expect(actual=Credentials().authenticate(token=ADMIN_KEY), expected=None)


def test_tenants_reach_only_their_own_jobs() -> None:
    """Scope and ownership must both allow an operation."""
    alice: Principal = Principal(name="alice", scopes=frozenset({"read"}))
    check(
        condition=alice.permits(scope="read", owner="alice"),
        reason="own job refused",
    )
    check(
        condition=not alice.permits(scope="read", owner="bob"),
        reason="another tenant's job allowed",
    )
    check(
        condition=not alice.permits(scope="cancel", owner="alice"),
        reason="an ungranted scope allowed",
    )
    check(
        condition=alice.permits(scope="read"),
        reason="an ownerless operation refused",
    )


def test_administrators_may_do_anything_to_any_job() -> None:
    """The admin scope overrides both scope and ownership checks."""
    admin: Principal = Principal(
        name="root",
        scopes=frozenset({Constants.admin}),
    )
    check(
        condition=admin.permits(scope="cancel", owner="anyone"),
        reason="administrator refused",
    )


@pytest.mark.parametrize(
    argnames="specification",
    argvalues=[
        "alice|read",
        "alice|read|short",
        "bad name|read|0123456789abcdef",
        "|read|0123456789abcdef",
    ],
)
def test_malformed_entries_are_rejected(specification: str) -> None:
    """Entries need an owner, scopes and a long enough secret.

    Args:
        specification: Candidate credential entry.

    """
    with pytest.raises(expected_exception=PolicyError, match="Invalid"):
        _ = Credentials(credentials=(specification,))


def test_unknown_scopes_are_rejected() -> None:
    """A scope outside the fixed set never registers."""
    with pytest.raises(expected_exception=PolicyError, match="scope"):
        _ = Credentials(credentials=("alice|root|0123456789abcdef",))


def test_repeated_keys_are_rejected() -> None:
    """Two tenants cannot share a key, and the admin key cannot repeat."""
    with pytest.raises(expected_exception=PolicyError, match="Repeated"):
        _ = Credentials(
            api_key="0123456789abcdef",
            credentials=("alice|read|0123456789abcdef",),
        )


DIGEST: Final[str] = "python@sha256:" + "a" * 64


def test_pinned_images_are_accepted_when_required() -> None:
    """A digest reference satisfies the pinning policy."""
    validate_image(image=DIGEST, required=True)
    validate_image(
        image=f"registry.example:5000/team/app{DIGEST[6:]}",
        required=True,
    )


@pytest.mark.parametrize(
    argnames="image",
    argvalues=[
        "python:3.13-slim",
        "python@sha256:abc",
        "python@sha256:" + "z" * 64,
    ],
)
def test_mutable_tags_are_rejected_when_pinning_is_required(
    image: str,
) -> None:
    """Tags and malformed digests fail the pinning policy.

    Args:
        image: Candidate image reference.

    """
    with pytest.raises(expected_exception=PolicyError, match="pinned"):
        validate_image(image=image, required=True)


def test_tags_are_fine_when_pinning_is_not_required() -> None:
    """Without the policy any reference is accepted here."""
    validate_image(image="python:3.13-slim", required=False)
