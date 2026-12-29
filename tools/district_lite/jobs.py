# Copyright (c) 2026 Project contributors.
"""Detached jobs for the dependency-free District lite shell.

A job is one argv command run in the background inside the lite
environment. Everything about it lives in its own directory below
``<root>/.district/jobs/<id>/``:

``argv.json``
    The command, working directory and optional timeout.
``output.log``
    Interleaved stdout and stderr, appended live.
``exit.json``
    Written atomically once when the command ends.
``runner.pid`` / ``child.pid``
    The detached runner and the command's process group.

Because state is plain files, a supervisor that shares the directory can
follow a job by reading it, and can find every job again after it
restarts. Standard library only.
"""

from __future__ import annotations

from dataclasses import dataclass
from json import dumps, loads
from os import environ, getpgid, kill, killpg
from pathlib import Path
from re import fullmatch
from signal import SIGKILL, SIGTERM
from subprocess import DEVNULL, STDOUT, Popen, TimeoutExpired
from sys import argv, executable, modules, stdout
from time import monotonic, sleep, time
from typing import TYPE_CHECKING, Final, final

if TYPE_CHECKING:
    from collections.abc import Sequence
type JsonValue = (
    str | int | float | bool | None | list[JsonValue] | dict[str, JsonValue]
)


@final
class Constants:
    """Fixed values of the job runner.

    Attributes:
        jobs_dir: Path of the job tree below the root.
        id_pattern: Shape of an accepted job identifier.
        timeout_code: Exit status recorded when the time limit passes.
        missing_code: Exit status recorded when the command is not found.
        kill_grace: Seconds between SIGTERM and SIGKILL.
        poll: Seconds between liveness checks.
        artifacts_dir: Relative path of each job's result directory.
        directory_mode: Permission bits of job directories.
        file_mode: Permission bits of job files.
        log_limit: Default most bytes one ``job log`` call returns.

    """

    log_limit: Final[int] = 65536
    jobs_dir: Final[Path] = Path(".district") / "jobs"
    id_pattern: Final[str] = r"[A-Za-z0-9_-]{1,64}"
    timeout_code: Final[int] = 124
    missing_code: Final[int] = 127
    kill_grace: Final[float] = 3.0
    poll: Final[float] = 0.05
    artifacts_dir: Final[Path] = Path("artifacts")
    directory_mode: Final[int] = 0o755
    file_mode: Final[int] = 0o644


def job_directory(*, root: Path, job_id: str) -> Path:
    """Locate one job's directory.

    Args:
        root: Workspace root.
        job_id: Job identifier.

    Returns:
        ``<root>/.district/jobs/<job_id>``.

    Raises:
        ValueError: When the identifier is not a safe single path segment.

    """
    if fullmatch(pattern=Constants.id_pattern, string=job_id) is None:
        msg: str = "job id must match [A-Za-z0-9_-]{1,64}"
        raise ValueError(msg)
    return root / Constants.jobs_dir / job_id


@dataclass(frozen=True, slots=True, kw_only=True)
class JobSpec:
    """What one job runs.

    Attributes:
        argv: Command and arguments, executed without a shell.
        cwd: Working directory relative to the workspace root.
        timeout: Seconds the command may run; ``0`` for no limit.

    """

    argv: Sequence[str]
    cwd: str = ""
    timeout: float = 0.0


def start(
    *,
    root: Path,
    job_id: str,
    spec: JobSpec,
    runner: Sequence[str],
) -> dict[str, JsonValue]:
    """Create a job and launch its detached runner.

    Args:
        root: Workspace root.
        job_id: Identifier; must not exist yet.
        spec: The command, working directory and time limit.
        runner: Command that re-enters this module as ``job run`` (the
            caller knows how the program was launched).

    Returns:
        The job id and the runner's process id.

    Raises:
        ValueError: When the command is empty, the working directory
            escapes ``root`` or the job already exists.

    """
    directory: Path = job_directory(root=root, job_id=job_id)
    working: Path = (root / spec.cwd).resolve()
    if not spec.argv:
        msg: str = "a command is required"
        raise ValueError(msg)
    if not working.is_relative_to(root.resolve()):
        msg = "cwd escapes the workspace"
        raise ValueError(msg)
    try:
        directory.mkdir(
            mode=Constants.directory_mode,
            parents=True,
            exist_ok=False,
        )
    except FileExistsError as error:
        msg = f"job already exists: {job_id}"
        raise ValueError(msg) from error
    _write(
        path=directory / "argv.json",
        text=dumps(
            obj={
                "argv": list(spec.argv),
                "cwd": str(object=working),
                "timeout": spec.timeout,
            },
        ),
    )
    process: Popen[bytes] = Popen(
        args=[*runner, "--dir", str(object=directory)],
        stdin=DEVNULL,
        stdout=DEVNULL,
        stderr=DEVNULL,
        start_new_session=True,
    )
    _write(path=directory / "runner.pid", text=str(object=process.pid))
    return {"id": job_id, "runner": process.pid}


def run(*, directory: Path) -> int:
    """Execute a job's command and record how it ended.

    This is the detached runner: it owns the child, enforces the time
    limit and writes ``exit.json`` last.

    Args:
        directory: The job directory created by :func:`start`.

    Returns:
        The runner's own exit status, always ``0`` once recorded.

    """
    spec: JsonValue = loads(
        s=(directory / "argv.json").read_text(encoding="utf-8"),
    )
    if not isinstance(spec, dict):
        return 1
    raw: JsonValue = spec.get("argv")
    argv: list[str] = (
        [item for item in raw if isinstance(item, str)]
        if isinstance(raw, list)
        else []
    )
    limit: JsonValue = spec.get("timeout")
    seconds: float = (
        float(limit)
        if isinstance(limit, int | float) and not isinstance(limit, bool)
        else 0.0
    )
    code: int
    timed_out: bool = False
    artifacts: Path = directory / Constants.artifacts_dir
    artifacts.mkdir(parents=True, exist_ok=True)
    with (directory / "output.log").open(mode="ab") as log:
        try:
            child: Popen[bytes] = Popen(
                args=argv,
                cwd=str(object=spec.get("cwd")),
                env={
                    **environ,
                    "DISTRICT_JOB_ID": directory.name,
                    "DISTRICT_JOB_DIR": str(object=directory),
                    "DISTRICT_ARTIFACTS": str(object=artifacts),
                },
                stdin=DEVNULL,
                stdout=log,
                stderr=STDOUT,
                start_new_session=True,
            )
        except OSError as error:
            _ = log.write(f"district-lite: {error}\n".encode())
            code = Constants.missing_code
        else:
            _write(path=directory / "child.pid", text=str(object=child.pid))
            try:
                code = child.wait(timeout=seconds or None)
            except TimeoutExpired:
                timed_out = True
                code = Constants.timeout_code
                _signal(pid=child.pid, number=SIGTERM)
                try:
                    _ = child.wait(timeout=Constants.kill_grace)
                except TimeoutExpired:
                    _signal(pid=child.pid, number=SIGKILL)
                    _ = child.wait()
    _write(
        path=directory / "exit.json",
        text=dumps(
            obj={
                "code": code,
                "signal": -code if code < 0 else None,
                "timed_out": timed_out,
                "killed": (directory / "killed").exists(),
                "finished_at": time(),
            },
        ),
    )
    return 0


def stop(*, root: Path, job_id: str) -> dict[str, JsonValue]:
    """Terminate a running job's process group.

    Args:
        root: Workspace root.
        job_id: Job identifier.

    Returns:
        Whether a running command was signalled.

    """
    directory: Path = job_directory(root=root, job_id=job_id)
    pid: int | None = _pid(path=directory / "child.pid")
    if pid is None or (directory / "exit.json").exists():
        return {"id": job_id, "killed": False}
    _write(path=directory / "killed", text="1")
    _signal(pid=pid, number=SIGTERM)
    if not _await_exit(directory=directory):
        _signal(pid=pid, number=SIGKILL)
        _ = _await_exit(directory=directory)
    return {"id": job_id, "killed": True}


def status(*, root: Path, job_id: str) -> dict[str, JsonValue]:
    """Report where a job stands.

    Args:
        root: Workspace root.
        job_id: Job identifier.

    Returns:
        ``state`` is ``running``, ``exited``, ``lost`` (the runner died
        without recording an exit, e.g. the container restarted) or
        ``missing``; ``exited`` carries the recorded exit document.

    """
    directory: Path = job_directory(root=root, job_id=job_id)
    if not directory.is_dir():
        return {"id": job_id, "state": "missing"}
    exit_file: Path = directory / "exit.json"
    if exit_file.is_file():
        recorded: JsonValue = loads(s=exit_file.read_text(encoding="utf-8"))
        return {"id": job_id, "state": "exited", "exit": recorded}
    runner: int | None = _pid(path=directory / "runner.pid")
    alive: bool = runner is not None and _alive(pid=runner)
    return {"id": job_id, "state": "running" if alive else "lost"}


def read_log(
    *,
    root: Path,
    job_id: str,
    offset: int,
    limit: int,
) -> dict[str, JsonValue]:
    """Read a bounded slice of a job's output.

    Args:
        root: Workspace root.
        job_id: Job identifier.
        offset: First byte to return.
        limit: Most bytes to return.

    Returns:
        ``text`` (undecodable bytes replaced), ``offset`` and the
        ``next`` offset to resume from; empty when nothing exists yet.

    Raises:
        ValueError: When the offset or limit is negative.

    """
    if offset < 0 or limit < 0:
        msg: str = "offset and limit must not be negative"
        raise ValueError(msg)
    path: Path = job_directory(root=root, job_id=job_id) / "output.log"
    chunk: bytes = b""
    if path.is_file():
        with path.open(mode="rb") as handle:
            _ = handle.seek(offset)
            chunk = handle.read(min(limit, Constants.log_limit))
    return {
        "id": job_id,
        "offset": offset,
        "next": offset + len(chunk),
        "text": chunk.decode(encoding="utf-8", errors="replace"),
    }


def relaunch() -> tuple[str, ...]:
    """Work out how to re-enter this module as the detached runner.

    Returns:
        The command prefix that runs ``job run``: the package module
        when started with ``-m``, otherwise the program path (a script
        or a zipapp), which is ``sys.argv[0]`` because ``__file__`` of a
        zipapp points inside the archive.

    """
    main: object = modules.get("__main__")
    spec: object = getattr(main, "__spec__", None)
    name: object = getattr(spec, "name", None)
    if isinstance(name, str) and name != "__main__":
        return (executable, "-m", name.removesuffix(".__main__"), "job", "run")
    return (executable, argv[0], "job", "run")


def main(*, arguments: Sequence[str]) -> int:
    """Run a ``job`` subcommand and print its JSON result.

    Args:
        arguments: Arguments after ``job``: ``start``, ``stop``,
            ``status`` or the internal ``run``.

    Returns:
        ``0`` on success, ``2`` for a usage error.

    """
    command, *rest = arguments or ("",)
    options: dict[str, str] = _options(arguments=rest)
    root: Path = Path(options.get("root", ".")).resolve()
    try:
        if command == "run":
            return run(directory=Path(options["dir"]))
        job_id: str = options["id"]
        result: dict[str, JsonValue]
        if command == "start":
            result = start(
                root=root,
                job_id=job_id,
                spec=JobSpec(
                    argv=_command(arguments=rest),
                    cwd=options.get("cwd", ""),
                    timeout=float(options.get("timeout", "0")),
                ),
                runner=relaunch(),
            )
        elif command == "stop":
            result = stop(root=root, job_id=job_id)
        elif command == "status":
            result = status(root=root, job_id=job_id)
        elif command == "log":
            result = read_log(
                root=root,
                job_id=job_id,
                offset=int(options.get("offset", "0")),
                limit=int(
                    options.get("limit", str(object=Constants.log_limit)),
                ),
            )
        else:
            return 2
    except (KeyError, ValueError, OSError):
        return 2
    _ = stdout.write(dumps(obj=result, sort_keys=True) + "\n")
    return 0


def _options(*, arguments: Sequence[str]) -> dict[str, str]:
    """Collect ``--name value`` pairs that precede a ``--`` separator.

    Args:
        arguments: Arguments after the subcommand.

    Returns:
        The named values, without leading dashes.

    """
    values: dict[str, str] = {}
    index: int = 0
    while index < len(arguments) and arguments[index] != "--":
        name: str = arguments[index]
        if name.startswith("--") and index + 1 < len(arguments):
            values[name.removeprefix("--")] = arguments[index + 1]
            index += 2
        else:
            index += 1
    return values


def _command(*, arguments: Sequence[str]) -> list[str]:
    """Return the command after the ``--`` separator.

    Args:
        arguments: Arguments after the subcommand.

    Returns:
        The argv, empty when no separator is present.

    """
    if "--" not in arguments:
        return []
    return list(arguments[list(arguments).index("--") + 1 :])


def _signal(*, pid: int, number: int) -> None:
    """Signal a process group, ignoring one that is already gone.

    Args:
        pid: Leader of the process group.
        number: Signal number.

    """
    try:
        killpg(getpgid(pid=pid), number)
    except (ProcessLookupError, PermissionError):
        return


def _await_exit(*, directory: Path) -> bool:
    """Wait for a job's exit record to appear.

    Args:
        directory: The job directory.

    Returns:
        ``True`` when ``exit.json`` appeared within the grace period.

    """
    deadline: float = monotonic() + Constants.kill_grace
    while monotonic() < deadline:
        if (directory / "exit.json").exists():
            return True
        sleep(Constants.poll)
    return (directory / "exit.json").exists()


def _alive(*, pid: int) -> bool:
    """Check whether a process exists.

    Args:
        pid: Process id.

    Returns:
        ``True`` when signal 0 can be delivered.

    """
    try:
        kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _pid(*, path: Path) -> int | None:
    """Read a pid file.

    Args:
        path: File holding a decimal pid.

    Returns:
        The pid, or ``None`` when missing or malformed.

    """
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def _write(*, path: Path, text: str) -> None:
    """Write a small file atomically.

    Args:
        path: Destination.
        text: Content.

    """
    temporary: Path = path.with_name(name=path.name + ".tmp")
    _ = temporary.write_text(data=text, encoding="utf-8")
    temporary.chmod(mode=Constants.file_mode)
    _ = temporary.replace(target=path)
