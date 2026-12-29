"""Describe optional environment clients without choosing a shell product."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from .errors import InvalidRequestError

if TYPE_CHECKING:
    from pathlib import Path

    from .models import JsonObject


class ArchiveBuilder(Protocol):
    """Build an operator-selected environment client archive."""

    def __call__(self, *, destination: Path) -> Path:
        """Build an archive at its explicit destination.

        Args:
            destination: Operator-selected artifact path.

        Returns:
            Completed archive path.

        """
        ...


class PresetBuilder(Protocol):
    """Build a private prepointed client."""

    def __call__(self, *, preset: JsonObject) -> bytes:
        """Build a client carrying an explicitly issued preset.

        Args:
            preset: Scoped owner, environment, route and expiry data.

        Returns:
            Complete private archive bytes.

        """
        ...


class PresetDigest(Protocol):
    """Digest a deterministic prepointed client."""

    def __call__(self, *, preset: JsonObject) -> str:
        """Hash the exact client bytes.

        Args:
            preset: Scoped client configuration.

        Returns:
            SHA-256 hex digest.

        """
        ...


class ScriptBuilder(Protocol):
    """Render an integrity-checking client bootstrap."""

    def __call__(
        self,
        *,
        env_id: str,
        archive_url: str,
        digest: str | None = None,
    ) -> str:
        """Render the selected client's bootstrap.

        Args:
            env_id: Authorized environment identifier.
            archive_url: Scoped archive location.
            digest: Expected archive SHA-256.

        Returns:
            Client bootstrap source.

        """
        ...


@dataclass(frozen=True, slots=True, kw_only=True)
class ShellClient:
    """Inject a complete optional shell client and its artifact contract.

    Attributes:
        name: Installed guest executable name.
        jobs_dir: Client's workspace-relative job state directory.
        artifacts_dir: Job-relative artifact directory.
        id_pattern: Client job identifier validation expression.
        archive: Guest archive builder.
        build_client: Prepointed client archive builder.
        build_script: Client bootstrap renderer.
        digest: Prepointed client digest calculator.

    """

    name: str
    jobs_dir: Path
    artifacts_dir: Path
    id_pattern: str
    archive: ArchiveBuilder
    build_client: PresetBuilder
    build_script: ScriptBuilder
    digest: PresetDigest


def require_client(*, client: ShellClient | None) -> ShellClient:
    """Refuse optional shell operations without an explicit integration.

    Args:
        client: Operator-selected client, if configured.

    Returns:
        Configured client integration.

    Raises:
        InvalidRequestError: When no shell client was selected.

    """
    if client is None:
        msg: str = "No optional environment client is configured"
        raise InvalidRequestError(msg)
    return client
