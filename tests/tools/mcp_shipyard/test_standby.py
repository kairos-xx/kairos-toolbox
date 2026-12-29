"""Verify paused workers retain tenant isolation and bounded cleanup."""

from __future__ import annotations

from dataclasses import dataclass, replace
from sqlite3 import connect
from typing import TYPE_CHECKING, override

import pytest
from mcp_shipyard.environments import (
    EnvironmentPolicyError,
    EnvironmentProfile,
)
from mcp_shipyard.lease_store import Lease, LeaseStore
from mcp_shipyard.leases import EnvironmentLeases

from tests.tools.mcp_shipyard.test_leases import Driver, Worker
from tests.tools.stationer.helpers import expect

if TYPE_CHECKING:
    from pathlib import Path


@dataclass
class WarmWorker(Worker):
    """Record optional provider pause and resume without a live VM.

    Attributes:
        paused: Whether guest CPU execution is suspended.
        fail_resume: Whether resuming is deliberately unavailable.

    """

    paused: bool = False
    fail_resume: bool = False

    def pause(self) -> None:
        """Suspend this unused worker."""
        self.paused = True

    def resume(self) -> None:
        """Resume only a usable worker.

        Raises:
            RuntimeError: When the fixture injects a resume failure.

        """
        if self.fail_resume:
            msg: str = "resume failed"
            raise RuntimeError(msg)
        self.paused = False


class WarmDriver(Driver):
    """Create workers supporting the optional suspension contract."""

    @override
    def create(self, *, name: str, profile: EnvironmentProfile) -> WarmWorker:
        """Create a new unused worker under an approved profile.

        Args:
            name: Host-generated durable worker identifier.
            profile: Immutable selected policy.

        Returns:
            New suspendable worker.

        """
        self.capabilities.require(profile=profile)
        worker: WarmWorker = WarmWorker()
        self.workers[name] = worker
        return worker


def test_standby_claim_once(tmp_path: Path) -> None:
    """Transfer an unused worker once and never recycle a tenant's guest.

    Args:
        tmp_path: Isolated durable lease registry.

    """
    store: LeaseStore = LeaseStore(path=tmp_path / "leases.db")
    driver: WarmDriver = WarmDriver()
    manager: EnvironmentLeases = EnvironmentLeases(
        store=store,
        providers={"fake": driver},
        profiles={
            "base": EnvironmentProfile(
                provider="fake",
                template="base",
                platform="linux",
            ),
        },
    )
    try:
        identifier: str = manager.prewarm(profile="base")
        with pytest.raises(
            expected_exception=EnvironmentPolicyError,
            match="unavailable",
        ):
            _ = manager.get(owner="alice", identifier=identifier)
        lease: Lease = manager.create(owner="alice", profile="base")
        expect(actual=lease.id, expected=identifier)
        expect(actual=lease.owner, expected="alice")
        expect(actual=len(driver.workers), expected=1)
        manager.destroy(owner="alice", identifier=identifier)
        second: Lease = manager.create(owner="bob", profile="base")
        expect(actual=second.id != identifier, expected=True)
        expect(actual=len(driver.workers), expected=1)
    finally:
        manager.close()


def test_standby_unsupported_cleanup(tmp_path: Path) -> None:
    """Destroy prepared workers when a provider cannot suspend them.

    Args:
        tmp_path: Isolated durable registry.

    """
    driver: Driver = Driver()
    manager: EnvironmentLeases = EnvironmentLeases(
        store=LeaseStore(path=tmp_path / "leases.db"),
        providers={"fake": driver},
        profiles={
            "base": EnvironmentProfile(
                provider="fake",
                template="base",
                platform="linux",
            ),
        },
    )
    try:
        with pytest.raises(
            expected_exception=EnvironmentPolicyError,
            match="suspend",
        ):
            _ = manager.prewarm(profile="base")
        expect(
            actual=all(worker.closed for worker in driver.workers.values()),
            expected=True,
        )
    finally:
        manager.close()


def test_standby_expiry_and_capacity(tmp_path: Path) -> None:
    """Count paused RAM against capacity and reap expired unused guests.

    Args:
        tmp_path: Isolated persistent registry.

    """
    clock: list[float] = [100.0]
    store: LeaseStore = LeaseStore(path=tmp_path / "leases.db")
    driver: WarmDriver = WarmDriver()
    manager: EnvironmentLeases = EnvironmentLeases(
        store=store,
        providers={"fake": driver},
        maximum=1,
        profiles={
            "base": EnvironmentProfile(
                provider="fake",
                template="base",
                platform="linux",
            ),
        },
        clock=lambda: clock[0],
    )
    try:
        identifier: str = manager.prewarm(profile="base", seconds=1)
        with pytest.raises(
            expected_exception=EnvironmentPolicyError,
            match="capacity",
        ):
            _ = manager.prewarm(profile="base")
        clock[0] = 102.0
        expect(actual=manager.reap(), expected=(identifier,))
        expect(actual=len(driver.workers), expected=0)
    finally:
        manager.close()


def test_standby_resume_failure(tmp_path: Path) -> None:
    """Destroy a failed standby instead of transferring it to another tenant.

    Args:
        tmp_path: Isolated persistent registry.

    """
    store: LeaseStore = LeaseStore(path=tmp_path / "leases.db")
    driver: WarmDriver = WarmDriver()
    manager: EnvironmentLeases = EnvironmentLeases(
        store=store,
        providers={"fake": driver},
        profiles={
            "base": EnvironmentProfile(
                provider="fake",
                template="base",
                platform="linux",
            ),
        },
    )
    try:
        identifier: str = manager.prewarm(profile="base")
        worker: Worker = driver.workers[identifier]
        if isinstance(worker, WarmWorker):
            worker.fail_resume = True
        with pytest.raises(
            expected_exception=RuntimeError,
            match="resume failed",
        ):
            _ = manager.create(owner="alice", profile="base")
        expect(actual=len(driver.workers), expected=0)
        record: Lease | None = store.get(identifier=identifier)
        expect(actual=record.state if record else None, expected="destroyed")
    finally:
        manager.close()


def test_standby_claim_has_one_winner(tmp_path: Path) -> None:
    """Reserve the exact standby record atomically before tenant ownership.

    Args:
        tmp_path: Isolated persistent registry.

    """
    store: LeaseStore = LeaseStore(path=tmp_path / "leases.db")
    previous: Lease = Lease(
        id="mcp-123456781234567812345678",
        owner="standby",
        profile="base",
        provider="fake",
        fingerprint="approved",
        expires=100,
        state="standby",
    )
    store.save(lease=previous)
    try:
        first: Lease = replace(previous, owner="alice", state="creating")
        second: Lease = replace(previous, owner="bob", state="creating")
        expect(
            actual=store.claim(previous=previous, claimed=first),
            expected=True,
        )
        expect(
            actual=store.claim(previous=previous, claimed=second),
            expected=False,
        )
        saved: Lease | None = store.get(identifier=previous.id)
        expect(actual=saved.owner if saved else None, expected="alice")
        with pytest.raises(expected_exception=ValueError, match="unchanged"):
            _ = store.claim(
                previous=previous,
                claimed=replace(first, profile="other"),
            )
    finally:
        store.close()


def test_lease_schema_upgrade_preserves_workers(tmp_path: Path) -> None:
    """Upgrade version-one metadata transactionally without losing leases.

    Args:
        tmp_path: Isolated persistent registry.

    """
    path: Path = tmp_path / "leases.db"
    store: LeaseStore = LeaseStore(path=path)
    record: Lease = Lease(
        id="mcp-123456781234567812345678",
        owner="alice",
        profile="base",
        provider="fake",
        fingerprint="approved",
        expires=100,
        state="active",
    )
    store.save(lease=record)
    store.close()
    with connect(database=path) as connection:
        _ = connection.execute("PRAGMA user_version=1")
    reopened: LeaseStore = LeaseStore(path=path)
    try:
        expect(actual=reopened.get(identifier=record.id), expected=record)
        with connect(database=path) as connection:
            expect(
                actual=connection.execute("PRAGMA user_version").fetchone()[0],
                expected=2,
            )
    finally:
        reopened.close()
