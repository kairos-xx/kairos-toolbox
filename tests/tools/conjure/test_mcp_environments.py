"""Verify disposable Docker profiles reject unsupported or unknown inputs."""

from __future__ import annotations

from importlib import import_module
from json import dumps
from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest
from mcp_shipyard.environments import (
    EnvironmentPolicyError,
    EnvironmentProfile,
    ResourcePolicy,
)
from mcp_shipyard.leases import fingerprint

from tests.tools.stationer.helpers import expect
from tools.conjure.docker import DockerRunner
from tools.conjure.mcp_environments import (
    DockerEnvironment,
    DockerEnvironmentProvider,
    validate_name,
)
from tools.conjure.models import CommandResult

if TYPE_CHECKING:
    from pathlib import Path
    from types import ModuleType


def test_docker_approved_templates() -> None:
    """Refuse unknown templates before invoking a container executable."""
    provider: DockerEnvironmentProvider = DockerEnvironmentProvider(
        templates={},
    )
    expect(actual=provider.capabilities.isolated, expected=True)
    expect(
        actual=provider.capabilities.supports_district_shell,
        expected=False,
    )
    with pytest.raises(
        expected_exception=EnvironmentPolicyError,
        match="registered",
    ):
        _ = provider.create(
            name="mcp-123456781234567812345678",
            profile=EnvironmentProfile(
                provider="docker",
                template="unknown",
                platform="linux",
            ),
        )


@pytest.mark.parametrize("name", ["../escape", "mcp-short", "other-123"])
def test_docker_worker_identifier(name: str) -> None:
    """Reject names outside the host-generated lease namespace.

    Args:
        name: Invalid worker identifier.

    """
    with pytest.raises(
        expected_exception=EnvironmentPolicyError,
        match="identifier",
    ):
        validate_name(name=name)


def test_docker_lifecycle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise guest operations and restore only an unchanged owned worker.

    Args:
        tmp_path: Operator-owned shell and wheel artifacts.
        monkeypatch: Controlled Docker process boundaries.

    """
    module: ModuleType = import_module(name="tools.conjure.mcp_environments")
    name: str = "mcp-123456781234567812345678"
    profile: EnvironmentProfile = EnvironmentProfile(
        provider="docker",
        template="base",
        platform="linux",
        district_shell=True,
        policy=ResourcePolicy(packages="environment", expose_resources=True),
    )
    image: str = "python@sha256:" + "a" * 64
    runner: MagicMock = MagicMock(spec=DockerRunner)
    runner.run.return_value = CommandResult(
        command=("python",),
        return_code=0,
        stdout='{"status":200}',
        stderr="",
    )
    monkeypatch.setattr(
        target=module,
        name="DockerRunner",
        value=MagicMock(return_value=runner),
    )
    channel: MagicMock = MagicMock()
    monkeypatch.setattr(
        target=module,
        name="ProcessTerminal",
        value=MagicMock(return_value=channel),
    )
    provider: DockerEnvironmentProvider = DockerEnvironmentProvider(
        templates={"base": image},
        shell_archive=tmp_path / "shell.pyz",
    )
    _ = (tmp_path / "shell.pyz").write_bytes(data=b"fixture")
    worker: DockerEnvironment = provider.create(name=name, profile=profile)
    expect(
        actual=worker.run(argv=("python", "-V"), timeout_seconds=5).exit_code,
        expected=0,
    )
    worker.install_shell()
    wheel: Path = tmp_path / "example.whl"
    _ = wheel.write_bytes(data=b"fixture")
    _ = worker.install_packages(wheels=(wheel,), system=False)
    expect(
        actual=worker.request_resource(
            port=8080,
            method="GET",
            path="/",
            body=b"",
            content_type="text/plain",
        ),
        expected={"status": 200},
    )
    expect(actual=worker.open_terminal(), expected=channel)
    worker.close()
    expect(actual=channel.close.call_count, expected=1)
    labels: str = dumps(
        obj={
            "mcp.shipyard.owner": name,
            "mcp.shipyard.profile": fingerprint(profile=profile),
        },
    )
    captured: MagicMock = MagicMock(
        return_value=CommandResult(
            command=("docker",),
            return_code=0,
            stdout=labels,
            stderr="",
        ),
    )
    monkeypatch.setattr(target=module, name="capture", value=captured)
    recovered: DockerEnvironment = provider.attach(name=name, profile=profile)
    recovered.close()
    provider.destroy(name=name)
    expect(actual=captured.call_count, expected=3)


@pytest.mark.parametrize(
    ("code", "output", "expected"),
    [
        (1, "No such container", "absent"),
        (1, "daemon failed", "inspection"),
        (0, "{}", "ownership"),
    ],
)
def test_docker_ownership_refusal(
    code: int,
    output: str,
    expected: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Distinguish missing workers from inspection and ownership failures.

    Args:
        code: Docker inspection exit status.
        output: Controlled inspection response.
        expected: Expected absence or stable refusal category.
        monkeypatch: Controlled Docker process boundary.

    """
    module: ModuleType = import_module(name="tools.conjure.mcp_environments")
    monkeypatch.setattr(
        target=module,
        name="capture",
        value=MagicMock(
            return_value=CommandResult(
                command=("docker",),
                return_code=code,
                stdout=output,
                stderr="",
            ),
        ),
    )
    provider: DockerEnvironmentProvider = DockerEnvironmentProvider(
        templates={},
    )
    if expected == "absent":
        provider.destroy(name="mcp-123456781234567812345678")
    else:
        with pytest.raises(
            expected_exception=(RuntimeError, EnvironmentPolicyError),
            match=r"ownership|unowned",
        ):
            provider.destroy(name="mcp-123456781234567812345678")
