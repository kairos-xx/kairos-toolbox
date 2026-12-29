"""Run queued jobs: lease, sandbox, stream logs, collect artifacts, report.

The worker joins the job modules. It leases the best fitting job, checks the
image policy, runs the hardened container through an injected
:class:`Executor`, writes log lines under the job's fencing token, collects
the output only when the job succeeded, and always removes the container.
"""

from __future__ import annotations

from dataclasses import dataclass
from json import JSONDecodeError, loads
from re import fullmatch
from subprocess import DEVNULL, PIPE, STDOUT, Popen, TimeoutExpired
from typing import TYPE_CHECKING, Final, Protocol, final, override

from tools.conjure.job_artifacts import (
    ArtifactLimitError,
    copy_container_artifacts,
)
from tools.conjure.job_ops import NullTracer
from tools.conjure.job_sandbox import (
    SandboxError,
    SandboxLimits,
    build_run_command,
)
from tools.conjure.job_security import PolicyError, validate_image

if TYPE_CHECKING:
    from pathlib import Path

    from tools.conjure.job_json import JsonValue
    from tools.conjure.job_ops import Tracer
    from tools.conjure.job_store import Capacity, JobRecord, JobStore


@final
class Constants:
    """Fixed values of the worker.

    Attributes:
        timeout_exit: Exit status reported when a job exceeds its time limit.
        invalid_exit: Exit status reported for an unusable job description.
        docker_failure: Exit status Docker uses for its own errors.
        container_prefix: Prefix of every container name.
        max_log_bytes: Longest log line stored.
        mount_pattern: Pattern a payload's mount directory name must match.

    """

    timeout_exit: Final[int] = 124
    invalid_exit: Final[int] = 2
    docker_failure: Final[int] = 125
    container_prefix: Final[str] = "conjure-job-"
    max_log_bytes: Final[int] = 4096
    mount_pattern: Final[str] = r"[A-Za-z0-9_-]{1,64}"


@dataclass(frozen=True, slots=True, kw_only=True)
class ExecResult:
    """Outcome of running one command.

    Attributes:
        exit_code: Process exit status.
        infrastructure_failure: Whether the platform, not the job, failed.
        output: Combined standard output and error.

    """

    exit_code: int
    infrastructure_failure: bool
    output: str


class Executor(Protocol):
    """Runs a command line to completion."""

    def run(self, *, argv: list[str], timeout: float) -> ExecResult:
        """Run a command, killing it when the time limit passes.

        Args:
            argv: Command and arguments.
            timeout: Seconds allowed.

        Returns:
            The exit status and output.

        """
        ...


class SubprocessExecutor(Executor):
    """Executor that starts real processes without a shell."""

    @override
    def run(self, *, argv: list[str], timeout: float) -> ExecResult:
        """Run a command, killing it when the time limit passes.

        Args:
            argv: Command and arguments.
            timeout: Seconds allowed.

        Returns:
            The exit status and output. A timeout is the job's failure; a
            missing executable or a Docker error is an infrastructure
            failure.

        """
        try:
            process: Popen[str] = Popen(
                args=argv,
                stdin=DEVNULL,
                stdout=PIPE,
                stderr=STDOUT,
                text=True,
            )
        except OSError as error:
            return ExecResult(
                exit_code=Constants.docker_failure,
                infrastructure_failure=True,
                output=str(object=error),
            )
        try:
            output, _ = process.communicate(timeout=timeout)
        except TimeoutExpired:
            process.kill()
            output, _ = process.communicate()
            return ExecResult(
                exit_code=Constants.timeout_exit,
                infrastructure_failure=False,
                output=output or "",
            )
        return ExecResult(
            exit_code=process.returncode,
            infrastructure_failure=process.returncode
            == Constants.docker_failure,
            output=output or "",
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class WorkerSettings:
    """Configuration of one worker.

    Attributes:
        name: Worker identity recorded on leases.
        capacity: What the worker can host.
        docker_command: Docker executable and context arguments.
        artifacts_root: Directory under which each job's output is kept.
        lease_seconds: Lease length.
        run_timeout: Seconds a job may run.
        require_pinned: Whether images must be pinned to a digest.
        max_files: Artifact file-count quota.
        max_bytes: Artifact byte quota.
        uploads_root: Directory payload ``mount`` names resolve under;
            jobs carrying a mount need it configured.
        pids: Process-count ceiling of every job container.

    """

    name: str
    capacity: Capacity
    docker_command: tuple[str, ...]
    artifacts_root: Path
    lease_seconds: float = 60.0
    run_timeout: float = 600.0
    require_pinned: bool = True
    max_files: int = 100
    max_bytes: int = 104857600
    uploads_root: Path | None = None
    pids: int = 128


def run_next(
    *,
    store: JobStore,
    executor: Executor,
    settings: WorkerSettings,
    tracer: Tracer | None = None,
) -> str | None:
    """Lease and run one job.

    Args:
        store: Queue to take work from.
        executor: Runs Docker commands.
        settings: Worker configuration.
        tracer: Optional span factory.

    Returns:
        The id of the job that was processed, or ``None`` when idle.

    """
    job: JobRecord | None = store.lease(
        worker=settings.name,
        capacity=settings.capacity,
        ttl=settings.lease_seconds,
    )
    if job is None:
        return None
    with (tracer or NullTracer()).span(
        name="job.run",
        attributes={"job.id": job.id, "job.owner": job.owner},
    ):
        _process(store=store, executor=executor, settings=settings, job=job)
    return job.id


def _log(
    *,
    store: JobStore,
    settings: WorkerSettings,
    job: JobRecord,
    text: str,
) -> None:
    """Store output lines under the job's lease.

    Args:
        store: Queue holding the log.
        settings: Worker configuration.
        job: Leased job.
        text: Output to record, split into lines.

    """
    for line in text.splitlines():
        _ = store.append_log(
            job_id=job.id,
            worker=settings.name,
            fence=job.fence,
            text=line[: Constants.max_log_bytes],
        )


def _finish(
    *,
    store: JobStore,
    settings: WorkerSettings,
    job: JobRecord,
    exit_code: int,
    infrastructure_failure: bool,
) -> None:
    """Report a job's result.

    Args:
        store: Queue to report to.
        settings: Worker configuration.
        job: Leased job.
        exit_code: Final exit status.
        infrastructure_failure: Whether the platform failed.

    """
    _ = store.complete(
        job_id=job.id,
        worker=settings.name,
        fence=job.fence,
        exit_code=exit_code,
        infrastructure_failure=infrastructure_failure,
    )


def _parse_payload(*, payload: str) -> tuple[str, tuple[str, ...], str | None]:
    """Decode a stored job description.

    Args:
        payload: JSON text written at submission.

    Returns:
        The image, the command arguments and the optional workspace
        mount directory name.

    Raises:
        PolicyError: When the description is not an object holding an image
            and a list of text arguments, or the mount name is unsafe.

    """
    spec: JsonValue = loads(s=payload)
    image: JsonValue = spec.get("image") if isinstance(spec, dict) else None
    command: JsonValue = (
        spec.get("command") if isinstance(spec, dict) else None
    )
    mount: JsonValue = spec.get("mount") if isinstance(spec, dict) else None
    if not isinstance(image, str) or not isinstance(command, list):
        msg: str = "Job description must hold an image and a command"
        raise PolicyError(msg)
    arguments: tuple[str, ...] = tuple(
        a for a in command if isinstance(a, str)
    )
    if len(arguments) != len(command):
        msg = "Job command arguments must be text"
        raise PolicyError(msg)
    if mount is not None and (
        not isinstance(mount, str)
        or fullmatch(pattern=Constants.mount_pattern, string=mount) is None
    ):
        msg = "Job mount name must match the mount pattern"
        raise PolicyError(msg)
    return image, arguments, mount if isinstance(mount, str) else None


def _resolve_mount(
    *,
    mount: str | None,
    settings: WorkerSettings,
) -> str | None:
    """Resolve a payload mount name to its host directory.

    Args:
        mount: Mount directory name from the job description, if any.
        settings: Worker configuration holding the uploads root.

    Returns:
        The absolute host path the workspace mounts, or ``None`` when the
        job carries no mount.

    Raises:
        PolicyError: When a mount is requested but no uploads root is
            configured, or the resolved directory is missing.

    """
    if mount is None:
        return None
    if settings.uploads_root is None:
        msg: str = "Job mount needs a configured uploads root"
        raise PolicyError(msg)
    root: Path = settings.uploads_root.resolve()
    target: Path = root.joinpath(mount).resolve()
    if not target.is_relative_to(root) or not target.is_dir():
        msg = "Job mount directory is missing"
        raise PolicyError(msg)
    return str(object=target)


def _process(
    *,
    store: JobStore,
    executor: Executor,
    settings: WorkerSettings,
    job: JobRecord,
) -> None:
    """Run a leased job through the sandbox and report the result.

    Args:
        store: Queue holding the job.
        executor: Runs Docker commands.
        settings: Worker configuration.
        job: Leased job.

    """
    try:
        image, command, mount = _parse_payload(payload=job.payload)
        validate_image(image=image, required=settings.require_pinned)
        workspace: str | None = _resolve_mount(mount=mount, settings=settings)
        name: str = f"{Constants.container_prefix}{job.id}-{job.fence}"
        argv: list[str] = build_run_command(
            docker_command=settings.docker_command,
            name=name,
            image=image,
            command=command,
            limits=SandboxLimits(
                cpus=settings.capacity.cpus,
                memory_mb=settings.capacity.memory_mb,
                pids=settings.pids,
                mount=workspace,
                writable=workspace is not None,
            ),
        )
    except (JSONDecodeError, PolicyError, SandboxError) as error:
        _log(
            store=store,
            settings=settings,
            job=job,
            text=f"rejected: {error}",
        )
        _finish(
            store=store,
            settings=settings,
            job=job,
            exit_code=Constants.invalid_exit,
            infrastructure_failure=False,
        )
        return
    result: ExecResult = executor.run(argv=argv, timeout=settings.run_timeout)
    _log(store=store, settings=settings, job=job, text=result.output)
    exit_code: int = result.exit_code
    try:
        if exit_code == 0 and not result.infrastructure_failure:
            _ = copy_container_artifacts(
                docker_command=settings.docker_command,
                container_id=name,
                root=settings.artifacts_root / job.id,
                max_files=settings.max_files,
                max_bytes=settings.max_bytes,
            )
    except (ArtifactLimitError, RuntimeError) as error:
        _log(
            store=store,
            settings=settings,
            job=job,
            text=f"artifacts: {error}",
        )
        exit_code = Constants.invalid_exit
    finally:
        _ = executor.run(
            argv=[*settings.docker_command, "rm", "--force", name],
            timeout=settings.lease_seconds,
        )
    _finish(
        store=store,
        settings=settings,
        job=job,
        exit_code=exit_code,
        infrastructure_failure=result.infrastructure_failure,
    )
