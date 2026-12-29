# Copyright (c) 2026 Project contributors.
"""The Docker backend builds hardened containers; checked with a stand-in.

A small ``docker`` script answers the subcommands the runner issues and
logs every call, so the real ``DockerBackends`` and ``DockerRunner`` code
runs without a daemon and the exact container flags can be asserted.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Final, final

import pytest
from mcp_shipyard.hosting.backend import BackendRequest, DockerBackends

from mcp.external.exactus.settings import ServiceSettings
from tests.tools.stationer.helpers import check, expect
from tools.conjure.job_sandbox import SandboxError

if TYPE_CHECKING:
    from mcp_shipyard.hosting.backend import Backend


@final
class Constants:
    """Fixed values of the backend tests.

    Attributes:
        name: Container name used by the tests.

    """

    name: Final[str] = "exactus-env-abc"


def _docker(*, root: Path, failing: str = "") -> tuple[Path, Path]:
    """Create the stand-in ``docker`` script.

    Args:
        root: Directory to create it in.
        failing: Subcommand that exits with status 1, if any.

    Returns:
        The script and the log file it appends to.

    """
    log: Path = root / "docker.log"
    script: Path = root / "docker"
    _ = script.write_text(
        data=(
            "#!/bin/sh\n"
            f'echo "$@" >> {log}\n'
            f'[ "$1" = "{failing}" ] && exit 1\n'
            'case "$1" in\n'
            "  create) echo cid-123 ;;\n"
            "  inspect) echo true ;;\n"
            "esac\n"
            "exit 0\n"
        ),
        encoding="utf-8",
    )
    script.chmod(mode=0o755)
    return script, log


def _backends(*, script: Path) -> DockerBackends:
    """Build the backend factory over a docker script.

    Args:
        script: The stand-in docker executable.

    Returns:
        The factory.

    """
    return DockerBackends(
        settings=ServiceSettings(
            admin_key="k" * 24,
            docker_executable=str(object=script),
        ),
    )


def _request(
    *,
    network: str = "none",
    name: str = Constants.name,
) -> BackendRequest:
    """Describe an environment.

    Args:
        network: Docker network name or ``none``.
        name: Container name.

    Returns:
        The request.

    """
    return BackendRequest(
        name=name,
        workspace=Path("/srv/ws"),
        network=network,
        cpus=1.0,
        memory_mb=256,
        pids=64,
    )


def test_create_attach_and_destroy_use_hardened_containers(
    tmp_path: Path,
) -> None:
    """Containers are non-root, sealed, limited; attach and destroy work.

    Args:
        tmp_path: Per-test directory.

    """
    script, log = _docker(root=tmp_path)
    backends: DockerBackends = _backends(script=script)
    expect(actual=backends.mount(request=_request()), expected="/workspace")
    runner: Backend = backends.create(request=_request())
    runner.close()
    created: str = log.read_text(encoding="utf-8")
    for flag in (
        "--user 65534:65534",
        "--network none",
        "--cap-drop ALL",
        "no-new-privileges",
        "--read-only",
        "--memory 256m",
        "--pids-limit 64",
        "--volume /srv/ws:/workspace:rw",
    ):
        check(condition=flag in created, reason=f"missing {flag}: {created}")
    attached: Backend | None = backends.attach(request=_request())
    check(condition=attached is not None, reason="a running one must attach")
    backends.destroy(request=_request())
    check(
        condition="rm -f exactus-env-abc" in log.read_text(encoding="utf-8"),
        reason="destroy must remove the container",
    )


def test_attach_reports_a_missing_container(tmp_path: Path) -> None:
    """A container that cannot be inspected is not attachable.

    Args:
        tmp_path: Per-test directory.

    """
    script, _log = _docker(root=tmp_path, failing="inspect")
    expect(
        actual=_backends(script=script).attach(request=_request()),
        expected=None,
    )


def test_unsafe_requests_are_refused(tmp_path: Path) -> None:
    """Bad names, networks and relative workspaces never reach docker.

    Args:
        tmp_path: Per-test directory.

    """
    script, log = _docker(root=tmp_path)
    backends: DockerBackends = _backends(script=script)
    for request in (
        _request(name="bad name; rm -rf /"),
        _request(network="bridge --privileged"),
        BackendRequest(
            name=Constants.name,
            workspace=Path("relative"),
            network="none",
            cpus=1.0,
            memory_mb=256,
            pids=64,
        ),
    ):
        with pytest.raises(expected_exception=SandboxError):
            _ = backends.create(request=request)
    check(condition=not log.exists(), reason="docker must not have run")
