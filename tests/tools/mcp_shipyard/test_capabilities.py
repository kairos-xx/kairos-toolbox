"""Verify worker credential ownership, scope, expiry and revocation."""

from __future__ import annotations

from sqlite3 import connect
from typing import TYPE_CHECKING

import pytest
from mcp_shipyard.capabilities import (
    CapabilityError,
    CapabilityStore,
    Constants,
    IssuedCapability,
)

from tests.tools.stationer.helpers import expect

if TYPE_CHECKING:
    from pathlib import Path


def test_capability_restart_and_revocation(tmp_path: Path) -> None:
    """Persist only digests and keep revocation effective across restarts.

    Args:
        tmp_path: Isolated private ledger directory.

    """
    path: Path = tmp_path / "access.db"
    store: CapabilityStore = CapabilityStore(path=path, clock=lambda: 100)
    issued: IssuedCapability = store.issue(
        owner="alice",
        worker="worker-1",
        scopes=frozenset({"shell"}),
        expires=200,
    )
    expect(actual=issued.token in repr(issued), expected=False)
    expect(actual=issued.token.encode() in path.read_bytes(), expected=False)
    expect(
        actual=store.authorize(token=issued.token, scope="shell"),
        expected=issued.grant,
    )
    expect(
        actual=store.revoke(owner="bob", token=issued.token),
        expected=False,
    )
    with pytest.raises(expected_exception=CapabilityError, match="operation"):
        _ = store.authorize(token=issued.token, scope="resource:8080")
    store.close()
    store.close()
    reopened: CapabilityStore = CapabilityStore(path=path, clock=lambda: 100)
    try:
        expect(
            actual=reopened.authorize(token=issued.token, scope="shell"),
            expected=issued.grant,
        )
        expect(
            actual=reopened.revoke(owner="alice", token=issued.token),
            expected=True,
        )
        expect(
            actual=reopened.revoke(owner="alice", token=issued.token),
            expected=True,
        )
        with pytest.raises(
            expected_exception=CapabilityError,
            match="unavailable",
        ):
            _ = reopened.authorize(token=issued.token, scope="shell")
    finally:
        reopened.close()


def test_capability_expiry_and_quota(tmp_path: Path) -> None:
    """Bound issuance and reclaim expired rows without reviving old tokens.

    Args:
        tmp_path: Isolated private ledger directory.

    """
    clock: list[float] = [100]
    store: CapabilityStore = CapabilityStore(
        path=tmp_path / "access.db",
        clock=lambda: clock[0],
    )
    try:
        first: IssuedCapability | None = None
        for _ in range(Constants.per_owner):
            first = store.issue(
                owner="alice",
                worker="worker-1",
                scopes=frozenset({"shell"}),
                expires=101,
            )
        with pytest.raises(expected_exception=CapabilityError, match="quota"):
            _ = store.issue(
                owner="alice",
                worker="worker-1",
                scopes=frozenset({"shell"}),
                expires=101,
            )
        clock[0] = 102
        if first is not None:
            with pytest.raises(
                expected_exception=CapabilityError,
                match="unavailable",
            ):
                _ = store.authorize(token=first.token, scope="shell")
        fresh: IssuedCapability = store.issue(
            owner="alice",
            worker="worker-2",
            scopes=frozenset({"resource:8080"}),
            expires=200,
        )
        expect(
            actual=store.authorize(
                token=fresh.token,
                scope="resource:8080",
            ).worker,
            expected="worker-2",
        )
    finally:
        store.close()


@pytest.mark.parametrize(
    "scope",
    [
        "*",
        "admin",
        "resource:0",
        "resource:65536",
        "resource:99999",
        "resource:080",
        "shell\n",
    ],
)
def test_capability_scope_refusal(tmp_path: Path, scope: str) -> None:
    """Refuse wildcards and malformed resource destinations before issuance.

    Args:
        tmp_path: Isolated private ledger directory.
        scope: Unsupported requested scope.

    """
    store: CapabilityStore = CapabilityStore(
        path=tmp_path / "access.db",
        clock=lambda: 100,
    )
    try:
        with pytest.raises(
            expected_exception=CapabilityError,
            match="authorization",
        ):
            _ = store.issue(
                owner="alice",
                worker="worker-1",
                scopes=frozenset({scope}),
                expires=200,
            )
    finally:
        store.close()


@pytest.mark.parametrize(
    "expires",
    [100, 99, 3701, float("inf"), float("nan")],
)
def test_capability_deadline_refusal(tmp_path: Path, expires: float) -> None:
    """Refuse expired, excessive and nonfinite capability lifetimes.

    Args:
        tmp_path: Isolated private ledger directory.
        expires: Invalid absolute deadline.

    """
    store: CapabilityStore = CapabilityStore(
        path=tmp_path / "access.db",
        clock=lambda: 100,
    )
    try:
        with pytest.raises(expected_exception=CapabilityError, match="expiry"):
            _ = store.issue(
                owner="alice",
                worker="worker-1",
                scopes=frozenset({"shell"}),
                expires=expires,
            )
    finally:
        store.close()


@pytest.mark.parametrize(
    "value",
    ["", "Bearer secret", "shc1_../escape", "x" * 1024],
)
def test_capability_encoding_refusal(tmp_path: Path, value: str) -> None:
    """Reject malformed bearer input before indexing the private registry.

    Args:
        tmp_path: Isolated private ledger directory.
        value: Unsupported input credential.

    """
    store: CapabilityStore = CapabilityStore(path=tmp_path / "access.db")
    try:
        with pytest.raises(
            expected_exception=CapabilityError,
            match="unavailable",
        ):
            _ = store.authorize(token=value, scope="shell")
    finally:
        store.close()


@pytest.mark.parametrize("raw", ["{}", "[42]", "invalid"])
def test_capability_corrupt_scope_refusal(tmp_path: Path, raw: str) -> None:
    """Refuse corrupted persisted authorization instead of widening access.

    Args:
        tmp_path: Isolated ledger directory.
        raw: Malformed stored scope payload.

    """
    path: Path = tmp_path / "access.db"
    store: CapabilityStore = CapabilityStore(path=path, clock=lambda: 100)
    try:
        issued: IssuedCapability = store.issue(
            owner="alice",
            worker="worker-1",
            scopes=frozenset({"shell"}),
            expires=200,
        )
        with connect(database=path) as connection:
            _ = connection.execute("UPDATE capabilities SET scopes=?", (raw,))
        with pytest.raises(
            expected_exception=CapabilityError,
            match="authorization",
        ):
            _ = store.authorize(token=issued.token, scope="shell")
    finally:
        store.close()


def test_capability_new_schema_refusal(tmp_path: Path) -> None:
    """Preserve unsupported ledger versions without changing their records.

    Args:
        tmp_path: Isolated ledger directory.

    """
    path: Path = tmp_path / "access.db"
    with connect(database=path) as connection:
        _ = connection.execute("PRAGMA user_version=999")
    with pytest.raises(expected_exception=ValueError, match="schema"):
        _ = CapabilityStore(path=path)
    with connect(database=path) as connection:
        expect(
            actual=connection.execute("PRAGMA user_version").fetchone()[0],
            expected=999,
        )
