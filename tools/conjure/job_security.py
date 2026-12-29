"""Credential-scoped authorization and image-pinning policy for jobs.

Callers present an API key; the registry knows only its SHA-256 fingerprint,
so plaintext secrets are never retained. Each key maps to a principal with a
set of scopes, and non-administrators only reach their own jobs.
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from hmac import compare_digest
from re import fullmatch
from typing import Final, final


class PolicyError(ValueError):
    """Raised when a credential or image reference violates the policy."""


@final
class Constants:
    """Fixed values of the job security policy.

    Attributes:
        admin: Scope that grants every permission.
        administrator: Principal name given to the legacy administrator key.
        scopes: Every scope a credential may carry.
        name_pattern: Pattern an owner name must match.
        digest_pattern: Pattern of an image reference pinned to a digest.
        min_secret_length: Shortest secret a credential may use.
        credential_fields: Fields in ``owner|scope,scope|secret``.

    """

    admin: Final[str] = "admin"
    administrator: Final[str] = "administrator"
    scopes: Final[frozenset[str]] = frozenset(
        {"admin", "submit", "read", "cancel", "artifacts", "worker"},
    )
    name_pattern: Final[str] = r"[A-Za-z0-9_-]{1,64}"
    digest_pattern: Final[str] = r"[A-Za-z0-9._:/-]+@sha256:[a-fA-F0-9]{64}"
    min_secret_length: Final[int] = 16
    credential_fields: Final[int] = 3


@dataclass(frozen=True, slots=True, kw_only=True)
class Principal:
    """Describe an authenticated tenant.

    Attributes:
        name: Tenant or owner identifier.
        scopes: Operations the tenant may perform.

    """

    name: str
    scopes: frozenset[str]

    def permits(self, *, scope: str, owner: str | None = None) -> bool:
        """Check an operation and, optionally, ownership of a job.

        Args:
            scope: Permission the operation requires.
            owner: Owner of the job being accessed, if any.

        Returns:
            ``True`` when the scope is granted and the job is the tenant's own
            or the tenant is an administrator.

        """
        is_admin: bool = Constants.admin in self.scopes
        return (is_admin or scope in self.scopes) and (
            owner is None or owner == self.name or is_admin
        )


class Credentials:
    """Authenticate several independent API keys.

    Attributes:
        entries: Principal for each key's SHA-256 fingerprint.

    """

    def __init__(
        self,
        *,
        api_key: str = "",
        credentials: tuple[str, ...] = (),
        extra_scopes: frozenset[str] = frozenset(),
    ) -> None:
        """Build the registry.

        Args:
            api_key: Administrator key; empty to configure none.
            credentials: Entries written ``owner|scope,scope|secret``.
            extra_scopes: Additional application-declared permission names.

        Raises:
            PolicyError: When an entry is malformed, names an unknown scope,
                has a short secret or repeats another key.

        """
        self.entries: dict[str, Principal] = {}
        self._scopes: frozenset[str] = Constants.scopes | extra_scopes
        if api_key:
            self.entries[self._fingerprint(secret=api_key)] = Principal(
                name=Constants.administrator,
                scopes=frozenset({Constants.admin}),
            )
        for specification in credentials:
            self._add(specification=specification)

    def authenticate(self, *, token: str | None) -> Principal | None:
        """Find the principal an API key belongs to.

        Every entry is compared in constant time, so the response time does
        not reveal how close a guess was.

        Args:
            token: Presented secret, if any.

        Returns:
            The matching principal, or ``None``.

        """
        if not token:
            return None
        presented: str = self._fingerprint(secret=token)
        found: Principal | None = None
        for expected, principal in self.entries.items():
            if compare_digest(expected, presented):
                found = principal
        return found

    @staticmethod
    def _fingerprint(*, secret: str) -> str:
        """Hash a secret for storage and comparison.

        Args:
            secret: Plaintext secret.

        Returns:
            Hex SHA-256 digest.

        """
        return sha256(data=secret.encode(encoding="utf-8")).hexdigest()

    def _add(self, *, specification: str) -> None:
        """Parse and register one credential entry.

        Args:
            specification: Entry written ``owner|scope,scope|secret``.

        Raises:
            PolicyError: When the entry is invalid or repeats a key.

        """
        fields: list[str] = specification.split(
            sep="|",
            maxsplit=Constants.credential_fields - 1,
        )
        if (
            len(fields) != Constants.credential_fields
            or fullmatch(pattern=Constants.name_pattern, string=fields[0])
            is None
            or len(fields[2]) < Constants.min_secret_length
        ):
            msg: str = "Invalid credential specification"
            raise PolicyError(msg)
        scopes: frozenset[str] = frozenset(fields[1].split(sep=","))
        if not scopes <= self._scopes:
            msg = "Unknown credential permission scope"
            raise PolicyError(msg)
        fingerprint: str = self._fingerprint(secret=fields[2])
        if fingerprint in self.entries:
            msg = "Repeated API credential"
            raise PolicyError(msg)
        self.entries[fingerprint] = Principal(name=fields[0], scopes=scopes)


def validate_image(*, image: str, required: bool) -> None:
    """Require content-addressed images when the policy asks for it.

    Args:
        image: Image name or digest reference.
        required: Whether mutable tags are forbidden.

    Raises:
        PolicyError: When pinning is required and the reference has no
            SHA-256 digest.

    """
    if (
        required
        and fullmatch(pattern=Constants.digest_pattern, string=image) is None
    ):
        msg: str = "Execution requires an image pinned to a sha256 digest"
        raise PolicyError(msg)
