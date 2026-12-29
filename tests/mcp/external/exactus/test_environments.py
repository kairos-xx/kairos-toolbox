# Copyright (c) 2026 Project contributors.
"""Session environments, end to end over a real local backend.

The backend double is conjure's ``LocalRunner``, so the manager, maire's
install of the real ``district-lite`` zipapp, the detached job runner and
the log reader all run for real; only the Docker container is replaced.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from subprocess import CompletedProcess, run
from sys import executable
from time import monotonic, sleep
from typing import TYPE_CHECKING, Final, final

import pytest
from mcp_shipyard.hosting.environment_jobs import EnvironmentJobs, JobRequest
from mcp_shipyard.hosting.environment_target import BackendTarget
from mcp_shipyard.hosting.environments import (
    EnvironmentManager,
    EnvironmentPolicy,
    EnvironmentRecord,
    EnvironmentStore,
    EnvironmentWiring,
)
from mcp_shipyard.hosting.errors import (
    ForbiddenError,
    InvalidRequestError,
    NotFoundError,
)

from mcp.external.exactus.settings import ServiceSettings
from tests.tools.stationer.helpers import check, expect
from tools.conjure.config import LocalConfig
from tools.conjure.job_security import Principal
from tools.conjure.local import LocalRunner
from tools.district_lite.adapter import shell_client
from tools.district_lite.archive import build_lite_archive
from tools.maire.actions import ActionError

if TYPE_CHECKING:
    from pathlib import Path

    from mcp_shipyard.hosting.backend import Backend, BackendRequest
    from mcp_shipyard.hosting.models import JsonObject


@final
class Constants:
    """Fixed values of the environment tests.

    Attributes:
        deadline: Longest wait for a background job, in seconds.
        poll: Interval between status checks.
        job_exit: Exit status the failing test job returns.

    """

    deadline: Final[float] = 20.0
    poll: Final[float] = 0.05
    job_exit: Final[int] = 3


@final
@dataclass
class LocalBackends:
    """A backend factory that records calls and runs on the host.

    Attributes:
        created: Names of backends created.
        destroyed: Names of backends destroyed.

    """

    created: list[str] = field(default_factory=list[str])
    destroyed: list[str] = field(default_factory=list[str])

    @staticmethod
    def mount(*, request: BackendRequest) -> str:
        """Return the host workspace path.

        Args:
            request: The environment.

        Returns:
            The workspace as the backend sees it.

        """
        return str(object=request.workspace)

    def attach(self, *, request: BackendRequest) -> Backend | None:
        """Attach when the sandbox marker exists.

        Args:
            request: The environment.

        Returns:
            A started runner, or ``None``.

        """
        if not (request.workspace / ".alive").exists():
            return None
        return self._runner(request=request)

    def create(self, *, request: BackendRequest) -> Backend:
        """Create the sandbox marker and a runner.

        Args:
            request: The environment.

        Returns:
            A started runner.

        """
        _ = (request.workspace / ".alive").write_text(
            data="1",
            encoding="utf-8",
        )
        self.created.append(request.name)
        return self._runner(request=request)

    def destroy(self, *, request: BackendRequest) -> None:
        """Remove the marker.

        Args:
            request: The environment.

        """
        (request.workspace / ".alive").unlink(missing_ok=True)
        self.destroyed.append(request.name)

    @staticmethod
    def _runner(*, request: BackendRequest) -> Backend:
        """Start a local runner in the workspace.

        Args:
            request: The environment.

        Returns:
            The runner.

        """
        runner: LocalRunner = LocalRunner(
            config=LocalConfig(working_directory=request.workspace),
        )
        runner.start()
        return runner


def _principal(*, name: str, admin: bool = False) -> Principal:
    """Build a tenant.

    Args:
        name: Tenant name.
        admin: Whether it is an administrator.

    Returns:
        The principal.

    """
    granted: set[str] = {"admin"} if admin else {"submit", "read"}
    return Principal(name=name, scopes=frozenset(granted))


def _settings(*, root: Path) -> ServiceSettings:
    """Build settings rooted in a temp directory.

    Args:
        root: Data root.

    Returns:
        The settings.

    """
    return ServiceSettings(data_root=str(object=root), admin_key="k" * 24)


def _manager(
    *,
    root: Path,
    backends: LocalBackends,
    store: EnvironmentStore | None = None,
    alive: bool = True,
    now: float = 1000.0,
) -> EnvironmentManager:
    """Build a manager over the local backend.

    Args:
        root: Data root.
        backends: The recording backend factory.
        store: Registry to reuse, simulating a restart.
        alive: Whether every agent session counts as alive.
        now: The clock value.

    Returns:
        The manager.

    """
    settings: ServiceSettings = _settings(root=root)
    return EnvironmentManager(
        settings=settings,
        wiring=EnvironmentWiring(
            client_name="district-lite",
            store=store or EnvironmentStore(database=":memory:"),
            backends=backends,
            lite=build_lite_archive(destination=root / "lite.pyz"),
            probe=lambda _agent, _session: alive,
            clock=lambda: now,
        ),
    )


def _settle(
    *,
    jobs: EnvironmentJobs,
    principal: Principal,
    env_id: str,
    job_id: str,
) -> JsonObject:
    """Wait for a job to exit.

    Args:
        jobs: The gateway.
        principal: Caller.
        env_id: Environment identifier.
        job_id: Job identifier.

    Returns:
        The final status document.

    Raises:
        AssertionError: When it does not exit in time.

    """
    stop: float = monotonic() + Constants.deadline
    report: JsonObject = jobs.status(
        principal=principal,
        env_id=env_id,
        job_id=job_id,
    )
    while report.get("state") != "exited" and monotonic() < stop:
        sleep(Constants.poll)
        report = jobs.status(principal=principal, env_id=env_id, job_id=job_id)
    if report.get("state") != "exited":
        msg: str = f"job never exited: {report}"
        raise AssertionError(msg)
    return report


def test_a_session_gets_one_environment_with_the_shell_installed(
    tmp_path: Path,
) -> None:
    """Asking twice returns the same environment, created once.

    Args:
        tmp_path: Per-test data root.

    """
    backends: LocalBackends = LocalBackends()
    manager: EnvironmentManager = _manager(root=tmp_path, backends=backends)
    alice: Principal = _principal(name="alice")
    first: EnvironmentRecord = manager.ensure(
        principal=alice,
        agent="claude",
        session="6f94ae",
    )
    second: EnvironmentRecord = manager.ensure(
        principal=alice,
        agent="claude",
        session="6f94ae",
    )
    expect(actual=first.id, expected=second.id)
    expect(actual=len(backends.created), expected=1)
    expect(
        actual=first.id,
        expected=EnvironmentManager.identify(agent="claude", session="6f94ae"),
    )
    other: EnvironmentRecord = manager.ensure(
        principal=alice,
        agent="codex",
        session="6f94ae",
    )
    check(condition=other.id != first.id, reason="agents share an environment")
    launcher: Path = (
        tmp_path
        / "environments"
        / first.id
        / "workspace"
        / ".maire"
        / "bin"
        / "district-lite"
    )
    check(condition=launcher.is_file(), reason="maire did not install lite")
    check(
        condition=(tmp_path / "environments" / first.id / "lite.receipt.json")
        .resolve()
        .is_file(),
        reason="no install receipt",
    )


def test_jobs_run_detached_and_report_output_and_exit(tmp_path: Path) -> None:
    """A job is started, followed, and read back through the gateway.

    Args:
        tmp_path: Per-test data root.

    """
    manager: EnvironmentManager = _manager(
        root=tmp_path,
        backends=LocalBackends(),
    )
    jobs: EnvironmentJobs = EnvironmentJobs(
        client=shell_client(),
        manager=manager,
        settings=_settings(root=tmp_path),
    )
    alice: Principal = _principal(name="alice")
    env: EnvironmentRecord = manager.ensure(
        principal=alice,
        agent="claude",
        session="s1",
    )
    started: JsonObject = jobs.start(
        principal=alice,
        env_id=env.id,
        job=JobRequest(argv=("sh", "-c", "echo hello; exit 3"), job_id="j1"),
    )
    expect(actual=started["id"], expected="j1")
    report: JsonObject = _settle(
        jobs=jobs,
        principal=alice,
        env_id=env.id,
        job_id="j1",
    )
    exited: object = report["exit"]
    check(
        condition=isinstance(exited, dict)
        and exited["code"] == Constants.job_exit,
        reason=f"wrong exit {exited}",
    )
    out: JsonObject = jobs.log(principal=alice, env_id=env.id, job_id="j1")
    check(
        condition="hello" in str(object=out["text"]),
        reason=f"log missing output: {out}",
    )
    tail: JsonObject = jobs.log(
        principal=alice,
        env_id=env.id,
        job_id="j1",
        offset=int(str(object=out["next"])),
    )
    expect(actual=tail["text"], expected="")
    capped: JsonObject = jobs.log(
        principal=alice,
        env_id=env.id,
        job_id="j1",
        limit=2,
    )
    expect(actual=len(str(object=capped["text"])), expected=2)


def test_a_running_job_can_be_stopped(tmp_path: Path) -> None:
    """The supervisor path: kill a job and see it recorded as killed.

    Args:
        tmp_path: Per-test data root.

    """
    manager: EnvironmentManager = _manager(
        root=tmp_path,
        backends=LocalBackends(),
    )
    jobs: EnvironmentJobs = EnvironmentJobs(
        client=shell_client(),
        manager=manager,
        settings=_settings(root=tmp_path),
    )
    alice: Principal = _principal(name="alice")
    env: EnvironmentRecord = manager.ensure(
        principal=alice,
        agent="claude",
        session="s2",
    )
    _ = jobs.start(
        principal=alice,
        env_id=env.id,
        job=JobRequest(argv=("sleep", "30"), job_id="long"),
    )
    child: Path = (
        tmp_path
        / "environments"
        / env.id
        / "workspace"
        / ".district"
        / "jobs"
        / "long"
        / "child.pid"
    )
    stop: float = monotonic() + Constants.deadline
    while not child.exists() and monotonic() < stop:
        sleep(Constants.poll)
    expect(
        actual=jobs.stop(principal=alice, env_id=env.id, job_id="long")[
            "killed"
        ],
        expected=True,
    )
    final: JsonObject = _settle(
        jobs=jobs,
        principal=alice,
        env_id=env.id,
        job_id="long",
    )
    exited: object = final["exit"]
    check(
        condition=isinstance(exited, dict) and exited["killed"] is True,
        reason=f"not recorded as killed: {exited}",
    )


def test_bad_job_requests_are_rejected(tmp_path: Path) -> None:
    """Empty commands and unsafe ids become client errors.

    Args:
        tmp_path: Per-test data root.

    """
    manager: EnvironmentManager = _manager(
        root=tmp_path,
        backends=LocalBackends(),
    )
    jobs: EnvironmentJobs = EnvironmentJobs(
        client=shell_client(),
        manager=manager,
        settings=_settings(root=tmp_path),
    )
    alice: Principal = _principal(name="alice")
    env: EnvironmentRecord = manager.ensure(
        principal=alice,
        agent="claude",
        session="s3",
    )
    with pytest.raises(expected_exception=InvalidRequestError):
        _ = jobs.start(principal=alice, env_id=env.id, job=JobRequest(argv=()))
    with pytest.raises(expected_exception=InvalidRequestError):
        _ = jobs.start(
            principal=alice,
            env_id=env.id,
            job=JobRequest(argv=("true",), job_id="../x"),
        )


def test_tenants_cannot_use_each_others_environments(tmp_path: Path) -> None:
    """Ownership is enforced; administrators see everything.

    Args:
        tmp_path: Per-test data root.

    """
    manager: EnvironmentManager = _manager(
        root=tmp_path,
        backends=LocalBackends(),
    )
    alice: Principal = _principal(name="alice")
    bob: Principal = _principal(name="bob")
    root: Principal = _principal(name="root", admin=True)
    env: EnvironmentRecord = manager.ensure(
        principal=alice,
        agent="claude",
        session="s4",
    )
    with pytest.raises(expected_exception=ForbiddenError):
        _ = manager.get(principal=bob, env_id=env.id)
    with pytest.raises(expected_exception=ForbiddenError):
        _ = manager.ensure(principal=bob, agent="claude", session="s4")
    expect(
        actual=manager.get(principal=root, env_id=env.id).id,
        expected=env.id,
    )
    expect(actual=manager.environments(principal=bob), expected=())
    expect(actual=len(manager.environments(principal=root)), expected=1)
    with pytest.raises(expected_exception=NotFoundError):
        _ = manager.get(principal=alice, env_id="env-missing")


def test_identifiers_and_policies_are_validated(tmp_path: Path) -> None:
    """Malformed sessions and out-of-range policies are refused.

    Args:
        tmp_path: Per-test data root.

    """
    manager: EnvironmentManager = _manager(
        root=tmp_path,
        backends=LocalBackends(),
    )
    alice: Principal = _principal(name="alice")
    for agent, session in (("../x", "s"), ("a", "has space"), ("", "s")):
        with pytest.raises(expected_exception=InvalidRequestError):
            _ = manager.ensure(principal=alice, agent=agent, session=session)
    for build in (
        lambda: EnvironmentPolicy(cpus=0.0),
        lambda: EnvironmentPolicy(memory_mb=1),
        lambda: EnvironmentPolicy(pids=1),
        lambda: EnvironmentPolicy(idle_seconds=-1.0),
        lambda: EnvironmentPolicy(network="-bad"),
    ):
        with pytest.raises(expected_exception=InvalidRequestError):
            _ = build()


def test_policy_changes_are_role_controlled_and_recreate_the_sandbox(
    tmp_path: Path,
) -> None:
    """Only an administrator opens the network; a change recreates it.

    Args:
        tmp_path: Per-test data root.

    """
    backends: LocalBackends = LocalBackends()
    manager: EnvironmentManager = _manager(root=tmp_path, backends=backends)
    alice: Principal = _principal(name="alice")
    root: Principal = _principal(name="root", admin=True)
    env: EnvironmentRecord = manager.ensure(
        principal=alice,
        agent="claude",
        session="s5",
    )
    with pytest.raises(expected_exception=ForbiddenError):
        _ = manager.set_policy(
            principal=alice,
            env_id=env.id,
            policy=EnvironmentPolicy(network="egress"),
        )
    unchanged: EnvironmentRecord = manager.set_policy(
        principal=alice,
        env_id=env.id,
        policy=env.policy,
    )
    expect(actual=unchanged.policy, expected=env.policy)
    expect(actual=len(backends.created), expected=1)
    widened: EnvironmentRecord = manager.set_policy(
        principal=root,
        env_id=env.id,
        policy=EnvironmentPolicy(network="egress", memory_mb=1024),
    )
    expect(actual=widened.policy.network, expected="egress")
    expect(actual=len(backends.created), expected=2)
    expect(actual=len(backends.destroyed), expected=1)
    expect(
        actual=manager.get(principal=alice, env_id=env.id).policy.memory_mb,
        expected=1024,
    )
    smaller: EnvironmentPolicy = EnvironmentPolicy(memory_mb=256)
    lowered: EnvironmentRecord = manager.set_policy(
        principal=alice,
        env_id=env.id,
        policy=smaller,
    )
    expect(actual=lowered.policy.network, expected="none")


def test_restart_reattaches_live_sessions_and_removes_dead_ones(
    tmp_path: Path,
) -> None:
    """After a restart, state survives for live sessions only.

    Args:
        tmp_path: Per-test data root.

    """
    backends: LocalBackends = LocalBackends()
    database: str = str(object=tmp_path / "environments.sqlite")
    store: EnvironmentStore = EnvironmentStore(database=database)
    first: EnvironmentManager = _manager(
        root=tmp_path,
        backends=backends,
        store=store,
    )
    alice: Principal = _principal(name="alice")
    keep: EnvironmentRecord = first.ensure(
        principal=alice,
        agent="claude",
        session="alive",
    )
    drop: EnvironmentRecord = first.ensure(
        principal=alice,
        agent="claude",
        session="dead",
    )
    marker: Path = tmp_path / "environments" / keep.id / "workspace" / "note"
    _ = marker.write_text(data="kept", encoding="utf-8")
    first.close()
    reopened: EnvironmentStore = EnvironmentStore(database=database)
    settings: ServiceSettings = _settings(root=tmp_path)
    second: EnvironmentManager = EnvironmentManager(
        settings=settings,
        wiring=EnvironmentWiring(
            client_name="district-lite",
            store=reopened,
            backends=backends,
            lite=tmp_path / "lite.pyz",
            probe=lambda _agent, session: session == "alive",
        ),
    )
    expect(actual=second.reconcile(), expected=(keep.id,))
    expect(actual=len(backends.created), expected=2)
    expect(actual=marker.read_text(encoding="utf-8"), expected="kept")
    check(
        condition=not (tmp_path / "environments" / drop.id).exists(),
        reason="dead session's workspace survived",
    )
    expect(actual=[r.id for r in reopened.all()], expected=[keep.id])


def test_a_vanished_sandbox_is_marked_gone(tmp_path: Path) -> None:
    """A sandbox that no longer exists cannot be used or created by a read.

    Args:
        tmp_path: Per-test data root.

    """
    backends: LocalBackends = LocalBackends()
    database: str = str(object=tmp_path / "e.sqlite")
    first: EnvironmentManager = _manager(
        root=tmp_path,
        backends=backends,
        store=EnvironmentStore(database=database),
    )
    alice: Principal = _principal(name="alice")
    env: EnvironmentRecord = first.ensure(
        principal=alice,
        agent="claude",
        session="s6",
    )
    first.close()
    (tmp_path / "environments" / env.id / "workspace" / ".alive").unlink()
    second: EnvironmentManager = _manager(
        root=tmp_path,
        backends=backends,
        store=EnvironmentStore(database=database),
    )
    expect(actual=second.reconcile(), expected=())
    expect(
        actual=second.get(principal=alice, env_id=env.id).state,
        expected="gone",
    )
    with pytest.raises(expected_exception=NotFoundError):
        _ = second.backend(principal=alice, env_id=env.id)
    revived: EnvironmentRecord = second.ensure(
        principal=alice,
        agent="claude",
        session="s6",
    )
    expect(actual=revived.state, expected="running")


def test_idle_environments_are_reaped_and_destroy_removes_everything(
    tmp_path: Path,
) -> None:
    """The idle lifetime in the policy is enforced; destroy is final.

    Args:
        tmp_path: Per-test data root.

    """
    clock: list[float] = [1000.0]
    backends: LocalBackends = LocalBackends()
    manager: EnvironmentManager = EnvironmentManager(
        settings=_settings(root=tmp_path),
        wiring=EnvironmentWiring(
            client_name="district-lite",
            store=EnvironmentStore(database=":memory:"),
            backends=backends,
            lite=build_lite_archive(destination=tmp_path / "lite.pyz"),
            clock=lambda: clock[0],
        ),
    )
    alice: Principal = _principal(name="alice")
    idle: EnvironmentRecord = manager.ensure(
        principal=alice,
        agent="claude",
        session="idle",
    )
    forever: EnvironmentRecord = manager.ensure(
        principal=alice,
        agent="claude",
        session="forever",
    )
    _ = manager.set_policy(
        principal=alice,
        env_id=idle.id,
        policy=EnvironmentPolicy(idle_seconds=60.0),
    )
    clock[0] += 61.0
    expect(actual=manager.reap(), expected=(idle.id,))
    aged: EnvironmentRecord = manager.ensure(
        principal=alice,
        agent="claude",
        session="aged",
    )
    _ = manager.set_policy(
        principal=alice,
        env_id=aged.id,
        policy=EnvironmentPolicy(max_age_seconds=60.0),
    )
    clock[0] += 61.0
    _ = manager.ensure(principal=alice, agent="claude", session="aged")
    expect(actual=manager.reap(), expected=(aged.id,))
    manager.destroy(principal=alice, env_id=forever.id)
    expect(actual=manager.environments(principal=alice), expected=())
    check(
        condition=not (tmp_path / "environments" / forever.id).exists(),
        reason="workspace survived destroy",
    )


def test_the_backend_target_places_trees_and_refuses_dangerous_removal(
    tmp_path: Path,
) -> None:
    """The maire target works through a runner and guards ``remove``.

    Args:
        tmp_path: Per-test directory.

    """
    runner: LocalRunner = LocalRunner()
    runner.start()
    target: BackendTarget = BackendTarget(backend=runner)
    source: Path = tmp_path / "src"
    (source / "deep").mkdir(parents=True)
    _ = (source / "a.txt").write_text(data="a", encoding="utf-8")
    _ = (source / "deep" / "b.txt").write_text(data="b", encoding="utf-8")
    destination: str = str(object=tmp_path / "out" / "tree")
    target.place(source=source, destination=destination)
    expect(
        actual=(tmp_path / "out" / "tree" / "deep" / "b.txt").read_text(
            encoding="utf-8",
        ),
        expected="b",
    )
    target.write(
        destination=str(object=tmp_path / "out" / "run.sh"),
        text="#!/bin/sh\n",
        executable=True,
    )
    check(
        condition=(tmp_path / "out" / "run.sh").stat().st_mode & 0o111 > 0,
        reason="not executable",
    )
    target.place(
        source=source / "a.txt",
        destination=str(object=tmp_path / "one"),
    )
    expect(
        actual=target.exists(path=str(object=tmp_path / "one")),
        expected=True,
    )
    target.remove(path=destination)
    expect(actual=target.exists(path=destination), expected=False)
    for dangerous in ("/", "", "relative"):
        with pytest.raises(expected_exception=ActionError):
            target.remove(path=dangerous)


def test_the_lite_archive_runs_jobs_on_its_own(tmp_path: Path) -> None:
    """The built zipapp starts a detached job that outlives the call.

    This pins the zipapp relaunch path: inside a ``.pyz`` the main module
    is called ``__main__``, which must not be re-entered with ``-m``.

    Args:
        tmp_path: Per-test directory.

    """
    archive: Path = build_lite_archive(destination=tmp_path / "lite.pyz")
    workspace: Path = tmp_path / "ws"
    workspace.mkdir()
    started: CompletedProcess[str] = run(
        args=[
            executable,
            str(object=archive),
            "job",
            "start",
            "--root",
            str(object=workspace),
            "--id",
            "z",
            "--",
            "sh",
            "-c",
            "echo from-zipapp",
        ],
        capture_output=True,
        check=True,
        text=True,
    )
    check(condition='"id": "z"' in started.stdout, reason=started.stdout)
    log: Path = workspace / ".district" / "jobs" / "z" / "output.log"
    stop: float = monotonic() + Constants.deadline
    while (
        not (log.exists() and "from-zipapp" in log.read_text(encoding="utf-8"))
        and monotonic() < stop
    ):
        sleep(Constants.poll)
    expect(
        actual=log.read_text(encoding="utf-8").strip(),
        expected="from-zipapp",
    )
    missing: CompletedProcess[str] = run(
        args=[
            executable,
            str(object=archive),
            "job",
            "status",
            "--root",
            str(object=workspace),
            "--id",
            "none",
        ],
        capture_output=True,
        check=True,
        text=True,
    )
    check(condition='"missing"' in missing.stdout, reason=missing.stdout)


def test_access_routes_are_role_gated_and_survive_storage(
    tmp_path: Path,
) -> None:
    """Direct access is an administrator decision, and it is persisted.

    Args:
        tmp_path: Per-test data root.

    """
    manager: EnvironmentManager = _manager(
        root=tmp_path,
        backends=LocalBackends(),
    )
    alice: Principal = _principal(name="alice")
    root: Principal = _principal(name="root", admin=True)
    env: EnvironmentRecord = manager.ensure(
        principal=alice,
        agent="claude",
        session="routes",
    )
    expect(actual=env.policy.access, expected="relay")
    with pytest.raises(expected_exception=ForbiddenError):
        _ = manager.set_policy(
            principal=alice,
            env_id=env.id,
            policy=EnvironmentPolicy(access="both"),
        )
    both: EnvironmentRecord = manager.set_policy(
        principal=root,
        env_id=env.id,
        policy=EnvironmentPolicy(access="both"),
    )
    expect(actual=both.policy.access, expected="both")
    expect(
        actual=EnvironmentPolicy.from_json(text=both.policy.to_json()),
        expected=both.policy,
    )
    legacy: EnvironmentPolicy = EnvironmentPolicy.from_json(
        text=(
            '{"cpus": 1.0, "idle_seconds": 0.0, "memory_mb": 512,'
            ' "network": "none", "pids": 128}'
        ),
    )
    expect(actual=legacy.access, expected="relay")
    with pytest.raises(expected_exception=InvalidRequestError):
        _ = EnvironmentPolicy(access="teleport")
    for access, owner in (
        ("relay", "host"),
        ("both", "host"),
        ("direct", "environment"),
    ):
        policy: EnvironmentPolicy = EnvironmentPolicy(access=access)
        expect(actual=policy.shell_owner, expected=owner)


def _published_job(
    *,
    tmp_path: Path,
    script: str,
) -> tuple[EnvironmentJobs, Principal, str]:
    """Run one finished job and return the objects that read it.

    Args:
        tmp_path: Per-test data root.
        script: Shell program the job runs as ``j1``.

    Returns:
        The gateway, owner and environment identifier.

    """
    manager: EnvironmentManager = _manager(
        root=tmp_path,
        backends=LocalBackends(),
    )
    jobs: EnvironmentJobs = EnvironmentJobs(
        client=shell_client(),
        manager=manager,
        settings=_settings(root=tmp_path),
    )
    alice: Principal = _principal(name="alice")
    env: EnvironmentRecord = manager.ensure(
        principal=alice,
        agent="claude",
        session="s9",
    )
    _ = jobs.start(
        principal=alice,
        env_id=env.id,
        job=JobRequest(argv=("sh", "-c", script), job_id="j1"),
    )
    _ = _settle(jobs=jobs, principal=alice, env_id=env.id, job_id="j1")
    return jobs, alice, env.id


def test_jobs_publish_results_and_artifacts(tmp_path: Path) -> None:
    """A job's result document and files are read back from the host.

    Args:
        tmp_path: Per-test data root.

    """
    jobs, alice, env_id = _published_job(
        tmp_path=tmp_path,
        script=(
            'cd "$DISTRICT_ARTIFACTS" && echo \'{"answer": 42}\''
            " > result.json && mkdir sub && echo hello > sub/out.txt"
            " && ln -s /etc/passwd evil"
        ),
    )
    report: JsonObject = jobs.result(
        principal=alice,
        env_id=env_id,
        job_id="j1",
    )
    expect(actual=report["result"], expected={"answer": 42})
    expect(actual=report["state"], expected="exited")
    listing: JsonObject = jobs.artifacts(
        principal=alice,
        env_id=env_id,
        job_id="j1",
    )
    expect(
        actual=listing["artifacts"],
        expected=[
            {"path": "result.json", "size": 15},
            {"path": "sub/out.txt", "size": 6},
        ],
    )
    expect(actual=listing["truncated"], expected=False)
    path: Path = jobs.artifact_path(
        principal=alice,
        env_id=env_id,
        job_id="j1",
        relative="sub/out.txt",
    )
    expect(actual=path.read_text(encoding="utf-8"), expected="hello\n")


def test_artifact_access_refuses_escapes_and_strangers(
    tmp_path: Path,
) -> None:
    """Hostile paths, links, job ids and other tenants are all refused.

    Args:
        tmp_path: Per-test data root.

    """
    jobs, alice, env_id = _published_job(
        tmp_path=tmp_path,
        script=(
            'cd "$DISTRICT_ARTIFACTS" && mkdir sub && echo x > sub/a'
            " && ln -s /etc/passwd evil"
        ),
    )
    for relative in ("", "/etc/passwd", "../argv.json", "sub/../../argv.json"):
        with pytest.raises(expected_exception=InvalidRequestError):
            _ = jobs.artifact_path(
                principal=alice,
                env_id=env_id,
                job_id="j1",
                relative=relative,
            )
    for relative in ("evil", "missing.txt", "sub"):
        with pytest.raises(expected_exception=NotFoundError):
            _ = jobs.artifact_path(
                principal=alice,
                env_id=env_id,
                job_id="j1",
                relative=relative,
            )
    with pytest.raises(expected_exception=InvalidRequestError):
        _ = jobs.artifacts(principal=alice, env_id=env_id, job_id="../x")
    with pytest.raises(expected_exception=ForbiddenError):
        _ = jobs.result(
            principal=_principal(name="bob"),
            env_id=env_id,
            job_id="j1",
        )


def test_missing_oversized_and_broken_results_are_reported(
    tmp_path: Path,
) -> None:
    """A result is absent, refused when too big, or flagged when broken.

    Args:
        tmp_path: Per-test data root.

    """
    jobs, alice, env_id = _published_job(
        tmp_path=tmp_path,
        script="true",
    )
    absent: JsonObject = jobs.result(
        principal=alice,
        env_id=env_id,
        job_id="j1",
    )
    expect(actual=absent["result"], expected=None)
    expect(actual="result_error" in absent, expected=False)
    expect(
        actual=jobs.artifacts(principal=alice, env_id=env_id, job_id="j1")[
            "artifacts"
        ],
        expected=[],
    )
    broken, alice2, env2 = _published_job(
        tmp_path=tmp_path / "broken",
        script='echo "{bad" > "$DISTRICT_ARTIFACTS/result.json"',
    )
    flagged: JsonObject = broken.result(
        principal=alice2,
        env_id=env2,
        job_id="j1",
    )
    expect(actual=flagged["result"], expected=None)
    check(
        condition="result_error" in flagged,
        reason=f"a broken result must be flagged: {flagged}",
    )
    big, alice3, env3 = _published_job(
        tmp_path=tmp_path / "big",
        script='head -c 70000 /dev/zero > "$DISTRICT_ARTIFACTS/result.json"',
    )
    oversized: JsonObject = big.result(
        principal=alice3,
        env_id=env3,
        job_id="j1",
    )
    expect(actual=oversized["result"], expected=None)
