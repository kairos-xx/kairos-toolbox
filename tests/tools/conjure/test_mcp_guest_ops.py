"""Enforce package, shell and resource grants at the guest boundary."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest
from mcp_shipyard.environments import (
    EnvironmentCommandResult,
    EnvironmentPolicyError,
    EnvironmentProfile,
    ResourcePolicy,
)

from tests.tools.stationer.helpers import expect
from tools.conjure.mcp_guest_ops import GuestLayout, GuestOperations

if TYPE_CHECKING:
    from pathlib import Path


def test_guest_denied_grants(tmp_path: Path) -> None:
    """Deny optional capabilities before any guest command is executed.

    Args:
        tmp_path: Explicit artifact location.

    """
    execute: MagicMock = MagicMock()
    operations: GuestOperations = GuestOperations(
        execute=execute,
        stage=MagicMock(),
        profile=EnvironmentProfile(
            provider="test",
            template="base",
            platform="linux",
        ),
        layout=GuestLayout(
            workspace="/workspace",
            python="python3",
            shell_archive=tmp_path / "shell.pyz",
        ),
    )
    with pytest.raises(
        expected_exception=EnvironmentPolicyError,
        match="shell",
    ):
        operations.install_shell()
    with pytest.raises(
        expected_exception=EnvironmentPolicyError,
        match="Package",
    ):
        _ = operations.install_packages(wheels=(), system=False)
    with pytest.raises(
        expected_exception=EnvironmentPolicyError,
        match="Resource",
    ):
        _ = operations.request_resource(
            port=8080,
            method="GET",
            path="/",
            body=b"",
            content_type="text/plain",
        )
    expect(actual=execute.call_count, expected=0)


def test_guest_allowed_operations(tmp_path: Path) -> None:
    """Stage approved local artifacts and relay one bounded guest response.

    Args:
        tmp_path: Controlled artifact directory.

    """
    execute: MagicMock = MagicMock(
        return_value=EnvironmentCommandResult(
            exit_code=0,
            stdout='{"status":200}',
            stderr="",
        ),
    )
    stage: MagicMock = MagicMock()
    operations: GuestOperations = GuestOperations(
        execute=execute,
        stage=stage,
        profile=EnvironmentProfile(
            provider="test",
            template="base",
            platform="linux",
            district_shell=True,
            policy=ResourcePolicy(
                packages="environment",
                expose_resources=True,
            ),
        ),
        layout=GuestLayout(
            workspace="/workspace",
            python="python3",
            shell_archive=tmp_path / "shell.pyz",
        ),
    )
    operations.install_shell()
    wheel: Path = tmp_path / "example-1-py3-none-any.whl"
    _ = wheel.write_bytes(data=b"approved-test-wheel")
    expect(
        actual=operations.install_packages(
            wheels=(wheel,),
            system=False,
        ).exit_code,
        expected=0,
    )
    expect(actual=stage.call_count, expected=2)
    expect(
        actual=operations.request_resource(
            port=8080,
            method="GET",
            path="/",
            body=b"",
            content_type="text/plain",
        ),
        expected={"status": 200},
    )
    with pytest.raises(
        expected_exception=EnvironmentPolicyError,
        match="granted",
    ):
        _ = operations.install_packages(wheels=(wheel,), system=True)
    with pytest.raises(
        expected_exception=EnvironmentPolicyError,
        match="wheel",
    ):
        _ = operations.install_packages(wheels=(), system=False)


@pytest.mark.parametrize("response", ["[]", "invalid"])
def test_guest_resource_malformed(response: str) -> None:
    """Reject malformed guest relay replies instead of trusting their shape.

    Args:
        response: Invalid guest response payload.

    """
    operations: GuestOperations = GuestOperations(
        execute=MagicMock(
            return_value=EnvironmentCommandResult(
                exit_code=0,
                stdout=response,
                stderr="",
            ),
        ),
        stage=MagicMock(),
        profile=EnvironmentProfile(
            provider="test",
            template="base",
            platform="linux",
            policy=ResourcePolicy(expose_resources=True),
        ),
        layout=GuestLayout(workspace="/workspace", python="python3"),
    )
    with pytest.raises(
        expected_exception=EnvironmentPolicyError,
        match="invalid response",
    ):
        _ = operations.request_resource(
            port=8080,
            method="GET",
            path="/",
            body=b"",
            content_type="text/plain",
        )
