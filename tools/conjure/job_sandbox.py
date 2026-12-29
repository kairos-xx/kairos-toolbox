"""Build the locked-down ``docker run`` command for an untrusted job.

The command drops every privilege a container does not need: it runs as an
unprivileged user, has no network, no capabilities and a read-only root, and
is bounded in CPU, memory, processes and scratch space.
"""

from __future__ import annotations

from dataclasses import dataclass
from re import fullmatch
from typing import Final, final


class SandboxError(ValueError):
    """Raised when a sandbox request is outside the permitted range."""


@final
class Constants:
    """Fixed values of the sandbox policy.

    Attributes:
        user: Unprivileged ``uid:gid`` the job runs as.
        workspace: Writable job directory inside the container.
        scratch: Container path of the scratch tmpfs.
        tmp_size: Size cap of the scratch tmpfs.
        name_pattern: Pattern a container name must match.
        max_cpus: Most CPUs one job may request.
        max_memory_mb: Most memory in MiB one job may request.
        max_pids: Most processes one job may request.

    """

    user: Final[str] = "65534:65534"
    workspace: Final[str] = "/workspace"
    scratch: Final[str] = "/" + "tmp"
    tmp_size: Final[str] = "64m"
    name_pattern: Final[str] = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}"
    max_cpus: Final[float] = 16.0
    max_memory_mb: Final[int] = 65536
    max_pids: Final[int] = 4096


@dataclass(frozen=True, slots=True, kw_only=True)
class SandboxLimits:
    """Resource ceiling and workspace mount for one job.

    Attributes:
        cpus: CPU share, greater than zero.
        memory_mb: Memory limit in MiB.
        pids: Process-count limit.
        mount: Host directory mounted at the workspace, if any.
        writable: Whether the workspace mount accepts writes.

    """

    cpus: float = 1.0
    memory_mb: int = 512
    pids: int = 128
    mount: str | None = None
    writable: bool = False

    def __post_init__(self) -> None:
        """Reject limits that are non-positive or above the policy.

        Raises:
            SandboxError: When a limit is outside its permitted range.

        """
        if not 0 < self.cpus <= Constants.max_cpus:
            msg: str = "CPU limit is outside the permitted range"
            raise SandboxError(msg)
        if not 0 < self.memory_mb <= Constants.max_memory_mb:
            msg = "Memory limit is outside the permitted range"
            raise SandboxError(msg)
        if not 0 < self.pids <= Constants.max_pids:
            msg = "Process limit is outside the permitted range"
            raise SandboxError(msg)


def build_run_command(
    *,
    docker_command: tuple[str, ...],
    name: str,
    image: str,
    command: tuple[str, ...],
    limits: SandboxLimits,
) -> list[str]:
    """Assemble the sandboxed ``docker run`` argument list.

    Args:
        docker_command: Docker executable and context arguments.
        name: Container name.
        image: Image reference to run.
        command: Command and arguments run inside the container.
        limits: CPU, memory and process ceilings, and the optional
            workspace mount.

    Returns:
        The full argument list, safe to pass without a shell.

    Raises:
        SandboxError: When the name is invalid or the image looks like an
            option.

    """
    if fullmatch(pattern=Constants.name_pattern, string=name) is None:
        msg: str = "Invalid container name"
        raise SandboxError(msg)
    if not image or image.startswith("-"):
        msg = "Invalid image reference"
        raise SandboxError(msg)
    arguments: list[str] = [
        *docker_command,
        "run",
        "--name",
        name,
        "--user",
        Constants.user,
        "--network",
        "none",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--read-only",
        "--tmpfs",
        f"{Constants.scratch}:rw,noexec,nosuid,size={Constants.tmp_size}",
        "--cpus",
        str(object=limits.cpus),
        "--memory",
        f"{limits.memory_mb}m",
        "--memory-swap",
        f"{limits.memory_mb}m",
        "--pids-limit",
        str(object=limits.pids),
        "--workdir",
        Constants.workspace,
    ]
    if limits.mount is not None:
        access: str = "rw" if limits.writable else "ro"
        arguments.extend(
            ["--volume", f"{limits.mount}:{Constants.workspace}:{access}"],
        )
    arguments.extend(["--", image, *command])
    return arguments
