# Copyright (c) 2026 MultiTunnel contributors.
"""Validated staged configuration transactions and deterministic rollback."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from typing import TYPE_CHECKING, Final, final

from tools.charter.multitunnel.config import read_config

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tools.charter.multitunnel.config import Config


@final
class Constants:
    """Configuration transaction limits.

    Attributes:
        maximum_bytes: Maximum configuration size.

    """

    maximum_bytes: Final[int] = 1_048_576


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Plan:
    """Staged configuration transaction.

    Attributes:
        digest: SHA-256 of prepared configuration bytes.
        count: Number of configured services.

    """

    digest: str
    count: int


@final
class Deployment:
    """Prepare, stage and atomically replace a local configuration file."""

    def __init__(self, *, config: Path) -> None:
        """Bind a deployment manager to one existing config path.

        Args:
            config: Active TOML configuration file.

        """
        self.config: Path = config
        self.staged: Path = config.with_suffix(suffix=".staged.toml")
        self.backup: Path = config.with_suffix(suffix=".previous.toml")

    def prepare(self, *, contents: bytes) -> Plan:
        """Validate and stage a proposed configuration without activation.

        Args:
            contents: Candidate TOML bytes.

        Returns:
            Immutable plan with content digest and service count.

        Raises:
            ValueError: Oversized configuration or invalid TOML.

        """
        if not contents or len(contents) > Constants.maximum_bytes:
            msg: str = "Configuration cannot be empty or exceed 1 MiB"
            raise ValueError(msg)
        _ = self.staged.write_bytes(data=contents)
        self.staged.chmod(mode=0o600)
        try:
            proposed: Config = read_config(path=self.staged)
        except (ValueError, OSError):
            self.staged.unlink(missing_ok=True)
            raise
        return Plan(
            digest=sha256(data=contents).hexdigest(),
            count=len(proposed.services),
        )

    def commit(self, *, digest: str, probe: Callable[[Config], bool]) -> bool:
        """Activate staged configuration only if its contents and probe pass.

        Args:
            digest: Expected plan digest.
            probe: Injected preflight health gate for the candidate state.

        Returns:
            Whether the configuration was committed.

        Raises:
            ValueError: Prepared content has changed or vanished.

        """
        if (
            not self.staged.is_file()
            or sha256(data=self.staged.read_bytes()).hexdigest() != digest
        ):
            msg: str = "Staged configuration changed after validation"
            raise ValueError(msg)
        if not probe(read_config(path=self.staged)):
            return False
        _ = self.config.replace(target=self.backup)
        try:
            _ = self.staged.replace(target=self.config)
        except OSError:
            _ = self.backup.replace(target=self.config)
            raise
        return True

    def rollback(self) -> bool:
        """Restore the last active configuration through atomic replacement.

        Returns:
            Whether a previous configuration existed.

        """
        if not self.backup.is_file():
            return False
        _ = self.backup.replace(target=self.config)
        return True
