"""Verify catalog-only package grants and owner-scoped environment tools."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from hashlib import sha256
from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest
from mcp_shipyard.broker import EnvironmentBroker, WheelArtifact, snapshot
from mcp_shipyard.environments import (
    EnvironmentCommandResult,
    EnvironmentPolicyError,
    EnvironmentProfile,
    ResourcePolicy,
    RuntimeCapabilities,
)
from mcp_shipyard.lease_store import LeaseStore
from mcp_shipyard.leases import EnvironmentLeases
from mcp_shipyard.pipelines import PipelineRequest
from mcp_shipyard.tools import ToolRegistry

from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

    from mcp_shipyard.features import TerminalChannel
    from mcp_shipyard.models import JsonObject


@dataclass
class Worker:
    """Record approved optional operations.

    Attributes:
        channel: Terminal control double.
        closed: Whether the lease was destroyed.

    """

    channel: MagicMock = field(default_factory=MagicMock)
    closed: bool = False

    @staticmethod
    def run(
        *,
        argv: tuple[str, ...],
        timeout_seconds: float,
    ) -> EnvironmentCommandResult:
        """Return the literal argv for an injection-safety assertion.

        Args:
            argv: Exact guest command arguments.
            timeout_seconds: Enforced deadline.

        Returns:
            Recording command result.

        """
        return EnvironmentCommandResult(
            exit_code=7,
            stdout="|".join(argv),
            stderr=str(object=timeout_seconds),
        )

    @staticmethod
    def install_shell() -> None:
        """Accept the test profile's explicit shell grant."""

    @staticmethod
    def install_packages(
        *,
        wheels: tuple[Path, ...],
        system: bool,
    ) -> EnvironmentCommandResult:
        """Observe verified private copies during installation.

        Args:
            wheels: Private wheel snapshots.
            system: Requested installation scope.

        Returns:
            Recorded installer outcome.

        """
        return EnvironmentCommandResult(
            exit_code=0,
            stdout=wheels[0].read_text(),
            stderr=str(object=system),
        )

    @staticmethod
    def request_resource(
        *,
        port: int,
        method: str,
        path: str,
        body: bytes,
        content_type: str,
    ) -> JsonObject:
        """Record the broker-approved loopback request.

        Args:
            port: Allowlisted port.
            method: Request method.
            path: Relative target.
            body: Request bytes.
            content_type: Media type.

        Returns:
            Recording service response.

        """
        return {
            "port": port,
            "method": method,
            "path": path,
            "body": body.decode(),
            "content_type": content_type,
        }

    def open_terminal(self) -> TerminalChannel:
        """Return the recording channel.

        Returns:
            Bounded channel double.

        """
        return self.channel

    def close(self) -> None:
        """Record confirmed worker destruction."""
        self.closed = True


@dataclass
class Driver:
    """Provide one in-memory worker under explicit test-only guarantees.

    Attributes:
        worker: Recording disposable backend.

    """

    worker: Worker = field(default_factory=Worker)

    @property
    def capabilities(self) -> RuntimeCapabilities:
        """Declare the simulated backend's supported policy.

        Returns:
            Test-only provider capabilities.

        """
        return RuntimeCapabilities(
            isolated=True,
            platforms=frozenset({"linux"}),
            network_modes=frozenset({"none"}),
            elevation_modes=frozenset({False}),
            package_modes=frozenset({"disabled", "environment"}),
            exposure_modes=frozenset({False, True}),
            supports_district_shell=True,
        )

    def create(self, *, name: str, profile: EnvironmentProfile) -> Worker:
        """Create the recording worker.

        Args:
            name: Lease identifier.
            profile: Approved profile.

        Returns:
            Recording worker.

        """
        del name, profile
        return self.worker

    def attach(self, *, name: str, profile: EnvironmentProfile) -> Worker:
        """Recover the recording worker.

        Args:
            name: Lease identifier.
            profile: Unchanged policy.

        Returns:
            Recording worker.

        """
        return self.create(name=name, profile=profile)

    def destroy(self, *, name: str) -> None:
        """Destroy the recording worker.

        Args:
            name: Owned identifier.

        """
        del name
        self.worker.close()


@contextmanager
def rig(
    *,
    directory: Path,
    policy: ResourcePolicy | None = None,
) -> Generator[tuple[EnvironmentBroker, Driver]]:
    """Compose a real lease registry with a simulated optional backend.

    Args:
        directory: Isolated artifact and registry root.
        policy: Optional immutable grant policy for negative cases.

    Yields:
        Broker and recording provider.

    """
    profile: EnvironmentProfile = EnvironmentProfile(
        provider="fake",
        template="sealed",
        platform="linux",
        policy=policy
        or ResourcePolicy(
            packages="environment",
            expose_resources=True,
        ),
        district_shell=True,
    )
    driver: Driver = Driver()
    leases: EnvironmentLeases = EnvironmentLeases(
        store=LeaseStore(path=directory / "leases.db"),
        profiles={"sealed": profile},
        providers={"fake": driver},
    )
    wheel: Path = directory / "approved.whl"
    _ = wheel.write_text(data="verified artifact")
    broker: EnvironmentBroker = EnvironmentBroker(
        leases=leases,
        profiles={"sealed": profile},
        wheels={
            "approved": WheelArtifact(
                path=wheel,
                digest=sha256(data=wheel.read_bytes()).hexdigest(),
            ),
        },
        resources={"sealed": frozenset({8000})},
    )
    try:
        yield broker, driver
    finally:
        leases.close()


def call(
    *,
    broker: EnvironmentBroker,
    operation: str,
    arguments: JsonObject,
    owner: str = "alice",
) -> JsonObject:
    """Invoke through the actual agnostic pipeline interface.

    Args:
        broker: Test broker.
        operation: Fixed operation name.
        arguments: Data-only request.
        owner: Transport identity.

    Returns:
        Structured broker result.

    """
    return broker.execute(
        request=PipelineRequest(
            pipeline=operation,
            principal=owner,
            payload=arguments,
        ),
    )


def test_owned_run_install_resource_and_terminal(tmp_path: Path) -> None:
    """Preserve argv, offline artifact integrity and terminal cleanup.

    Args:
        tmp_path: Isolated registry and artifact root.

    """
    with rig(directory=tmp_path) as (broker, driver):
        profile: JsonObject = call(
            broker=broker,
            operation="profiles",
            arguments={},
        )
        check(condition="profiles" in profile, reason="catalog is available")
        lease: JsonObject = call(
            broker=broker,
            operation="create",
            arguments={"profile": "sealed"},
        )
        identifier: str = str(object=lease["id"])
        result: JsonObject = call(
            broker=broker,
            operation="run",
            arguments={
                "id": identifier,
                "argv": ["echo", "$(touch /host)"],
            },
        )
        expect(actual=result["stdout"], expected="echo|$(touch /host)")
        expect(actual=result["exit_code"], expected=7)
        installed: JsonObject = call(
            broker=broker,
            operation="install",
            arguments={
                "id": identifier,
                "packages": ["approved"],
            },
        )
        expect(actual=installed["stdout"], expected="verified artifact")
        resource: JsonObject = call(
            broker=broker,
            operation="resource",
            arguments={
                "id": identifier,
                "port": 8000,
                "method": "GET",
                "path": "/",
            },
        )
        expect(actual=resource["port"], expected=8000)
        with broker.terminal(owner="alice", identifier=identifier) as channel:
            live: JsonObject = call(
                broker=broker,
                operation="resource",
                arguments={
                    "id": identifier,
                    "port": 8000,
                    "method": "GET",
                    "path": "/live",
                },
            )
            expect(actual=live["path"], expected="/live")
            with (
                pytest.raises(
                    expected_exception=EnvironmentPolicyError,
                    match="already owns",
                ),
                broker.terminal(owner="alice", identifier=identifier),
            ):
                pytest.fail(reason="Second terminal must be refused")
            channel.write(data=b"exit\n")
        check(condition=driver.worker.closed, reason="disconnect destroys VM")
        driver.worker.channel.close.assert_called_once_with()


@pytest.mark.parametrize(
    ("operation", "arguments"),
    [
        ("create", {"profile": "sealed", "seconds": True}),
        ("create", {"profile": "sealed", "network": "internet"}),
        ("create", {"profile": 4}),
        ("run", {"argv": []}),
        ("run", {"argv": [4]}),
        ("run", {"argv": ["bad\x00"]}),
        ("run", {"argv": ["x"] * 257}),
        ("install", {"packages": ["unapproved"]}),
        ("install", {"packages": []}),
        ("install", {"packages": ["approved"], "system": "yes"}),
        ("resource", {"port": 22}),
        ("resource", {"port": True}),
        ("resource", {"port": 8000, "method": 1}),
        (
            "resource",
            {"port": 8000, "method": "GET", "path": "/", "body": "a" * 699053},
        ),
        ("unknown", {}),
    ],
)
def test_invalid_operations_fail_closed(
    tmp_path: Path,
    operation: str,
    arguments: JsonObject,
) -> None:
    """Deny malformed arguments and attempted policy/catalog bypasses.

    Args:
        tmp_path: Isolated registry root.
        operation: Operation under test.
        arguments: Malformed payload.

    """
    with rig(directory=tmp_path) as (broker, _):
        lease: JsonObject = call(
            broker=broker,
            operation="create",
            arguments={"profile": "sealed"},
        )
        payload: JsonObject = dict(arguments)
        if operation != "create":
            payload["id"] = lease["id"]
        with pytest.raises(expected_exception=EnvironmentPolicyError):
            _ = call(broker=broker, operation=operation, arguments=payload)


def test_owner_denial_registry_scope_and_destroy(tmp_path: Path) -> None:
    """Tool permissions and lease ownership are independent checks.

    Args:
        tmp_path: Isolated registry root.

    """
    with rig(directory=tmp_path) as (broker, _):
        registry: ToolRegistry[str] = ToolRegistry(
            authorize=lambda principal, scope: principal == scope,
        )
        broker.register(registry=registry)
        expect(actual=len(registry.descriptors()), expected=6)
        lease: JsonObject = call(
            broker=broker,
            operation="create",
            arguments={"profile": "sealed"},
        )
        with pytest.raises(expected_exception=EnvironmentPolicyError):
            _ = call(
                broker=broker,
                operation="destroy",
                owner="bob",
                arguments={"id": lease["id"]},
            )
        deleted: JsonObject = call(
            broker=broker,
            operation="destroy",
            arguments={"id": lease["id"]},
        )
        expect(actual=deleted["state"], expected="destroyed")


@pytest.mark.parametrize("symlink", [False, True])
def test_artifact_tampering_is_rejected(
    tmp_path: Path,
    *,
    symlink: bool,
) -> None:
    """Never pass an altered catalog artifact to the worker.

    Args:
        tmp_path: Isolated artifact root.
        symlink: Whether to replace the source with a symbolic link.

    """
    path: Path = tmp_path / "artifact.whl"
    _ = path.write_bytes(data=b"tampered")
    if symlink:
        alias: Path = tmp_path / "alias.whl"
        alias.symlink_to(target=path)
        path = alias
    with pytest.raises(expected_exception=EnvironmentPolicyError):
        snapshot(
            artifact=WheelArtifact(path=path, digest="0" * 64),
            destination=tmp_path / "snapshot.whl",
        )


@pytest.mark.parametrize(
    ("policy", "operation", "payload"),
    [
        (ResourcePolicy(), "install", {"packages": ["approved"]}),
        (
            ResourcePolicy(packages="environment"),
            "install",
            {"packages": ["approved"], "system": True},
        ),
        (
            ResourcePolicy(),
            "resource",
            {"port": 8000, "method": "GET", "path": "/"},
        ),
    ],
)
def test_broker_enforces_grants_before_optional_backend_calls(
    tmp_path: Path,
    policy: ResourcePolicy,
    operation: str,
    payload: JsonObject,
) -> None:
    """Deny absent grants even when an optional backend would accept them.

    Args:
        tmp_path: Isolated registry and wheel catalog.
        policy: Approved policy without the requested grant.
        operation: Attempted optional guest operation.
        payload: Otherwise valid operation data.

    """
    with rig(directory=tmp_path, policy=policy) as (broker, _):
        created: JsonObject = call(
            broker=broker,
            operation="create",
            arguments={"profile": "sealed"},
        )
        with pytest.raises(
            expected_exception=EnvironmentPolicyError,
            match="not granted",
        ):
            _ = call(
                broker=broker,
                operation=operation,
                arguments={"id": created["id"], **payload},
            )
