# Copyright (c) 2026 Project contributors.
"""The execution-backend contract of session environments.

An environment never talks to Docker, a VM or the host directly. It talks
to a :class:`Backend`, the surface every conjure runner already shares
(``start``/``run``/``upload``/``download``/``close``), so the same manager
works over any of them. :class:`DockerBackends` is the Docker binding:
containers carry a deterministic name, which makes re-attaching after a
broker restart a lookup rather than a stored identifier.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from re import fullmatch
from typing import TYPE_CHECKING, Final, Protocol, final

from tools.conjure.config import DockerConfig
from tools.conjure.docker import DockerRunner
from tools.conjure.errors import QemuRunnerError
from tools.conjure.job_sandbox import Constants as SandboxConstants
from tools.conjure.job_sandbox import SandboxError

if TYPE_CHECKING:
    from mcp_shipyard.hosting.settings import HostingSettings
    from tools.conjure.models import CommandResult


@final
class Constants:
    """Fixed values of the backend layer.

    Attributes:
        no_network: Network value that denies all connectivity.
        keepalive: Command that keeps an environment container alive.
        label: Container label naming the owning environment.

    """

    no_network: Final[str] = "none"
    keepalive: Final[tuple[str, ...]] = ("tail", "-f", "/dev/null")
    label: Final[str] = "mcp.environment"


@dataclass(frozen=True, slots=True, kw_only=True)
class BackendRequest:
    """Describe the environment a backend must provide.

    Attributes:
        name: Deterministic backend name (container name).
        workspace: Host directory that persists across recreation.
        network: ``none`` or a user-defined network name.
        cpus: CPU share.
        memory_mb: Memory in MiB.
        pids: Process ceiling.

    """

    name: str
    workspace: Path
    network: str = Constants.no_network
    cpus: float = 1.0
    memory_mb: int = 512
    pids: int = 128


class Backend(Protocol):
    """The runner surface an environment consumes."""

    @property
    def is_running(self) -> bool:
        """Return whether the backend is active.

        Returns:
            ``True`` while commands can be run.

        """
        ...

    def start(self) -> None:
        """Create or attach the backend and make it ready."""
        ...

    def run(
        self,
        *,
        command: tuple[str, ...],
        check: bool = False,
        timeout_seconds: float | None = None,
    ) -> CommandResult:
        """Run a command inside the backend.

        Args:
            command: Executable and arguments.
            check: Raise when the command fails.
            timeout_seconds: Optional time limit.

        Returns:
            The captured result.

        """
        ...

    def upload(
        self,
        *,
        source: Path,
        destination: str,
        recursive: bool | None = None,
    ) -> None:
        """Copy a host path in.

        Args:
            source: Host path.
            destination: Path inside the backend.
            recursive: Whether to copy directories.

        """
        ...

    def download(
        self,
        *,
        source: str,
        destination: Path,
        recursive: bool = False,
    ) -> None:
        """Copy a backend path out.

        Args:
            source: Path inside the backend.
            destination: Host path.
            recursive: Whether to copy directories.

        """
        ...

    def close(self) -> None:
        """Release the backend handle."""
        ...


class BackendFactory(Protocol):
    """Create, find and remove the backends of environments."""

    def attach(self, *, request: BackendRequest) -> Backend | None:
        """Re-attach to a live backend of the request.

        Args:
            request: The environment being resumed.

        Returns:
            The started backend, or ``None`` when none exists.

        """
        ...

    def create(self, *, request: BackendRequest) -> Backend:
        """Create and start a fresh backend.

        Args:
            request: The environment to provide.

        Returns:
            The started backend.

        """
        ...

    def mount(self, *, request: BackendRequest) -> str:
        """Name where the workspace appears inside the backend.

        Args:
            request: The environment.

        Returns:
            The absolute backend path of ``request.workspace``.

        """
        ...

    def destroy(self, *, request: BackendRequest) -> None:
        """Remove a backend; the host workspace is left alone.

        Args:
            request: The environment being removed.

        """
        ...


@final
class DockerBackends:
    """Provide environments as hardened, long-lived Docker containers."""

    def __init__(self, *, settings: HostingSettings) -> None:
        """Bind the factory to the service configuration.

        Args:
            settings: Resolved configuration naming image and Docker CLI.

        """
        self._settings: HostingSettings = settings

    @staticmethod
    def mount(*, request: BackendRequest) -> str:
        """Return the container path of the workspace volume.

        Args:
            request: The environment; unused, the mount is fixed.

        Returns:
            ``/workspace``.

        """
        del request
        return SandboxConstants.workspace

    def attach(self, *, request: BackendRequest) -> Backend | None:
        """Re-attach to the container named by the request.

        Args:
            request: The environment being resumed.

        Returns:
            A non-owning runner over the running container, or ``None``
            when no container of that name exists.

        """
        runner: DockerRunner = DockerRunner(
            config=self._config(request=request),
            container_id=request.name,
            owns_container=False,
        )
        try:
            runner.start()
        except QemuRunnerError:
            return None
        return runner

    def create(self, *, request: BackendRequest) -> Backend:
        """Create the container and start it.

        The runner does not own the container: closing it on broker
        shutdown must leave the environment running for re-attachment.

        Args:
            request: The environment to provide.

        Returns:
            The started runner.

        """
        runner: DockerRunner = DockerRunner(
            config=self._config(request=request),
            owns_container=False,
        )
        runner.start()
        return runner

    def destroy(self, *, request: BackendRequest) -> None:
        """Stop and remove the container; the workspace stays.

        Args:
            request: The environment being removed.

        """
        DockerRunner(
            config=self._config(request=request),
            container_id=request.name,
            owns_container=True,
        ).close()

    def _config(self, *, request: BackendRequest) -> DockerConfig:
        """Build the hardened container configuration.

        Args:
            request: The environment to provide.

        Returns:
            A configuration with the sandbox ceilings of conjure jobs.

        Raises:
            SandboxError: When the name, network or workspace is unsafe.

        """
        valid_network: bool = request.network == Constants.no_network or (
            fullmatch(
                pattern=SandboxConstants.name_pattern,
                string=request.network,
            )
            is not None
        )
        if (
            fullmatch(
                pattern=SandboxConstants.name_pattern,
                string=request.name,
            )
            is None
            or not valid_network
            or not request.workspace.is_absolute()
        ):
            msg: str = "Invalid environment request"
            raise SandboxError(msg)
        memory: str = f"{request.memory_mb}m"
        return DockerConfig(
            image=self._settings.environment_image,
            docker_executable=Path(self._settings.docker_executable),
            create_arguments=(
                "--name",
                request.name,
                "--label",
                f"{self._settings.environment_label}={request.name}",
                "--user",
                SandboxConstants.user,
                "--network",
                request.network,
                "--cap-drop",
                "ALL",
                "--security-opt",
                "no-new-privileges",
                "--read-only",
                "--tmpfs",
                f"{SandboxConstants.scratch}:rw,noexec,nosuid,"
                f"size={SandboxConstants.tmp_size}",
                "--cpus",
                str(object=request.cpus),
                "--memory",
                memory,
                "--memory-swap",
                memory,
                "--pids-limit",
                str(object=request.pids),
                "--volume",
                f"{request.workspace}:{SandboxConstants.workspace}:rw",
            ),
            command=Constants.keepalive,
            working_directory=SandboxConstants.workspace,
        )
