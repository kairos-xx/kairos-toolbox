"""Run orchestration: upload, queue, inspect and cancel application runs.

Each submission extracts the uploaded project archive into a per-run
workspace under the uploads root, then queues one conjure job whose
payload names the image, the application command and the workspace mount the
worker attaches read-write at ``/workspace``.
"""

from __future__ import annotations

from json import dumps, loads
from shutil import rmtree
from typing import TYPE_CHECKING, Final, final
from urllib.parse import quote
from uuid import uuid4

from mcp_shipyard.hosting.archive import extract_archive
from mcp_shipyard.hosting.errors import (
    ForbiddenError,
    InvalidRequestError,
    NotFoundError,
)
from mcp_shipyard.hosting.models import JsonObject, JsonValue, RunView
from tools.conjure.job_store import Capacity, JobSpec

if TYPE_CHECKING:
    from pathlib import Path

    from mcp_shipyard.hosting.application import Progress as RunActivity
    from mcp_shipyard.hosting.application import RunApplication
    from mcp_shipyard.hosting.models import Submission
    from mcp_shipyard.hosting.settings import HostingSettings
    from mcp_shipyard.hosting.supervisor import Supervisor
    from tools.conjure.job_security import Principal
    from tools.conjure.job_store import JobRecord, JobStore


@final
class Constants:
    """Fixed values of the run service.

    Attributes:
        terminal: Queue statuses a run never leaves again.
        list_limit: Most runs one list call returns.
        scan_limit: Newest jobs scanned before the owner filter.
        log_limit: Most log lines one read returns by default.

    """

    terminal: Final[frozenset[str]] = frozenset(
        {"succeeded", "failed", "cancelled"},
    )
    list_limit: Final[int] = 100
    scan_limit: Final[int] = 5000
    log_limit: Final[int] = 200


@final
class RunService:
    """Submit, inspect and control application runs for their owners."""

    def __init__(
        self,
        *,
        store: JobStore,
        settings: HostingSettings,
        supervisor: Supervisor,
        application: RunApplication,
    ) -> None:
        """Wire the service to its queue and configuration.

        Args:
            store: Durable job queue.
            settings: Resolved service configuration.
            supervisor: Kills the containers of cancelled runs.
            application: Injected command, progress and report implementation.

        """
        self.application: RunApplication = application
        self._store: JobStore = store
        self._settings: HostingSettings = settings
        self._supervisor: Supervisor = supervisor

    @staticmethod
    def view(*, job: JobRecord) -> RunView:
        """Build the public view of one job.

        Args:
            job: Job record.

        Returns:
            The serializable run view.

        """
        return RunView(
            run_id=job.id,
            owner=job.owner,
            status=job.status,
            priority=job.priority,
            attempts=job.attempts,
            exit_code=job.exit_code,
            command=_command_of(payload=job.payload),
        )

    @staticmethod
    def urls(*, run_id: str) -> JsonObject:
        """Build a run's follow URLs.

        Args:
            run_id: Job identifier.

        Returns:
            Relative URLs of the run's surfaces.

        """
        return {
            "status": f"/v1/runs/{run_id}",
            "result": f"/v1/runs/{run_id}/result",
            "progress": f"/v1/runs/{run_id}/progress",
            "logs": f"/v1/runs/{run_id}/logs",
            "reports": f"/v1/runs/{run_id}/reports",
            "archive": f"/v1/runs/{run_id}/reports.zip",
            "ws": f"/v1/runs/{run_id}/ws",
        }

    def submit(
        self,
        *,
        principal: Principal,
        submission: Submission,
    ) -> JobRecord:
        """Queue one uploaded project as an application run.

        Args:
            principal: Authenticated tenant.
            submission: Archive bytes and run options.

        Returns:
            The queued job.

        Raises:
            ForbiddenError: When the principal may not submit.
            InvalidRequestError: When options contradict each other, the
                archive exceeds quotas or the extraction fails.

        """
        if not principal.permits(scope="submit"):
            msg: str = "Missing the submit scope"
            raise ForbiddenError(msg)
        if submission.pipeline and submission.tools:
            msg = "Choose either a pipeline or tools, not both"
            raise InvalidRequestError(msg)
        if len(submission.data) > self._settings.upload_max_bytes:
            msg = (
                "Upload exceeds the "
                f"{self._settings.upload_max_bytes} byte limit"
            )
            raise InvalidRequestError(msg)
        mount: str = uuid4().hex
        workspace: Path = self._settings.uploads_root / mount
        _ = extract_archive(
            data=submission.data,
            destination=workspace,
            max_files=self._settings.upload_max_files,
            max_bytes=self._settings.upload_max_bytes,
        )
        command: tuple[str, ...] = self.application.command(
            submission=submission,
        )
        payload: str = dumps(
            obj={
                "image": self._settings.image_name,
                "command": list(command),
                "mount": mount,
            },
        )
        job: JobRecord = self._store.submit(
            spec=JobSpec(
                owner=principal.name,
                payload=payload,
                capacity=Capacity(
                    cpus=self._settings.cpus,
                    memory_mb=self._settings.memory_mb,
                    arch=self._settings.arch,
                ),
                max_attempts=self._settings.job_max_attempts,
                priority=submission.priority,
                idempotency_key=submission.idempotency_key,
            ),
        )
        return job

    def find(self, *, run_id: str) -> JobRecord | None:
        """Look a run up without any authorization.

        Meant for system components (webhook dispatcher), never for
        request handlers.

        Args:
            run_id: Job identifier.

        Returns:
            The job record, or ``None``.

        """
        return self._store.get(job_id=run_id)

    def counts(self) -> tuple[int, int]:
        """Count queued and running jobs.

        Returns:
            ``(queued, running)``.

        """
        by_status: dict[str, int] = self._store.count_by_status()
        return by_status.get("queued", 0), by_status.get("running", 0)

    def active(self) -> JsonObject:
        """Collect the live activity of every running job.

        Returns:
            Each running job's consolidated activity payload keyed by
            its run identifier.

        """
        running: list[JobRecord] = [
            job
            for job in self._store.list_jobs(limit=Constants.scan_limit)
            if job.status == "running"
        ]
        return {job.id: self.activity(job=job).payload() for job in running}

    def job(
        self,
        *,
        principal: Principal,
        run_id: str,
        scope: str,
    ) -> JobRecord:
        """Resolve a run the caller is allowed to touch.

        Args:
            principal: Authenticated tenant.
            run_id: Job identifier.
            scope: Permission the access requires.

        Returns:
            The job record.

        Raises:
            NotFoundError: When the run does not exist.
            ForbiddenError: When the principal lacks the scope or owns a
                different tenant's run.

        """
        job: JobRecord | None = self._store.get(job_id=run_id)
        if job is None:
            msg: str = f"Run not found: {run_id}"
            raise NotFoundError(msg)
        if not principal.permits(scope=scope, owner=job.owner):
            msg = "Missing the required scope or ownership"
            raise ForbiddenError(msg)
        return job

    def list_runs(
        self,
        *,
        principal: Principal,
        limit: int = Constants.list_limit,
    ) -> tuple[RunView, ...]:
        """List the caller's runs, newest first.

        Args:
            principal: Authenticated tenant; administrators see every
                tenant's runs.
            limit: Most runs returned.

        Returns:
            The newest run views.

        """
        jobs: list[JobRecord] = self._store.list_jobs(
            limit=Constants.scan_limit,
        )
        views: list[RunView] = [
            self.view(job=job)
            for job in jobs
            if principal.permits(scope="read", owner=job.owner)
        ]
        return tuple(views[:limit])

    def logs(
        self,
        *,
        job: JobRecord,
        after: int,
        limit: int = Constants.log_limit,
    ) -> JsonObject:
        """Read a run's log tail after an absolute cursor.

        Args:
            job: Authorized job record.
            after: Last sequence number already seen.
            limit: Most lines returned.

        Returns:
            ``lines`` of ``{seq, text}`` and the ``cursor`` to pass next.

        """
        lines, cursor = self._store.read_logs(
            job_id=job.id,
            after=after,
            limit=limit,
        )
        return {
            "lines": [{"seq": seq, "text": text} for seq, text in lines],
            "cursor": cursor,
        }

    def cancel(self, *, principal: Principal, run_id: str) -> JobRecord:
        """Cancel a run and kill its container.

        Args:
            principal: Authenticated tenant.
            run_id: Job identifier.

        Returns:
            The updated job record.

        """
        job: JobRecord = self.job(
            principal=principal,
            run_id=run_id,
            scope="cancel",
        )
        if self._store.cancel(job_id=job.id):
            _ = self._supervisor.kill(run_id=job.id)
        return self.job(principal=principal, run_id=run_id, scope="cancel")

    def result(self, *, job: JobRecord) -> JsonObject:
        """Assemble the result document of a run.

        Args:
            job: Authorized job record.

        Returns:
            The run view, whether it finished, its overall progress and
            every produced file with its download URL.

        """
        view: JsonObject = self.view(job=job).payload()
        files: list[JsonValue] = [
            {
                **entry,
                "url": (
                    f"/v1/runs/{job.id}/reports/"
                    f"{quote(string=str(object=entry['path']))}"
                ),
            }
            for entry in self.reports(job=job)
        ]
        return {
            "run": view,
            "finished": job.status in Constants.terminal,
            "exit_code": job.exit_code,
            "progress": self.activity(job=job).payload()["overall"],
            "artifacts": files,
            "archive_url": f"/v1/runs/{job.id}/reports.zip",
        }

    def purge(self, *, principal: Principal, run_id: str) -> JsonObject:
        """Destroy a finished run's environment.

        Removes the run's workspace (uploads and reports) and collected
        artifacts; the queue row stays as history.

        Args:
            principal: Authenticated tenant.
            run_id: Job identifier.

        Returns:
            The run id and the number of directories removed.

        Raises:
            InvalidRequestError: When the run has not finished; cancel
                it first so no container is using the workspace.

        """
        job: JobRecord = self.job(
            principal=principal,
            run_id=run_id,
            scope="cancel",
        )
        if job.status not in Constants.terminal:
            msg: str = "Cancel or finish the run before deleting it"
            raise InvalidRequestError(msg)
        removed: int = 0
        for directory in (
            self.run_dir(job=job),
            self._settings.artifacts_root / job.id,
        ):
            if directory.is_dir() and not directory.is_symlink():
                rmtree(path=directory)
                removed += 1
        return {"run_id": job.id, "removed": removed}

    def activity(self, *, job: JobRecord) -> RunActivity:
        """Read a run's live consolidated progress.

        Args:
            job: Authorized job record.

        Returns:
            The consolidated ``@activity.json`` view.

        """
        return self.application.activity(
            run_dir=self.run_dir(job=job),
            stale_seconds=self._settings.activity_stale_seconds,
        )

    def reports(self, *, job: JobRecord) -> tuple[JsonObject, ...]:
        """List a run's report files.

        Args:
            job: Authorized job record.

        Returns:
            Path and size of every file under ``EXACTUS_RESULTS``.

        """
        return self.application.reports(run_dir=self.run_dir(job=job))

    def report(self, *, job: JobRecord, path: str) -> str:
        """Read one report file as text.

        Args:
            job: Authorized job record.
            path: Report path relative to the results root.

        Returns:
            The report content.

        """
        return self.application.report(
            run_dir=self.run_dir(job=job),
            path=path,
            max_bytes=self._settings.report_max_bytes,
        )

    def run_dir(self, *, job: JobRecord) -> Path:
        """Resolve the host workspace a run is mounted from.

        Args:
            job: Job record whose payload carries the mount name.

        Returns:
            The run workspace under the uploads root; a nonexistent path
            when the payload names none (which callers treat as empty).

        """
        spec: JsonValue = loads(s=job.payload)
        mount: JsonValue = (
            spec.get("mount") if isinstance(spec, dict) else None
        )
        if not isinstance(mount, str):
            return self._settings.uploads_root / "__none__"
        return self._settings.uploads_root / mount


def _command_of(*, payload: str) -> tuple[str, ...]:
    """Recover the application arguments stored in a job payload.

    Args:
        payload: JSON job description.

    Returns:
        The command argument tuple.

    """
    spec: JsonValue = loads(s=payload)
    command: JsonValue = (
        spec.get("command") if isinstance(spec, dict) else None
    )
    if not isinstance(command, list):
        return ()
    return tuple(item for item in command if isinstance(item, str))
