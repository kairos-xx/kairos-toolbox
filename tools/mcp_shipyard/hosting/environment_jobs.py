# Copyright (c) 2026 Project contributors.
"""Jobs: commands run inside a session environment.

A job is one argv command started through the District lite shell that
maire installed into the environment. The shell detaches it and keeps its
state as files under the workspace, so a job survives the request that
started it and the broker restarting, and any supervisor that reaches the
environment can read progress, output and the exit document.

Everything goes through the backend's ``run``, so this works the same for
a container, a VM or the local host.
"""

from __future__ import annotations

from dataclasses import dataclass
from json import JSONDecodeError, loads
from math import isfinite
from re import fullmatch
from secrets import token_hex
from typing import TYPE_CHECKING, Final, cast, final

from mcp_shipyard.hosting.client import ShellClient, require_client
from mcp_shipyard.hosting.environments import Constants as EnvironmentConstants
from mcp_shipyard.hosting.errors import (
    InvalidRequestError,
    NotFoundError,
    ServiceError,
)
from mcp_shipyard.hosting.models import json_array

if TYPE_CHECKING:
    from pathlib import Path

    from mcp_shipyard.hosting.backend import Backend
    from mcp_shipyard.hosting.environments import (
        EnvironmentManager,
        EnvironmentRecord,
    )
    from mcp_shipyard.hosting.models import JsonObject, JsonValue
    from mcp_shipyard.hosting.settings import HostingSettings
    from tools.conjure.job_security import Principal
    from tools.conjure.models import CommandResult


@final
class Constants:
    """Fixed values of environment jobs.

    Attributes:
        call_timeout: Longest one shell call may take, in seconds.
        usage_error: Exit status the shell uses for a bad request.
        result_name: Optional result document inside a job's artifacts.
        max_artifacts: Most artifact entries one listing returns.

    """

    call_timeout: Final[float] = 60.0
    usage_error: Final[int] = 2
    result_name: Final[str] = "result.json"
    max_artifacts: Final[int] = 1000


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class JobRequest:
    """A command to run inside an environment.

    Attributes:
        argv: Command and arguments; no shell is involved.
        job_id: Identifier to use; generated when omitted.
        cwd: Directory below the workspace to run in.
        timeout: Time limit in seconds; zero for none.

    """

    argv: tuple[str, ...]
    job_id: str | None = None
    cwd: str = ""
    timeout: float = 0.0


@final
class EnvironmentJobs:
    """Start, follow and stop commands inside environments."""

    def __init__(
        self,
        *,
        manager: EnvironmentManager,
        settings: HostingSettings,
        client: ShellClient | None = None,
    ) -> None:
        """Wire the gateway.

        Args:
            manager: Resolves and re-attaches environments.
            settings: Resolved configuration.
            client: Explicit optional job client integration.

        """
        self._manager: EnvironmentManager = manager
        self._settings: HostingSettings = settings
        self._client: ShellClient | None = client

    def start(
        self,
        *,
        principal: Principal,
        env_id: str,
        job: JobRequest,
    ) -> JsonObject:
        """Start a command in the background.

        Args:
            principal: Caller.
            env_id: Environment identifier.
            job: The command and how to run it.

        Returns:
            The shell's start document, including the job ``id``.

        Raises:
            InvalidRequestError: When the command or timeout is invalid.

        """
        if not job.argv:
            msg: str = "A job needs a command"
            raise InvalidRequestError(msg)
        if not isfinite(job.timeout) or job.timeout < 0:
            msg = "Job timeout must be finite and non-negative"
            raise InvalidRequestError(msg)
        identifier: str = job.job_id or token_hex(nbytes=6)
        return self._call(
            principal=principal,
            env_id=env_id,
            arguments=(
                "start",
                "--id",
                identifier,
                *(("--cwd", job.cwd) if job.cwd else ()),
                *(
                    ("--timeout", str(object=job.timeout))
                    if job.timeout
                    else ()
                ),
                "--",
                *job.argv,
            ),
        )

    def status(
        self,
        *,
        principal: Principal,
        env_id: str,
        job_id: str,
    ) -> JsonObject:
        """Report where a job stands.

        Args:
            principal: Caller.
            env_id: Environment identifier.
            job_id: Job identifier.

        Returns:
            ``state`` (``running``, ``exited``, ``lost`` or ``missing``)
            and, once finished, the exit document.

        """
        return self._call(
            principal=principal,
            env_id=env_id,
            arguments=("status", "--id", job_id),
        )

    def stop(
        self,
        *,
        principal: Principal,
        env_id: str,
        job_id: str,
    ) -> JsonObject:
        """Kill a running job and everything it started.

        Args:
            principal: Caller.
            env_id: Environment identifier.
            job_id: Job identifier.

        Returns:
            Whether a running command was signalled.

        """
        return self._call(
            principal=principal,
            env_id=env_id,
            arguments=("stop", "--id", job_id),
        )

    def log(
        self,
        *,
        principal: Principal,
        env_id: str,
        job_id: str,
        offset: int = 0,
        limit: int | None = None,
    ) -> JsonObject:
        """Read a slice of a job's combined output.

        Args:
            principal: Caller.
            env_id: Environment identifier.
            job_id: Job identifier.
            offset: First byte to read.
            limit: Most bytes to read; capped by configuration.

        Returns:
            ``text`` and the ``next`` offset to resume from.

        """
        ceiling: int = self._settings.environment_log_bytes
        return self._call(
            principal=principal,
            env_id=env_id,
            arguments=(
                "log",
                "--id",
                job_id,
                "--offset",
                str(object=max(offset, 0)),
                "--limit",
                str(object=min(limit or ceiling, ceiling)),
            ),
        )

    def result(
        self,
        *,
        principal: Principal,
        env_id: str,
        job_id: str,
    ) -> JsonObject:
        """Report a job's state together with its optional result document.

        A job publishes a result by writing ``result.json`` into
        ``$DISTRICT_ARTIFACTS``.

        Args:
            principal: Caller.
            env_id: Environment identifier.
            job_id: Job identifier.

        Returns:
            The status document plus ``result`` (the parsed document or
            ``None``) and, when it could not be read, ``result_error``.

        """
        document: JsonObject = self.status(
            principal=principal,
            env_id=env_id,
            job_id=job_id,
        )
        path: Path = (
            self._artifacts_dir(
                principal=principal,
                env_id=env_id,
                job_id=job_id,
            )
            / Constants.result_name
        )
        if (
            path.is_symlink()
            or not path.is_file()
            or path.stat().st_size > self._settings.environment_log_bytes
        ):
            return {**document, "result": None}
        try:
            parsed: JsonValue = cast(
                typ="JsonValue",
                val=loads(s=path.read_text(encoding="utf-8")),
            )
        except (OSError, ValueError) as error:
            return {
                **document,
                "result": None,
                "result_error": f"Unreadable result: {error}",
            }
        return {**document, "result": parsed}

    def artifacts(
        self,
        *,
        principal: Principal,
        env_id: str,
        job_id: str,
    ) -> JsonObject:
        """List the files a job left in its artifacts directory.

        Symbolic links are skipped: the job controls the workspace and a
        link must never lead the host outside it.

        Args:
            principal: Caller.
            env_id: Environment identifier.
            job_id: Job identifier.

        Returns:
            ``artifacts`` (``path`` and ``size`` per file, sorted) and
            ``truncated`` when the listing hit the entry ceiling.

        """
        root: Path = self._artifacts_dir(
            principal=principal,
            env_id=env_id,
            job_id=job_id,
        )
        entries: list[JsonValue] = []
        truncated: bool = False
        if root.is_dir():
            for item in sorted(root.rglob(pattern="*")):
                if item.is_symlink() or not item.is_file():
                    continue
                if len(entries) >= Constants.max_artifacts:
                    truncated = True
                    break
                entries.append(
                    {
                        "path": item.relative_to(root).as_posix(),
                        "size": item.stat().st_size,
                    },
                )
        return {"artifacts": json_array(items=entries), "truncated": truncated}

    def artifact_path(
        self,
        *,
        principal: Principal,
        env_id: str,
        job_id: str,
        relative: str,
    ) -> Path:
        """Resolve one artifact to a host file, refusing escapes.

        Args:
            principal: Caller.
            env_id: Environment identifier.
            job_id: Job identifier.
            relative: Path below the job's artifacts directory.

        Returns:
            The existing regular file.

        Raises:
            InvalidRequestError: When the path is empty, absolute or
                climbs out with ``..``.
            NotFoundError: When no such regular file exists, or it is or
                lies behind a symbolic link leaving the directory.

        """
        root: Path = self._artifacts_dir(
            principal=principal,
            env_id=env_id,
            job_id=job_id,
        ).resolve()
        if (
            not relative
            or relative.startswith("/")
            or ".." in relative.split(sep="/")
        ):
            msg: str = f"Invalid artifact path: {relative}"
            raise InvalidRequestError(msg)
        candidate: Path = root / relative
        if (
            candidate.is_symlink()
            or not candidate.resolve().is_relative_to(root)
            or not candidate.is_file()
        ):
            msg = f"No such artifact: {relative}"
            raise NotFoundError(msg)
        return candidate

    def _artifacts_dir(
        self,
        *,
        principal: Principal,
        env_id: str,
        job_id: str,
    ) -> Path:
        """Locate a job's artifacts directory on the host.

        Args:
            principal: Caller; the environment must be theirs.
            env_id: Environment identifier.
            job_id: Job identifier.

        Returns:
            ``<workspace>/.district/jobs/<job>/artifacts``.

        Raises:
            InvalidRequestError: When the job identifier is malformed.

        """
        record: EnvironmentRecord = self._manager.get(
            principal=principal,
            env_id=env_id,
        )
        if (
            fullmatch(
                pattern=require_client(client=self._client).id_pattern,
                string=job_id,
            )
            is None
        ):
            msg: str = f"Invalid job id: {job_id}"
            raise InvalidRequestError(msg)
        return (
            self._manager.workspace(record=record)
            / require_client(client=self._client).jobs_dir
            / job_id
            / require_client(client=self._client).artifacts_dir
        )

    def _call(
        self,
        *,
        principal: Principal,
        env_id: str,
        arguments: tuple[str, ...],
    ) -> JsonObject:
        """Run one ``job`` subcommand and decode its JSON answer.

        Args:
            principal: Caller.
            env_id: Environment identifier.
            arguments: Arguments after ``job``, without ``--root``.

        Returns:
            The decoded document.

        Raises:
            InvalidRequestError: When the shell rejects the request.
            ServiceError: When the shell fails or answers badly.

        """
        record: EnvironmentRecord = self._manager.get(
            principal=principal,
            env_id=env_id,
        )
        backend: Backend = self._manager.backend(
            principal=principal,
            env_id=env_id,
        )
        mount: str = self._manager.mount(record=record)
        command, *rest = arguments
        result: CommandResult = backend.run(
            command=(
                f"{mount}/{EnvironmentConstants.state_dir}/bin/"
                f"{require_client(client=self._client).name}",
                "job",
                command,
                "--root",
                mount,
                *rest,
            ),
            timeout_seconds=Constants.call_timeout,
        )
        if result.return_code == Constants.usage_error:
            msg: str = f"Rejected by the environment shell: {command}"
            raise InvalidRequestError(msg)
        if result.return_code != 0:
            msg = f"Environment shell failed: {result.stderr.strip()}"
            raise ServiceError(msg)
        try:
            decoded: JsonValue = loads(s=result.stdout)
        except JSONDecodeError as error:
            msg = f"Environment shell answered badly: {error}"
            raise ServiceError(msg) from error
        if not isinstance(decoded, dict):
            msg = "Environment shell must answer with a JSON object"
            raise ServiceError(msg)
        return decoded
