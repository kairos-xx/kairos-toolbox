# Copyright (c) 2026 MultiTunnel contributors.
"""Opt-in local Docker inventory without executing discovered workloads."""

from __future__ import annotations

from json import JSONDecodeError, loads
from typing import TYPE_CHECKING, Final, TypedDict, cast

if TYPE_CHECKING:
    from subprocess import CompletedProcess
from tools.charter.multitunnel.native import run_native


class Constants:
    """Read-only inventory limits.

    Attributes:
        max_output_bytes: Maximum accepted Docker output size.

    """

    max_output_bytes: Final[int] = 1_000_000


class ContainerInfo(TypedDict):
    """Sanitized Docker discovery entry.

    Attributes:
        name: Container name.
        image: Container image reference.
        ports: Docker-provided port mapping text.
        state: Current container state.

    """

    name: str
    image: str
    ports: str
    state: str


def discover_docker(*, timeout: float = 5.0) -> tuple[ContainerInfo, ...]:
    """Read running Docker containers using a bounded argv-only subprocess.

    Args:
        timeout: Maximum discovery execution duration.

    Returns:
        Read-only container inventory, or empty results when Docker is
        unavailable.

    """
    try:
        response: CompletedProcess[str] = run_native(
            args=("docker", "ps", "--format", "{{json .}}", "--no-trunc"),
            timeout=timeout,
        )
    except (OSError, TimeoutError):
        return ()
    if (
        response.returncode
        or len(response.stdout) > Constants.max_output_bytes
    ):
        return ()
    discovered: list[ContainerInfo] = []
    for line in response.stdout.splitlines():
        try:
            data: dict[str, str] = cast(
                typ="dict[str, str]",
                val=loads(s=line),
            )
            container: ContainerInfo = {
                "name": str(object=data.get("Names", ""))[:120],
                "image": str(object=data.get("Image", ""))[:200],
                "ports": str(object=data.get("Ports", ""))[:500],
                "state": str(object=data.get("State", ""))[:80],
            }
            discovered.append(container)
        except JSONDecodeError:
            continue
    return tuple(discovered)
