"""Verify backend-neutral policy enforcement and disposable ownership."""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final, final

import pytest
from mcp_shipyard.environments import (
    DisposableEnvironment,
    EnvironmentCommandResult,
    EnvironmentPipeline,
    EnvironmentPolicyError,
    EnvironmentProfile,
    ResourcePolicy,
    RuntimeCapabilities,
)
from mcp_shipyard.pipelines import PipelineRequest

from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from mcp_shipyard.models import JsonObject


@final
class Constants:
    """Define the policies the recording driver can genuinely simulate.

    Attributes:
        capabilities: Test-only isolation contract, not platform evidence.

    """

    capabilities: Final[RuntimeCapabilities] = RuntimeCapabilities(
        isolated=True,
        platforms=frozenset({"linux", "windows", "macos"}),
        network_modes=frozenset({"none"}),
        elevation_modes=frozenset({False}),
        package_modes=frozenset({"disabled"}),
        exposure_modes=frozenset({False}),
        supports_district_shell=True,
    )


@dataclass
class Worker:
    """Record lifecycle operations without starting a real guest.

    Attributes:
        calls: Ordered lifecycle evidence.
        fail: Whether execution fails.
        fail_close: Whether cleanup fails.

    """

    calls: list[str] = field(default_factory=list)
    fail: bool = False
    fail_close: bool = False

    def run(
        self,
        *,
        argv: tuple[str, ...],
        timeout_seconds: float,
    ) -> EnvironmentCommandResult:
        """Record a command and optionally fail it.

        Args:
            argv: Controlled guest argv.
            timeout_seconds: Required deadline.

        Returns:
            Guest command result.

        Raises:
            RuntimeError: When failure is injected.

        """
        self.calls.append("run")
        expect(actual=argv, expected=("python", "--version"))
        expect(actual=timeout_seconds, expected=300.0)
        if self.fail:
            msg: str = "execution failed"
            raise RuntimeError(msg)
        return EnvironmentCommandResult(exit_code=0, stdout="ok", stderr="")

    def install_shell(self) -> None:
        """Record optional scoped-shell installation."""
        self.calls.append("shell")

    def close(self) -> None:
        """Record cleanup and optionally fail it.

        Raises:
            RuntimeError: When cleanup failure is injected.

        """
        self.calls.append("close")
        if self.fail_close:
            msg: str = "cleanup failed"
            raise RuntimeError(msg)


@dataclass
class Provider:
    """Supply one recording worker.

    Attributes:
        worker: Disposable test worker.
        capabilities: Enforced test policy dimensions.

    """

    worker: Worker
    capabilities: RuntimeCapabilities = Constants.capabilities

    def create(
        self,
        *,
        name: str,
        profile: EnvironmentProfile,
    ) -> DisposableEnvironment:
        """Record a clone request after policy validation.

        Args:
            name: Host-generated disposable name.
            profile: Approved template and policy.

        Returns:
            Recording worker.

        """
        check(condition=name.startswith("mcp-"), reason="unsafe worker name")
        expect(actual=profile.template, expected="sealed-baseline")
        self.worker.calls.append("create")
        return self.worker


@pytest.mark.parametrize("platform", ["linux", "windows", "macos"])
def test_same_lifecycle_for_each_guest_contract(platform: str) -> None:
    """Each guest uses the same workflow; this is not native OS validation.

    Args:
        platform: Guest identifier passed through the driver contract.

    """
    worker: Worker = Worker()
    pipeline: EnvironmentPipeline[str] = EnvironmentPipeline(
        profiles={
            "sealed": EnvironmentProfile(
                provider="vm",
                template="sealed-baseline",
                platform=platform,
                district_shell=True,
            ),
        },
        providers={"vm": Provider(worker=worker)},
    )
    result: JsonObject = pipeline.execute(
        request=PipelineRequest(
            pipeline="sample",
            principal="owner",
            payload={"profile": "sealed", "argv": ["python", "--version"]},
        ),
    )
    expect(actual=result["exit_code"], expected=0)
    expect(actual=worker.calls, expected=["create", "shell", "run", "close"])


def test_unsupported_policy_never_creates_a_worker() -> None:
    """Unenforceable network grants fail before isolation is created."""
    worker: Worker = Worker()
    pipeline: EnvironmentPipeline[str] = EnvironmentPipeline(
        profiles={
            "open": EnvironmentProfile(
                provider="vm",
                template="sealed-baseline",
                platform="linux",
                policy=ResourcePolicy(network="internet"),
            ),
        },
        providers={"vm": Provider(worker=worker)},
    )
    with pytest.raises(expected_exception=EnvironmentPolicyError):
        _ = pipeline.execute(
            request=PipelineRequest(
                pipeline="sample",
                principal="owner",
                payload={"profile": "open", "argv": ["python", "--version"]},
            ),
        )
    expect(actual=worker.calls, expected=[])


def test_execution_and_cleanup_failures_both_survive() -> None:
    """Cleanup does not hide the primary execution failure."""
    worker: Worker = Worker(fail=True, fail_close=True)
    pipeline: EnvironmentPipeline[str] = EnvironmentPipeline(
        profiles={
            "sealed": EnvironmentProfile(
                provider="vm",
                template="sealed-baseline",
                platform="linux",
            ),
        },
        providers={"vm": Provider(worker=worker)},
    )
    with pytest.raises(expected_exception=ExceptionGroup) as captured:
        _ = pipeline.execute(
            request=PipelineRequest(
                pipeline="sample",
                principal="owner",
                payload={"profile": "sealed", "argv": ["python", "--version"]},
            ),
        )
    expect(actual=len(captured.value.exceptions), expected=2)
    expect(actual=worker.calls, expected=["create", "run", "close"])
