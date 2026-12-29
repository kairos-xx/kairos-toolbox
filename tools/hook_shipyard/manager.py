"""Manage owner-scoped hooks without importing a monitoring implementation."""

from __future__ import annotations

from copy import deepcopy
from re import fullmatch
from typing import TYPE_CHECKING

from .merge import hooks_of, legacy_records, remove
from .migrations import suffixes
from .receipts import read, write
from .storage import load, locked, save

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from .models import HookSpec, JsonObject, JsonValue, Provider


class HookManager:
    """Own native registrations for one independently named consumer."""

    def __init__(
        self,
        *,
        provider: Provider,
        root: Path,
        owner: str,
        legacy_flag: str | None = None,
        backup_suffix: str = ".hook-shipyard-bak",
    ) -> None:
        """Select an explicit host, configuration root and consumer.

        Args:
            provider: Native configuration adapter.
            root: User home or repository root selected by the caller.
            owner: Stable consumer identifier, such as district or formatter.
            legacy_flag: Explicit legacy two-argument launcher migration.
            backup_suffix: Consumer's existing backup filename suffix.

        Raises:
            ValueError: When the owner is empty or unsafe.

        """
        if (
            fullmatch(pattern=r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", string=owner)
            is None
        ):
            msg: str = "Hook owner must be a short stable identifier"
            raise ValueError(msg)
        self._provider: Provider = provider
        self._owner: str = owner
        self._legacy_flag: str | None = legacy_flag
        self._backup_suffix: str = backup_suffix
        self.path: Path = root / provider.relative
        self._receipt: Path = self.path.with_name(
            name=self.path.name + ".hook-shipyard-owners",
        )
        self._legacy_receipts: tuple[Path, ...] = tuple(
            self.path.with_name(name=self.path.name + suffix)
            for suffix in suffixes(kind="receipts")
        )

    def install(self, *, specs: Sequence[HookSpec]) -> Path:
        """Create or replace this owner's registrations idempotently.

        Args:
            specs: Complete desired registrations for this consumer.

        Returns:
            Native configuration path.

        """
        records: list[JsonValue] = [
            {"event": spec.event, "entry": self._provider.render(spec=spec)}
            for spec in specs
        ]
        self._update(records=records)
        return self.path

    def uninstall(self) -> None:
        """Remove only this owner's recorded commands, preserving others."""
        if (
            self.path.exists()
            or self._receipt.exists()
            or any(path.exists() for path in self._legacy_receipts)
        ):
            self._update(records=[])

    def inspect(self) -> JsonObject:
        """Read native configuration and ownership without executing hooks.

        Returns:
            Provider, path, owner and current recorded registrations.

        """
        return {
            "provider": self._provider.name,
            "path": str(object=self.path),
            "owner": self._owner,
            "registrations": self._owners().get(self._owner, []),
            "hooks": hooks_of(document=load(path=self.path)),
        }

    def _update(self, *, records: list[JsonValue]) -> None:
        """Commit receipt intent before changing executable configuration.

        Args:
            records: Desired owned event/entry pairs.

        Raises:
            ValueError: When a provider version or registration conflicts.
            TypeError: When the receipt is malformed.

        """
        with locked(path=self.path):
            self._migrate()
            document: JsonObject = load(path=self.path)
            if self._provider.versioned and document.get("version", 1) != 1:
                msg: str = "Unsupported native hook configuration version"
                raise ValueError(msg)
            owners: JsonObject = read(path=self._receipt)
            previous: JsonValue = owners.get(self._owner, [])
            if not isinstance(previous, list):
                msg = "Hook ownership receipt must contain registration arrays"
                raise TypeError(msg)
            existing: JsonObject = hooks_of(document=document)
            if self._owner not in owners and self._legacy_flag is not None:
                previous = legacy_records(
                    hooks=existing,
                    flag=self._legacy_flag,
                )
            hooks: JsonObject = remove(hooks=existing, records=previous)
            for record in records:
                if isinstance(record, dict) and isinstance(
                    event := record.get("event"),
                    str,
                ):
                    entries: JsonValue = hooks.setdefault(event, [])
                    if isinstance(entries, list):
                        if record["entry"] in entries:
                            msg = (
                                "Identical hook owned by another registration"
                            )
                            raise ValueError(msg)
                        entries.append(deepcopy(x=record["entry"]))
            if hooks or self._provider.versioned:
                document["hooks"] = hooks
            else:
                _ = document.pop("hooks", None)
            if self._provider.versioned:
                document["version"] = 1
            owners[self._owner] = previous + [
                record for record in records if record not in previous
            ]
            write(path=self._receipt, owners=owners)
            save(
                path=self.path,
                data=document,
                backup_suffix=self._backup_suffix,
            )
            owners[self._owner] = records
            write(path=self._receipt, owners=owners)

    def _owners(self) -> JsonObject:
        """Inspect either ledger without changing user configuration.

        Returns:
            Existing ownership records.

        """
        if self._receipt.exists():
            return read(path=self._receipt)
        for path in self._legacy_receipts:
            if path.exists():
                return read(path=path)
        return {}

    def _migrate(self) -> None:
        """Rename a validated old ledger while both lock names are held.

        Raises:
            ValueError: When both ledgers exist; no ownership is discarded.

        """
        for legacy in self._legacy_receipts:
            if not legacy.exists():
                continue
            if self._receipt.exists():
                msg: str = (
                    "Two ownership ledgers exist; reconcile before editing"
                )
                raise ValueError(msg)
            _ = read(path=legacy)
            _ = legacy.replace(target=self._receipt)
