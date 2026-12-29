"""Verify refusal, recovery and serialization of native hook changes."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

import pytest
from hook_shipyard import HookManager, HookSpec, provider
from hook_shipyard.storage import locked, save

from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path
    from types import ModuleType

    from hook_shipyard.models import JsonObject


def test_failed_native_commit_is_recoverable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Intent receipts survive failure and retries replace the correct owner.

    Args:
        tmp_path: Isolated native settings.
        monkeypatch: Injects a failing native commit only.

    """
    manager: HookManager = HookManager(
        provider=provider(name="codex"),
        root=tmp_path,
        owner="guard",
    )
    _ = manager.install(specs=[HookSpec(event="PreToolUse", command="old")])
    module: ModuleType = import_module(name="hook_shipyard.manager")

    def fail(*, path: Path, data: JsonObject, backup_suffix: str) -> None:
        """Reject a native write without discarding the receipt intent.

        Args:
            path: Native destination.
            data: Desired preserved document.
            backup_suffix: Expected native backup contract.

        Raises:
            OSError: Controlled disk failure.

        """
        expect(actual=path, expected=manager.path)
        expect(actual=backup_suffix, expected=".hook-shipyard-bak")
        check(condition="hooks" in data, reason="native commit missing hooks")
        msg: str = "injected disk failure"
        raise OSError(msg)

    with monkeypatch.context() as patch:
        patch.setattr(target=module, name="save", value=fail)
        with pytest.raises(expected_exception=OSError, match="injected"):
            _ = manager.install(
                specs=[HookSpec(event="PreToolUse", command="new")],
            )
    _ = manager.install(specs=[HookSpec(event="PreToolUse", command="new")])
    text: str = manager.path.read_text(encoding="utf-8")
    check(
        condition='"new"' in text and '"old"' not in text,
        reason="retry failed",
    )
    manager.uninstall()
    expect(actual=manager.inspect()["registrations"], expected=[])


def test_busy_lock_refuses_without_mutation(tmp_path: Path) -> None:
    """Managers do not wait indefinitely or steal another writer's lock.

    Args:
        tmp_path: Isolated native configuration root.

    """
    manager: HookManager = HookManager(
        provider=provider(name="codex"),
        root=tmp_path,
        owner="guard",
    )
    with (
        locked(path=manager.path),
        pytest.raises(expected_exception=FileExistsError),
    ):
        _ = manager.install(
            specs=[HookSpec(event="PreToolUse", command="guard")],
        )
    check(
        condition=not manager.path.exists(),
        reason="busy writer changed native file",
    )


def test_future_receipt_and_symlink_are_refused(tmp_path: Path) -> None:
    """Unknown schemas and symlink destinations cannot be overwritten.

    Args:
        tmp_path: Isolated native configuration root.

    """
    manager: HookManager = HookManager(
        provider=provider(name="codex"),
        root=tmp_path,
        owner="guard",
    )
    manager.path.parent.mkdir(parents=True)
    receipt: Path = manager.path.with_name(
        name=manager.path.name + ".hook-shipyard-owners",
    )
    save(path=receipt, data={"version": 999, "owners": {}})
    with pytest.raises(expected_exception=ValueError, match="Unsupported"):
        _ = manager.install(
            specs=[HookSpec(event="PreToolUse", command="guard")],
        )
    receipt.unlink()
    target: Path = tmp_path / "original.json"
    target.write_text(data='{"keep":true}', encoding="utf-8")
    manager.path.symlink_to(target=target)
    with pytest.raises(expected_exception=ValueError, match="symlink"):
        _ = manager.install(
            specs=[HookSpec(event="PreToolUse", command="guard")],
        )
    expect(actual=target.read_text(encoding="utf-8"), expected='{"keep":true}')


def test_invalid_specs_and_duplicates_fail_early(tmp_path: Path) -> None:
    """Capabilities and ownership cannot be weakened through registration.

    Args:
        tmp_path: Isolated native configuration root.

    """
    with pytest.raises(expected_exception=ValueError, match="valid"):
        _ = HookSpec(event="PreToolUse", command="guard", timeout=float("inf"))
    with pytest.raises(expected_exception=ValueError, match="Unknown"):
        _ = provider(name="unknown")
    with pytest.raises(expected_exception=ValueError, match="identifier"):
        _ = HookManager(
            provider=provider(name="codex"),
            root=tmp_path,
            owner="../other",
        )
    manager: HookManager = HookManager(
        provider=provider(name="codex"),
        root=tmp_path,
        owner="guard",
    )
    _ = manager.install(specs=[HookSpec(event="PreToolUse", command="guard")])
    other: HookManager = HookManager(
        provider=provider(name="codex"),
        root=tmp_path,
        owner="other",
    )
    with pytest.raises(expected_exception=ValueError, match="Identical"):
        _ = other.install(
            specs=[HookSpec(event="PreToolUse", command="guard")],
        )


def test_future_native_version_and_corrupt_receipt_refuse_changes(
    tmp_path: Path,
) -> None:
    """A future host schema or corrupt ownership cannot be normalized away.

    Args:
        tmp_path: Isolated native configuration root.

    """
    manager: HookManager = HookManager(
        provider=provider(name="cursor"),
        root=tmp_path,
        owner="guard",
    )
    save(path=manager.path, data={"version": 2, "hooks": {}})
    with pytest.raises(expected_exception=ValueError, match="version"):
        _ = manager.install(
            specs=[HookSpec(event="preToolUse", command="guard")],
        )
    expect(
        actual=manager.path.read_text(encoding="utf-8").count('"version": 2'),
        expected=1,
    )
    save(path=manager.path, data={"version": 1, "hooks": {}})
    receipt: Path = manager.path.with_name(
        name=manager.path.name + ".hook-shipyard-owners",
    )
    save(path=receipt, data={"version": 1, "owners": {"guard": [None]}})
    with pytest.raises(expected_exception=ValueError, match="Invalid"):
        manager.uninstall()
