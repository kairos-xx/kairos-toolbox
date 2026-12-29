"""Verify durable worker ownership, expiry, recovery and serialization."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from sqlite3 import Connection, connect
from typing import TYPE_CHECKING, Final, final

import pytest
from mcp_shipyard.environments import (
    EnvironmentCommandResult,
    EnvironmentPolicyError,
    EnvironmentProfile,
    RuntimeCapabilities,
)
from mcp_shipyard.lease_store import Lease, LeaseStore
from mcp_shipyard.leases import EnvironmentLeases

from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path


@final
class Constants:
    """Describe the test-only recording provider.

    Attributes:
        capabilities: Explicit simulated policy guarantees.

    """

    capabilities: Final[RuntimeCapabilities] = RuntimeCapabilities(
        isolated=True,
        platforms=frozenset({"linux"}),
        network_modes=frozenset({"none"}),
        elevation_modes=frozenset({False}),
        package_modes=frozenset({"disabled"}),
        exposure_modes=frozenset({False}),
        supports_district_shell=True,
    )


@dataclass
class Worker:
    """Record worker operations without starting an external service.

    Attributes:
        fail_shell: Inject a shell installation failure.
        closed: Whether ownership cleanup completed.

    """

    fail_shell: bool = False
    closed: bool = False

    @staticmethod
    def run(
        *,
        argv: tuple[str, ...],
        timeout_seconds: float,
    ) -> EnvironmentCommandResult:
        """Return a deterministic command result.

        Args:
            argv: Guest command vector.
            timeout_seconds: Required execution deadline.

        Returns:
            Recorded command data.

        """
        return EnvironmentCommandResult(
            exit_code=0,
            stdout=" ".join(argv),
            stderr=str(object=timeout_seconds),
        )

    def install_shell(self) -> None:
        """Optionally fail shell setup to verify cleanup.

        Raises:
            RuntimeError: When the test injects a provisioning failure.

        """
        if self.fail_shell:
            msg: str = "shell failed"
            raise RuntimeError(msg)

    def close(self) -> None:
        """Mark this worker as destroyed."""
        self.closed = True


@dataclass
class Driver:
    """Recover recording workers by their durable names.

    Attributes:
        workers: Simulated external provider registry.
        fail_shell: Whether new workers reject shell installation.
        fail_destroy: Whether destruction cannot be confirmed.
        capabilities: Explicit test-only capabilities.

    """

    workers: dict[str, Worker] = field(default_factory=dict)
    fail_shell: bool = False
    fail_destroy: bool = False
    capabilities: RuntimeCapabilities = Constants.capabilities

    def create(self, *, name: str, profile: EnvironmentProfile) -> Worker:
        """Create a worker only after a complete policy check.

        Args:
            name: Host-generated identifier.
            profile: Selected profile.

        Returns:
            Recording worker.

        """
        self.capabilities.require(profile=profile)
        worker: Worker = Worker(fail_shell=self.fail_shell)
        self.workers[name] = worker
        return worker

    def attach(self, *, name: str, profile: EnvironmentProfile) -> Worker:
        """Reattach the exact existing worker.

        Args:
            name: Persisted identifier.
            profile: Revalidated profile.

        Returns:
            Original simulated worker instance.

        """
        self.capabilities.require(profile=profile)
        return self.workers[name]

    def destroy(self, *, name: str) -> None:
        """Destroy idempotently or report the injected failure.

        Args:
            name: Exact owned worker identifier.

        Raises:
            RuntimeError: When destruction fails.

        """
        if self.fail_destroy:
            msg: str = "cleanup failed"
            raise RuntimeError(msg)
        worker: Worker | None = self.workers.pop(name, None)
        if worker is not None:
            worker.close()


def manager(
    *,
    store: LeaseStore,
    driver: Driver,
    seconds: float = 1,
    shell_enabled: bool = False,
    maximum: int = 32,
) -> EnvironmentLeases:
    """Compose a deterministic manager around a persistent store.

    Args:
        store: Owned test registry.
        driver: Simulated external execution backend.
        seconds: Fixed wall-clock time.
        shell_enabled: Whether the profile requests shell installation.
        maximum: Maximum active lease capacity.

    Returns:
        Configured generic lease manager.

    """
    return EnvironmentLeases(
        store=store,
        profiles={
            "sealed": EnvironmentProfile(
                provider="test",
                template="sealed",
                platform="linux",
                district_shell=shell_enabled,
            ),
        },
        providers={"test": driver},
        clock=lambda: seconds,
        maximum=maximum,
    )


def test_owner_serialization_recovery_and_expiry(tmp_path: Path) -> None:
    """Lease state survives restart while ownership and deadlines still apply.

    Args:
        tmp_path: Isolated database root.

    """
    path: Path = tmp_path / "leases.db"
    store: LeaseStore = LeaseStore(path=path)
    driver: Driver = Driver()
    service: EnvironmentLeases = manager(store=store, driver=driver)
    lease: Lease = service.create(owner="alice", profile="sealed", seconds=10)
    with pytest.raises(
        expected_exception=EnvironmentPolicyError,
        match="unavailable",
    ):
        _ = service.get(owner="bob", identifier=lease.id)
    with service.worker(owner="alice", identifier=lease.id) as worker:
        expect(
            actual=worker.run(argv=("echo", "ok"), timeout_seconds=1).stdout,
            expected="echo ok",
        )
        with (
            pytest.raises(
                expected_exception=EnvironmentPolicyError,
                match="busy",
            ),
            service.worker(owner="alice", identifier=lease.id),
        ):
            pytest.fail(reason="Concurrent worker acquisition succeeded")
    store.close()
    resumed: EnvironmentLeases = manager(
        store=LeaseStore(path=path),
        driver=driver,
        seconds=5,
    )
    with resumed.worker(owner="alice", identifier=lease.id) as recovered:
        expect(actual=recovered, expected=driver.workers[lease.id])
    resumed.close()
    check(condition=not driver.workers, reason="Recovered workers leaked")
    expired: EnvironmentLeases = manager(
        store=LeaseStore(path=path),
        driver=driver,
        seconds=20,
    )
    with pytest.raises(
        expected_exception=EnvironmentPolicyError,
        match="unavailable",
    ):
        _ = expired.get(owner="alice", identifier=lease.id)
    expired.close()
    expired.close()


def test_capacity_reaper_and_idempotent_destroy(tmp_path: Path) -> None:
    """Bounded capacity, expiry and repeated destruction share one registry.

    Args:
        tmp_path: Isolated database root.

    """
    store: LeaseStore = LeaseStore(path=tmp_path / "leases.db")
    driver: Driver = Driver()
    service: EnvironmentLeases = manager(store=store, driver=driver, maximum=1)
    lease: Lease = service.create(owner="alice", profile="sealed")
    with pytest.raises(
        expected_exception=EnvironmentPolicyError,
        match="capacity",
    ):
        _ = service.create(owner="alice", profile="sealed")
    store.save(lease=replace(lease, expires=0))
    with pytest.raises(
        expected_exception=EnvironmentPolicyError,
        match="expired",
    ):
        _ = service.get(owner="alice", identifier=lease.id)
    expect(actual=service.reap(), expected=(lease.id,))
    service.destroy(owner="alice", identifier=lease.id)
    with pytest.raises(
        expected_exception=EnvironmentPolicyError,
        match="unavailable",
    ):
        service.destroy(owner="bob", identifier=lease.id)
    with pytest.raises(
        expected_exception=EnvironmentPolicyError,
        match="unavailable",
    ):
        service.destroy(owner="alice", identifier="unknown")
    service.close()


@pytest.mark.parametrize("fail_destroy", [False, True])
def test_shell_creation_failure_preserves_cleanup_evidence(
    tmp_path: Path,
    *,
    fail_destroy: bool,
) -> None:
    """Failed provisioning never returns a live shell lease.

    Args:
        tmp_path: Isolated database root.
        fail_destroy: Whether cleanup also fails.

    """
    store: LeaseStore = LeaseStore(path=tmp_path / "leases.db")
    driver: Driver = Driver(fail_shell=True, fail_destroy=fail_destroy)
    service: EnvironmentLeases = manager(
        store=store,
        driver=driver,
        shell_enabled=True,
    )
    with pytest.raises(
        expected_exception=ExceptionGroup if fail_destroy else RuntimeError,
    ):
        _ = service.create(owner="alice", profile="sealed")
    driver.fail_destroy = False
    service.close()


def test_policy_change_does_not_prevent_cleanup(tmp_path: Path) -> None:
    """A removed profile cannot be used but its recorded driver can destroy it.

    Args:
        tmp_path: Isolated database root.

    """
    store: LeaseStore = LeaseStore(path=tmp_path / "leases.db")
    driver: Driver = Driver()
    service: EnvironmentLeases = manager(store=store, driver=driver)
    lease: Lease = service.create(owner="alice", profile="sealed")
    changed: EnvironmentLeases = EnvironmentLeases(
        store=store,
        profiles={},
        providers={"test": driver},
    )
    with pytest.raises(
        expected_exception=EnvironmentPolicyError,
        match="changed",
    ):
        _ = changed.profile(lease=lease)
    changed.destroy(owner="alice", identifier=lease.id)
    changed.close()


def test_invalid_limits_and_future_registry_refused(tmp_path: Path) -> None:
    """Reject invalid requests and preserve newer registry formats.

    Args:
        tmp_path: Isolated database root.

    """
    path: Path = tmp_path / "leases.db"
    store: LeaseStore = LeaseStore(path=path)
    driver: Driver = Driver()
    with pytest.raises(expected_exception=ValueError, match="positive"):
        _ = manager(store=store, driver=driver, maximum=0)
    service: EnvironmentLeases = manager(store=store, driver=driver)
    for seconds in (0, float("inf"), -1, 3601):
        with pytest.raises(
            expected_exception=EnvironmentPolicyError,
            match="bounded",
        ):
            _ = service.create(
                owner="alice",
                profile="sealed",
                seconds=seconds,
            )
    expect(actual=store.get(identifier="unknown"), expected=None)
    service.close()
    connection: Connection = connect(database=path)
    connection.execute("PRAGMA user_version=999")
    connection.close()
    with pytest.raises(expected_exception=ValueError, match="Unsupported"):
        _ = LeaseStore(path=path)


def test_close_reports_all_failed_workers_and_retains_retry_state(
    tmp_path: Path,
) -> None:
    """Shutdown attempts every worker and preserves failed cleanup for restart.

    Args:
        tmp_path: Isolated registry directory.

    """
    path: Path = tmp_path / "leases.db"
    driver: Driver = Driver()
    service: EnvironmentLeases = manager(
        store=LeaseStore(path=path),
        driver=driver,
    )
    _ = service.create(owner="alice", profile="sealed")
    _ = service.create(owner="alice", profile="sealed")
    driver.fail_destroy = True
    with pytest.raises(expected_exception=ExceptionGroup) as captured:
        service.close()
    expect(actual=len(captured.value.exceptions), expected=2)
    service.close()
    driver.fail_destroy = False
    recovered: EnvironmentLeases = manager(
        store=LeaseStore(path=path),
        driver=driver,
    )
    expect(actual=len(recovered.reap()), expected=2)
    recovered.close()


def test_operation_deadline_never_outlives_lease(tmp_path: Path) -> None:
    """Cap operations by the active lease even with a longer profile timeout.

    Args:
        tmp_path: Isolated lease database.

    """
    service: EnvironmentLeases = manager(
        store=LeaseStore(path=tmp_path / "leases.db"),
        driver=Driver(),
    )
    try:
        short: Lease = service.create(
            owner="alice",
            profile="sealed",
            seconds=2,
        )
        long: Lease = service.create(
            owner="alice",
            profile="sealed",
            seconds=600,
        )
        expect(
            actual=service.timeout(owner="alice", identifier=short.id),
            expected=2,
        )
        expect(
            actual=service.timeout(owner="alice", identifier=long.id),
            expected=300,
        )
        with pytest.raises(
            expected_exception=EnvironmentPolicyError,
            match="unavailable",
        ):
            _ = service.timeout(owner="bob", identifier=short.id)
    finally:
        service.close()
