"""Verify installer choices, bridge registration and fail-closed options."""

from __future__ import annotations

from sys import executable
from typing import TYPE_CHECKING

import pytest
from mcp_shipyard.client_targets import ClientTarget, Constants, target
from mcp_shipyard.installer import (
    Integration,
    main,
    validate_endpoint,
    validate_environment,
)

from tests.tools.stationer.helpers import expect

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize("platform", ["Darwin", "Windows", "Linux"])
def test_native_targets(tmp_path: Path, platform: str) -> None:
    """Resolve every supported native target independently of the host OS.

    Args:
        tmp_path: Explicit native client root.
        platform: Target platform under path resolution.

    """
    for name in Constants.names:
        chosen: ClientTarget = target(
            name=name,
            root=tmp_path,
            platform=platform,
        )
        expect(actual=chosen.path.is_relative_to(tmp_path), expected=True)
    with pytest.raises(expected_exception=ValueError, match="project"):
        _ = target(name="claude-desktop", root=tmp_path, project=True)
    with pytest.raises(expected_exception=ValueError, match="target"):
        _ = target(name="unknown", root=tmp_path)


def test_http_installation(tmp_path: Path) -> None:
    """Install and remove an HTTP bridge without storing its bearer secret.

    Args:
        tmp_path: Isolated native client root.

    """
    integration: Integration = Integration(name="example")
    options: list[str] = [
        "--targets",
        "cursor",
        "vscode",
        "--root",
        str(object=tmp_path),
    ]
    expect(
        actual=main(
            integration=integration,
            arguments=[
                *options,
                "--url",
                "http://127.0.0.1/mcp",
                "--token-env",
                "API_KEY",
            ],
        ),
        expected=0,
    )
    expect(
        actual=main(
            integration=integration,
            arguments=[*options, "--uninstall"],
        ),
        expected=0,
    )
    expect(
        actual=main(integration=integration, arguments=["--list-targets"]),
        expected=0,
    )


@pytest.mark.parametrize(
    "options",
    [
        [],
        ["--target", "invalid"],
        ["--target", "cursor"],
        ["--project", "--target", "claude-desktop"],
    ],
)
def test_invalid_installation(tmp_path: Path, options: list[str]) -> None:
    """Refuse incomplete native installation requests before file writes.

    Args:
        tmp_path: Isolated native root.
        options: Invalid target or missing launcher inputs.

    """
    with pytest.raises(expected_exception=SystemExit) as error:
        _ = main(
            integration=Integration(name="example"),
            arguments=["--root", str(object=tmp_path), *options],
        )
    expect(actual=error.value.code, expected=2)


def test_stdio_forwarding(tmp_path: Path) -> None:
    """Route standard separator arguments to the selected executable.

    Args:
        tmp_path: Isolated project root.

    """
    expect(
        actual=main(
            integration=Integration(name="example", command=(executable,)),
            arguments=[
                "--project",
                "--target",
                "cursor",
                "--root",
                str(object=tmp_path),
                "--",
                "-V",
            ],
        ),
        expected=0,
    )


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "http://example.com/mcp",
        "https://u:p@example.com",
        "https://example.com/?token=secret",
        "https://example.com/#x",
        "https://example.com/a\nb",
    ],
)
def test_endpoint_rejection(url: str) -> None:
    """Reject credentials and unsafe remote routing before networking.

    Args:
        url: Unsafe endpoint.

    """
    with pytest.raises(expected_exception=ValueError, match="HTTPS"):
        validate_endpoint(url=url)


@pytest.mark.parametrize("name", ["", "1KEY", "API-KEY", "KEY\n"])
def test_environment_rejection(name: str) -> None:
    """Reject malformed secret references without accessing environment data.

    Args:
        name: Invalid environment variable identifier.

    """
    with pytest.raises(expected_exception=ValueError, match="variable"):
        validate_environment(name=name)
