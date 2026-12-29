# Copyright (c) 2026 Project contributors.
"""Supervise the Docker containers that execute runs.

Cancelling a run marks it cancelled in the queue, but the worker thread
is blocked inside ``docker run`` until the container exits. The
supervisor closes that gap by force-removing the run's containers, and
it counts live containers for telemetry. Containers are found by name
prefix because the full name carries a fencing token that changes when a
run is cancelled.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final, final

from tools.conjure.job_worker import Constants as WorkerConstants

if TYPE_CHECKING:
    from mcp_shipyard.hosting.settings import HostingSettings
    from tools.conjure.job_worker import ExecResult, Executor


@final
class Constants:
    """Fixed values of container supervision.

    Attributes:
        query_timeout: Seconds allowed for listing containers.
        remove_timeout: Seconds allowed for removing containers.

    """

    query_timeout: Final[float] = 5.0
    remove_timeout: Final[float] = 30.0


@final
class Supervisor:
    """List and kill the containers of runs."""

    def __init__(
        self,
        *,
        executor: Executor,
        settings: HostingSettings,
    ) -> None:
        """Wire the supervisor.

        Args:
            executor: Runs Docker commands.
            settings: Resolved configuration naming the Docker CLI.

        """
        self._executor: Executor = executor
        self._docker: str = settings.docker_executable

    def containers(self: Supervisor) -> int:
        """Count the live job containers.

        Returns:
            How many containers carry the job name prefix; ``0`` when
            Docker cannot be queried.

        """
        return len(self._ids(prefix=WorkerConstants.container_prefix))

    def kill(self: Supervisor, *, run_id: str) -> int:
        """Force-remove every container of one run.

        Args:
            run_id: Run whose containers are removed.

        Returns:
            How many containers were removed; ``0`` when there were
            none or Docker cannot be reached.

        """
        identifiers: list[str] = self._ids(
            prefix=f"{WorkerConstants.container_prefix}{run_id}-",
        )
        if not identifiers:
            return 0
        removal: ExecResult = self._executor.run(
            argv=[self._docker, "rm", "--force", *identifiers],
            timeout=Constants.remove_timeout,
        )
        return len(identifiers) if removal.exit_code == 0 else 0

    def _ids(self: Supervisor, *, prefix: str) -> list[str]:
        """List container ids whose name starts with a prefix.

        Args:
            prefix: Container name prefix.

        Returns:
            The matching ids, running or stopped.

        """
        listing: ExecResult = self._executor.run(
            argv=[
                self._docker,
                "ps",
                "--all",
                "--quiet",
                "--filter",
                f"name=^{prefix}",
            ],
            timeout=Constants.query_timeout,
        )
        return listing.output.split() if listing.exit_code == 0 else []
