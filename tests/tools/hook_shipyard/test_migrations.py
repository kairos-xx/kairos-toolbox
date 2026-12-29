"""Protect existing ownership while renaming the reusable hook manager."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from hook_shipyard import HookManager, HookSpec, provider
from hook_shipyard.migrations import suffixes

from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path


def manager(*, directory: Path) -> HookManager:
    """Configure an isolated owner of native registrations.

    Args:
        directory: Isolated configuration root.

    Returns:
        Consumer-neutral hook manager.

    """
    return HookManager(
        provider=provider(name="codex"),
        root=directory,
        owner="formatter",
    )


def test_legacy_ownership_is_read_then_migrated_on_write(
    tmp_path: Path,
) -> None:
    """Inspection stays read-only and updates move validated ownership safely.

    Args:
        tmp_path: Isolated configuration root.

    """
    service: HookManager = manager(directory=tmp_path)
    spec: HookSpec = HookSpec(event="PreToolUse", command="python format.py")
    path: Path = service.install(specs=[spec])
    receipt: Path = path.with_name(name=path.name + ".hook-shipyard-owners")
    legacy: Path = path.with_name(
        name=path.name + suffixes(kind="receipts")[0],
    )
    _ = receipt.replace(target=legacy)
    before: bytes = path.read_bytes()
    check(
        condition=bool(service.inspect()["registrations"]),
        reason="existing ownership remains visible",
    )
    check(condition=legacy.exists(), reason="inspection must not migrate")
    _ = service.install(specs=[spec])
    expect(actual=path.read_bytes(), expected=before)
    check(condition=receipt.is_file(), reason="new receipt must exist")
    check(condition=not legacy.exists(), reason="only one ledger stays live")
    service.uninstall()
    expect(actual=service.inspect()["registrations"], expected=[])


def test_conflicting_ledgers_are_not_overwritten(tmp_path: Path) -> None:
    """Never choose one ledger silently when two versions both have state.

    Args:
        tmp_path: Isolated configuration root.

    """
    service: HookManager = manager(directory=tmp_path)
    path: Path = service.install(specs=[])
    receipt: Path = path.with_name(name=path.name + ".hook-shipyard-owners")
    legacy: Path = path.with_name(
        name=path.name + suffixes(kind="receipts")[0],
    )
    _ = legacy.write_bytes(data=receipt.read_bytes())
    before: bytes = path.read_bytes()
    with pytest.raises(expected_exception=ValueError, match="Two ownership"):
        service.uninstall()
    expect(actual=path.read_bytes(), expected=before)
    check(condition=legacy.exists(), reason="legacy state must be preserved")


def test_legacy_writer_lock_blocks_new_writer(tmp_path: Path) -> None:
    """Honor the previous writer's lock while avoiding partial new locks.

    Args:
        tmp_path: Isolated configuration root.

    """
    service: HookManager = manager(directory=tmp_path)
    service.path.parent.mkdir(parents=True)
    legacy: Path = service.path.with_name(
        name=service.path.name + suffixes(kind="locks")[0],
    )
    _ = legacy.write_text(data="busy")
    with pytest.raises(expected_exception=FileExistsError):
        _ = service.install(specs=[])
    expect(actual=legacy.read_text(), expected="busy")
    check(condition=not service.path.exists(), reason="native file untouched")


def test_corrupt_legacy_state_is_retained(tmp_path: Path) -> None:
    """Reject corrupt state before renaming or updating native configuration.

    Args:
        tmp_path: Isolated configuration root.

    """
    service: HookManager = manager(directory=tmp_path)
    service.path.parent.mkdir(parents=True)
    legacy: Path = service.path.with_name(
        name=service.path.name + suffixes(kind="receipts")[0],
    )
    _ = legacy.write_text(data="{broken")
    with pytest.raises(expected_exception=ValueError, match="not valid JSON"):
        service.uninstall()
    expect(actual=legacy.read_text(), expected="{broken")
