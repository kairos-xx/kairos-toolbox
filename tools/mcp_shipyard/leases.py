"""Own recoverable, expiring environments for any MCP application."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, replace
from hashlib import sha256
from json import dumps
from math import isfinite
from secrets import token_hex
from threading import Lock, RLock
from time import time
from typing import TYPE_CHECKING, Final, Protocol, final

from .environments import EnvironmentPolicyError
from .features import SuspendableEnvironment
from .lease_store import Lease

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping

    from .environments import (
        DisposableEnvironment,
        EnvironmentProfile,
        RuntimeCapabilities,
    )
    from .lease_store import LeaseStore


class ManagedProvider(Protocol):
    """Recover and destroy only the provider's labeled, owned workers."""

    @property
    def capabilities(self) -> RuntimeCapabilities:
        """Return policies this provider enforces.

        Returns:
            Provider policy capabilities.

        """
        ...

    def create(
        self,
        *,
        name: str,
        profile: EnvironmentProfile,
    ) -> DisposableEnvironment:
        """Create and own a worker, cleaning partial failures.

        Args:
            name: Host-generated persistent worker identifier.
            profile: Operator-approved execution contract.

        Returns:
            Started disposable worker.

        """
        ...

    def attach(
        self,
        *,
        name: str,
        profile: EnvironmentProfile,
    ) -> DisposableEnvironment:
        """Recover a labeled worker after validating its ownership.

        Args:
            name: Persisted worker identifier.
            profile: Unchanged approved execution contract.

        Returns:
            Recovered disposable worker.

        """
        ...

    def destroy(self, *, name: str) -> None:
        """Destroy a labeled worker, even after policy configuration changes.

        Args:
            name: Persisted worker identifier.

        """
        ...


def fingerprint(*, profile: EnvironmentProfile) -> str:
    """Bind restart recovery to an unchanged operator policy.

    Args:
        profile: Full approved profile.

    Returns:
        SHA-256 of the canonical configuration.

    """
    return sha256(
        data=dumps(
            obj=asdict(obj=profile),
            sort_keys=True,
            allow_nan=False,
        ).encode(),
    ).hexdigest()


@final
class Constants:
    """Bound disposable lease lifetimes.

    Attributes:
        maximum_seconds: Longest allowed worker lease.

    """

    maximum_seconds: Final[int] = 3600


class EnvironmentLeases:
    """Manage ownership, serialization, deadlines and recoverable cleanup."""

    def __init__(
        self,
        *,
        store: LeaseStore,
        profiles: Mapping[str, EnvironmentProfile],
        providers: Mapping[str, ManagedProvider],
        clock: Callable[[], float] = time,
        maximum: int = 32,
    ) -> None:
        """Freeze the operator catalog and bind its durable registry.

        Args:
            store: Registry owned by this manager.
            profiles: Agent-selectable profile names.
            providers: Registered managed execution drivers.
            clock: Wall clock for expiration and deterministic tests.
            maximum: Maximum live or partially created leases.

        Raises:
            ValueError: When the worker capacity is invalid.

        """
        if maximum <= 0:
            msg: str = "Environment capacity must be positive"
            raise ValueError(msg)
        self._store: LeaseStore = store
        self._profiles: dict[str, EnvironmentProfile] = dict(profiles)
        self._providers: dict[str, ManagedProvider] = dict(providers)
        self._clock: Callable[[], float] = clock
        self._maximum: int = maximum
        self._guard: RLock = RLock()
        self._workers: dict[str, DisposableEnvironment] = {}
        self._locks: dict[str, Lock] = {}
        self._pending: set[str] = set()
        self._closed: bool = False

    def create(
        self,
        *,
        owner: str,
        profile: str,
        seconds: float = 900,
    ) -> Lease:
        """Claim a warm worker or create one disposable tenant environment.

        Args:
            owner: Authenticated tenant identifier.
            profile: Operator-approved profile name.
            seconds: Bounded lease lifetime.

        Returns:
            Active tenant-owned worker lease.

        """
        return self._create(
            owner=owner,
            profile=profile,
            seconds=seconds,
            standby=False,
        )

    def prewarm(self, *, profile: str, seconds: float = 900) -> str:
        """Prepare one bounded, unused standby without an agent capability.

        Args:
            profile: Operator-selected profile to prepare.
            seconds: Maximum standby lifetime before automatic destruction.

        Returns:
            Standby identifier, which does not grant access to the worker.

        """
        return self._create(
            owner="standby-" + token_hex(nbytes=24),
            profile=profile,
            seconds=seconds,
            standby=True,
        ).id

    def _create(
        self,
        *,
        owner: str,
        profile: str,
        seconds: float,
        standby: bool,
    ) -> Lease:
        """Create one disposable lease without accepting policy overrides.

        Args:
            owner: Transport-authenticated subject.
            profile: Registered execution profile name.
            seconds: Requested lifetime, bounded to one hour.
            standby: Whether to suspend the unused worker before returning.

        Returns:
            Active durable lease after optional shell provisioning.

        Raises:
            EnvironmentPolicyError: When the request or lifetime is invalid.
            BaseExceptionGroup: When creation and cleanup both fail.

        """
        if (
            not owner
            or profile not in self._profiles
            or isinstance(seconds, bool)
            or not isfinite(seconds)
            or not 0 < seconds <= Constants.maximum_seconds
        ):
            msg: str = (
                "Expected an approved profile, owner and bounded lifetime"
            )
            raise EnvironmentPolicyError(msg)
        selected: EnvironmentProfile = self._profiles[profile]
        driver: ManagedProvider = self._providers[selected.provider]
        driver.capabilities.require(profile=selected)
        if not standby:
            warmed: Lease | None = self._claim_warm(
                owner=owner,
                profile=profile,
                seconds=seconds,
            )
            if warmed is not None:
                return warmed
        with self._guard:
            if (
                sum(
                    lease.state in {"creating", "standby", "active", "revoked"}
                    for lease in self._store.all()
                )
                >= self._maximum
            ):
                msg = "Disposable environment capacity is exhausted"
                raise EnvironmentPolicyError(msg)
            lease: Lease = Lease(
                id=f"mcp-{token_hex(nbytes=12)}",
                owner=owner,
                profile=profile,
                provider=selected.provider,
                fingerprint=fingerprint(profile=selected),
                expires=self._clock() + seconds,
                state="creating",
            )
            self._store.save(lease=lease)
            self._pending.add(lease.id)
        try:
            worker: DisposableEnvironment = driver.create(
                name=lease.id,
                profile=selected,
            )
            with self._guard:
                self._workers[lease.id] = worker
                self._locks[lease.id] = Lock()
            if selected.district_shell:
                worker.install_shell()
            if standby:
                _suspendable(worker=worker).pause()
            self._check_expiry(lease=lease)
            lease = replace(lease, state="standby" if standby else "active")
            self._store.save(lease=lease)
        except BaseException as primary:
            try:
                self.destroy(owner=owner, identifier=lease.id)
            except (OSError, RuntimeError, ValueError) as cleanup:
                msg = "Environment creation and cleanup failed"
                raise BaseExceptionGroup(msg, [primary, cleanup]) from None
            raise
        finally:
            with self._guard:
                self._pending.discard(lease.id)
        return lease

    def get(self, *, owner: str, identifier: str) -> Lease:
        """Authorize ownership and current expiry on every operation.

        Args:
            owner: Authenticated subject, never a caller-supplied claim.
            identifier: Worker lease identifier.

        Returns:
            Current active lease.

        Raises:
            EnvironmentPolicyError: When ownership, state or expiration fails.

        """
        lease: Lease | None = self._store.get(identifier=identifier)
        if lease is None or lease.owner != owner or lease.state != "active":
            msg: str = "Environment lease is unavailable or expired"
            raise EnvironmentPolicyError(msg)
        self._check_expiry(lease=lease)
        return lease

    def timeout(self, *, owner: str, identifier: str) -> float:
        """Bound an operation by both policy and remaining lease lifetime.

        Args:
            owner: Transport-authenticated subject.
            identifier: Active lease identifier.

        Returns:
            Positive operation deadline in seconds.

        Raises:
            EnvironmentPolicyError: When no lease lifetime remains.

        """
        lease: Lease = self.get(owner=owner, identifier=identifier)
        remaining: float = lease.expires - self._clock()
        if remaining <= 0:
            msg: str = "Environment lease is unavailable or expired"
            raise EnvironmentPolicyError(msg)
        return min(self.profile(lease=lease).policy.timeout_seconds, remaining)

    def profile(self, *, lease: Lease) -> EnvironmentProfile:
        """Require the policy bound at creation, including after restart.

        Args:
            lease: Current durable lease.

        Returns:
            Unchanged operator profile.

        Raises:
            EnvironmentPolicyError: When the policy was removed or changed.

        """
        selected: EnvironmentProfile | None = self._profiles.get(lease.profile)
        if (
            selected is None
            or fingerprint(profile=selected) != lease.fingerprint
        ):
            msg: str = "Environment policy changed; recreate this lease"
            raise EnvironmentPolicyError(msg)
        return selected

    @contextmanager
    def worker(
        self,
        *,
        owner: str,
        identifier: str,
    ) -> Generator[DisposableEnvironment]:
        """Serialize work without unbounded waiting or queued requests.

        Args:
            owner: Authenticated subject.
            identifier: Active lease identifier.

        Yields:
            Exclusive access to the owned execution backend.

        Raises:
            EnvironmentPolicyError: When another operation owns the worker.

        """
        lease: Lease = self.get(owner=owner, identifier=identifier)
        selected: EnvironmentProfile = self.profile(lease=lease)
        with self._guard:
            if identifier not in self._workers:
                self._workers[identifier] = self._providers[
                    selected.provider
                ].attach(name=identifier, profile=selected)
            lock: Lock = self._locks.setdefault(identifier, Lock())
            instance: DisposableEnvironment = self._workers[identifier]
        if not lock.acquire(blocking=False):
            msg: str = "Environment is busy; retry after the active operation"
            raise EnvironmentPolicyError(msg)
        try:
            _ = self.get(owner=owner, identifier=identifier)
            yield instance
        finally:
            lock.release()

    def destroy(self, *, owner: str, identifier: str) -> None:
        """Revoke first, then confirm backend destruction; safe to retry.

        Args:
            owner: Authenticated owner.
            identifier: Durable worker identifier.

        Raises:
            EnvironmentPolicyError: When the caller does not own the lease.

        """
        lease: Lease | None = self._store.get(identifier=identifier)
        if lease is None or lease.owner != owner:
            msg: str = "Environment lease is unavailable"
            raise EnvironmentPolicyError(msg)
        if lease.state == "destroyed":
            return
        self._store.save(lease=replace(lease, state="revoked"))
        self._providers[lease.provider].destroy(name=identifier)
        with self._guard:
            _ = self._workers.pop(identifier, None)
            _ = self._locks.pop(identifier, None)
        self._store.save(lease=replace(lease, state="destroyed"))

    def reap(self) -> tuple[str, ...]:
        """Destroy expired workers and interrupted creation/revocation states.

        Returns:
            Confirmed reclaimed worker identifiers.

        """
        destroyed: list[str] = []
        for lease in self._store.all():
            with self._guard:
                if lease.id in self._pending:
                    continue
            if lease.state in {"creating", "revoked"} or (
                lease.state in {"active", "standby"}
                and lease.expires <= self._clock()
            ):
                self.destroy(owner=lease.owner, identifier=lease.id)
                destroyed.append(lease.id)
        return tuple(destroyed)

    def close(self) -> None:
        """Destroy every owned worker and close the registry idempotently.

        Raises:
            ExceptionGroup: When one or more workers could not be destroyed.

        """
        if self._closed:
            return
        errors: list[Exception] = []
        try:
            for lease in self._store.all():
                if lease.state != "destroyed":
                    try:
                        self.destroy(owner=lease.owner, identifier=lease.id)
                    except (
                        OSError,
                        RuntimeError,
                        ValueError,
                        KeyError,
                        ExceptionGroup,
                    ) as error:
                        errors.append(error)
        finally:
            self._store.close()
            self._closed = True
        if errors:
            msg: str = "Some disposable environments could not be destroyed"
            raise ExceptionGroup(msg, errors)

    def _claim_warm(
        self,
        *,
        owner: str,
        profile: str,
        seconds: float,
    ) -> Lease | None:
        """Resume only one unused standby with matching immutable policy.

        Args:
            owner: Authenticated claiming tenant.
            profile: Selected approved profile.
            seconds: New bounded tenant lifetime.

        Returns:
            Active claimed lease, or None when no standby is available.

        Raises:
            EnvironmentPolicyError: When a standby cannot be safely resumed.
            BaseExceptionGroup: When resume and owned cleanup both fail.

        """
        selected: EnvironmentProfile = self._profiles[profile]
        with self._guard:
            for previous in self._store.all():
                if (
                    previous.state != "standby"
                    or previous.profile != profile
                    or previous.fingerprint != fingerprint(profile=selected)
                    or previous.expires <= self._clock()
                ):
                    continue
                claimed: Lease = replace(
                    previous,
                    owner=owner,
                    expires=self._clock() + seconds,
                    state="creating",
                )
                if not self._store.claim(previous=previous, claimed=claimed):
                    continue
                self._pending.add(claimed.id)
                break
            else:
                return None
        try:
            worker: DisposableEnvironment | None = self._workers.get(
                claimed.id,
            )
            if worker is None:
                worker = self._providers[selected.provider].attach(
                    name=claimed.id,
                    profile=selected,
                )
            _suspendable(worker=worker).resume()
            self._check_expiry(lease=claimed)
            with self._guard:
                self._workers[claimed.id] = worker
                self._locks[claimed.id] = Lock()
            claimed = replace(claimed, state="active")
            self._store.save(lease=claimed)
        except BaseException as primary:
            try:
                self.destroy(owner=owner, identifier=claimed.id)
            except (OSError, RuntimeError, ValueError) as cleanup:
                msg: str = "Standby resume and cleanup both failed"
                raise BaseExceptionGroup(msg, [primary, cleanup]) from None
            raise
        else:
            return claimed
        finally:
            with self._guard:
                self._pending.discard(claimed.id)

    def _check_expiry(self, *, lease: Lease) -> None:
        """Reject expired leases during both provisioning and normal access.

        Args:
            lease: Durable deadline bound to this worker.

        Raises:
            EnvironmentPolicyError: When the deadline has passed.

        """
        if lease.expires <= self._clock():
            msg: str = "Environment lease is unavailable or expired"
            raise EnvironmentPolicyError(msg)


def _suspendable(*, worker: DisposableEnvironment) -> SuspendableEnvironment:
    """Require explicit provider support before retaining a paused guest.

    Args:
        worker: Prepared disposable worker.

    Returns:
        Worker implementing the optional pause and resume contract.

    Raises:
        EnvironmentPolicyError: When suspension is unsupported.

    """
    if not isinstance(worker, SuspendableEnvironment):
        msg: str = "This provider cannot suspend or resume standby workers"
        raise EnvironmentPolicyError(msg)
    return worker
