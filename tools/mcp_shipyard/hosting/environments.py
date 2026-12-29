# Copyright (c) 2026 Project contributors.
"""Session environments: one long-lived sandbox per agent session.

An environment is identified by the agent and its session (the same pair
District derives automatically), so asking for it twice returns the same
one. It keeps state, the workspace, for as long as the session lives;
jobs are commands run inside it through the District lite shell, which
maire installs into the backend the first time.

The registry persists each environment and its policy. The policy is
data, not code: network, resources and idle lifetime. It can be changed
later, but widening it beyond the default needs an administrator. Docker
fixes network and limits at creation, so a change recreates the backend
over the same workspace.

When the broker restarts, :meth:`EnvironmentManager.reconcile` re-attaches
the environments whose agent session is still alive and removes the rest.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from hashlib import sha256
from json import dumps, loads
from math import isfinite
from pathlib import Path
from re import fullmatch
from shutil import rmtree
from sqlite3 import Connection, Row, connect
from tempfile import TemporaryDirectory
from threading import RLock
from time import time
from typing import TYPE_CHECKING, Final, cast, final

from mcp_shipyard.hosting.backend import BackendRequest
from mcp_shipyard.hosting.environment_target import BackendTarget
from mcp_shipyard.hosting.errors import (
    ForbiddenError,
    InvalidRequestError,
    NotFoundError,
)
from tools.conjure.job_sandbox import Constants as SandboxConstants
from tools.maire.actions import Context, install
from tools.maire.model import InstallRequest

if TYPE_CHECKING:
    from collections.abc import Callable

    from mcp_shipyard.hosting.backend import Backend, BackendFactory
    from mcp_shipyard.hosting.settings import HostingSettings
    from tools.conjure.job_security import Principal


@final
class Constants:
    """Fixed values of environments.

    Attributes:
        schema: Table created on first use.
        name_pattern: Shape of an agent or session identifier.
        no_network: Network value that denies all connectivity.
        admin: Scope that may widen a policy.
        lite_name: Name of the shell installed into every environment.
        state_dir: Directory below the mount that holds install state.
        mode: Permission bits of workspace directories; the sandbox user
            is not the broker's account.
        min_memory_mb: Smallest memory grant a policy may make.
        min_pids: Smallest process ceiling a policy may set.
        routes: Accepted ``access`` values: ``relay`` (through the
            broker host), ``direct`` (straight to the environment) or
            ``both``, advertised in that preference order.
        default_route: Route a new environment offers.

    """

    schema: Final[str] = """
        CREATE TABLE IF NOT EXISTS environments (
            id TEXT PRIMARY KEY,
            owner TEXT NOT NULL,
            agent TEXT NOT NULL,
            session TEXT NOT NULL,
            state TEXT NOT NULL,
            policy TEXT NOT NULL,
            created REAL NOT NULL,
            seen REAL NOT NULL,
            UNIQUE (agent, session)
        )
    """
    name_pattern: Final[str] = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}"
    no_network: Final[str] = "none"
    admin: Final[str] = "admin"
    lite_name: Final[str] = "district-lite"
    state_dir: Final[str] = ".maire"
    mode: Final[int] = 0o777
    min_memory_mb: Final[int] = 64
    min_pids: Final[int] = 16
    routes: Final[tuple[str, ...]] = ("relay", "direct", "both")
    default_route: Final[str] = "relay"


@dataclass(frozen=True, slots=True, kw_only=True)
class EnvironmentPolicy:
    """What an environment may do and for how long.

    Attributes:
        network: ``none`` or the name of a user-defined network.
        cpus: CPU share.
        memory_mb: Memory in MiB.
        pids: Process ceiling.
        idle_seconds: Idle time after which the environment is reaped;
            zero keeps it until destroyed.
        access: How agents reach it: ``relay``, ``direct`` or ``both``.
        max_age_seconds: Absolute lifetime; zero disables the age limit.
        destroy_on_session_end: Remove the sandbox when its session ends.

    """

    network: str = Constants.no_network
    cpus: float = 1.0
    memory_mb: int = 512
    pids: int = 128
    idle_seconds: float = 0.0
    access: str = Constants.default_route
    max_age_seconds: float = 0.0
    destroy_on_session_end: bool = True

    @classmethod
    def from_json(cls, *, text: str) -> EnvironmentPolicy:
        """Read a serialized policy.

        Args:
            text: JSON produced by :meth:`to_json`.

        Returns:
            The policy.

        """
        values: dict[str, str | float | int] = cast(
            typ="dict[str, str | float | int]",
            val=loads(s=text),
        )
        return cls(
            network=str(object=values["network"]),
            cpus=float(values["cpus"]),
            memory_mb=int(values["memory_mb"]),
            pids=int(values["pids"]),
            idle_seconds=float(values["idle_seconds"]),
            access=str(object=values.get("access", Constants.default_route)),
            max_age_seconds=float(values.get("max_age_seconds", 0.0)),
            destroy_on_session_end=cast(
                typ="bool",
                val=values.get("destroy_on_session_end", True),
            ),
        )

    @property
    def shell_owner(self) -> str:
        """Name who creates and owns the environment's District session.

        Relayed access runs through the host, so the host's District
        owns the session and the environment only executes; with direct
        access alone the shell inside the environment owns it.

        Returns:
            ``host`` or ``environment``.

        """
        return "environment" if self.access == "direct" else "host"

    def to_json(self) -> str:
        """Serialize the policy.

        Returns:
            A JSON object.

        """
        return dumps(
            obj={
                "network": self.network,
                "cpus": self.cpus,
                "memory_mb": self.memory_mb,
                "pids": self.pids,
                "idle_seconds": self.idle_seconds,
                "access": self.access,
                "max_age_seconds": self.max_age_seconds,
                "destroy_on_session_end": self.destroy_on_session_end,
            },
            sort_keys=True,
        )

    def __post_init__(self) -> None:
        """Validate the policy.

        Raises:
            InvalidRequestError: When a value is out of range.

        """
        valid_network: bool = self.network == Constants.no_network or (
            fullmatch(pattern=Constants.name_pattern, string=self.network)
            is not None
        )
        if not (
            valid_network
            and 0 < self.cpus <= SandboxConstants.max_cpus
            and Constants.min_memory_mb
            <= self.memory_mb
            <= SandboxConstants.max_memory_mb
            and Constants.min_pids <= self.pids <= SandboxConstants.max_pids
            and self.idle_seconds >= 0
            and isfinite(self.idle_seconds)
            and self.max_age_seconds >= 0
            and isfinite(self.max_age_seconds)
            and type(self.destroy_on_session_end) is bool
            and self.access in Constants.routes
        ):
            msg: str = "Invalid environment policy"
            raise InvalidRequestError(msg)


@dataclass(frozen=True, slots=True, kw_only=True)
class EnvironmentRecord:
    """A registered environment.

    Attributes:
        id: Stable identifier derived from the agent and session.
        owner: Tenant that owns it.
        agent: Agent type.
        session: Agent session identifier.
        state: ``running`` or ``gone``.
        policy: What it may do.
        created: Creation time, seconds since the epoch.
        seen: Last use, seconds since the epoch.

    """

    id: str
    owner: str
    agent: str
    session: str
    state: str
    policy: EnvironmentPolicy
    created: float
    seen: float


type SessionProbe = Callable[[str, str], bool]


@final
class EnvironmentStore:
    """Durable registry of environments."""

    def __init__(self, *, database: str) -> None:
        """Open the registry, creating its table on first use.

        Args:
            database: SQLite path, or ``:memory:``.

        """
        self._lock: RLock = RLock()
        self._db: Connection = connect(
            database=database,
            check_same_thread=False,
        )
        self._db.row_factory = Row
        with self._lock, self._db:
            _ = self._db.execute(Constants.schema)

    def save(self, *, record: EnvironmentRecord) -> None:
        """Insert or update an environment.

        Args:
            record: The environment as it should now be stored.

        """
        with self._lock, self._db:
            _ = self._db.execute(
                "INSERT INTO environments (id, owner, agent, session, state,"
                " policy, created, seen) VALUES (?,?,?,?,?,?,?,?)"
                " ON CONFLICT (id) DO UPDATE SET state = excluded.state,"
                " policy = excluded.policy, seen = excluded.seen",
                (
                    record.id,
                    record.owner,
                    record.agent,
                    record.session,
                    record.state,
                    record.policy.to_json(),
                    record.created,
                    record.seen,
                ),
            )

    def get(self, *, env_id: str) -> EnvironmentRecord | None:
        """Look one environment up.

        Args:
            env_id: Environment identifier.

        Returns:
            The record, or ``None``.

        """
        with self._lock:
            row: Row | None = self._db.execute(
                "SELECT * FROM environments WHERE id = ?",
                (env_id,),
            ).fetchone()
        return None if row is None else self._record(row=row)

    def all(self) -> tuple[EnvironmentRecord, ...]:
        """List every environment, oldest first.

        Returns:
            All records.

        """
        with self._lock:
            rows: list[Row] = self._db.execute(
                "SELECT * FROM environments ORDER BY created, id",
            ).fetchall()
        return tuple(self._record(row=row) for row in rows)

    def delete(self, *, env_id: str) -> None:
        """Forget an environment.

        Args:
            env_id: Environment identifier.

        """
        with self._lock, self._db:
            _ = self._db.execute(
                "DELETE FROM environments WHERE id = ?",
                (env_id,),
            )

    def close(self) -> None:
        """Close the database."""
        with self._lock:
            self._db.close()

    @staticmethod
    def _record(*, row: Row) -> EnvironmentRecord:
        """Convert a row.

        Args:
            row: A database row.

        Returns:
            The record.

        """
        return EnvironmentRecord(
            id=str(object=row["id"]),
            owner=str(object=row["owner"]),
            agent=str(object=row["agent"]),
            session=str(object=row["session"]),
            state=str(object=row["state"]),
            policy=EnvironmentPolicy.from_json(text=str(object=row["policy"])),
            created=float(row["created"]),
            seen=float(row["seen"]),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class EnvironmentWiring:
    """The collaborators an :class:`EnvironmentManager` is built from.

    Attributes:
        store: Durable registry.
        backends: Creates and finds the sandboxes.
        lite: The ``district-lite.pyz`` installed into environments.
        probe: Tells whether an agent session is still alive,
            ``(agent, session) -> bool``; every session counts as alive
            when omitted.
        clock: Source of the current time.
        client_name: Explicit optional client executable; empty installs none.

    """

    store: EnvironmentStore
    backends: BackendFactory
    lite: Path
    client_name: str = ""
    probe: SessionProbe | None = None
    clock: Callable[[], float] = time


@final
class EnvironmentManager:
    """Create, find, change and remove session environments.

    Concurrency: every public method takes one re-entrant lock, so two
    requests for the same session cannot create two backends. Live
    backend handles are owned here and closed by :meth:`close`; closing
    a handle does not stop the environment.
    """

    def __init__(
        self,
        *,
        settings: HostingSettings,
        wiring: EnvironmentWiring,
    ) -> None:
        """Wire the manager.

        Args:
            settings: Resolved configuration.
            wiring: Registry, backends, lite archive, probe and clock.

        """
        self._store: EnvironmentStore = wiring.store
        self._backends: BackendFactory = wiring.backends
        self._settings: HostingSettings = settings
        self._lite: Path = wiring.lite
        self._client_name: str = wiring.client_name
        self._probe: SessionProbe | None = wiring.probe
        self._clock: Callable[[], float] = wiring.clock
        self._lock: RLock = RLock()
        self._live: dict[str, Backend] = {}

    @staticmethod
    def identify(*, agent: str, session: str) -> str:
        """Derive the stable identifier of a session's environment.

        Args:
            agent: Agent type.
            session: Agent session identifier.

        Returns:
            ``env-`` and twelve hex digits of a hash of the pair.

        """
        digest: str = sha256(data=f"{agent}\0{session}".encode()).hexdigest()
        return f"env-{digest[:12]}"

    def ensure(
        self,
        *,
        principal: Principal,
        agent: str,
        session: str,
    ) -> EnvironmentRecord:
        """Return the environment of a session, creating it on first use.

        Args:
            principal: Caller; needs the ``submit`` scope.
            agent: Agent type.
            session: Agent session identifier.

        Returns:
            The running environment.

        Raises:
            InvalidRequestError: When the agent or session is malformed.
            ForbiddenError: When the session belongs to another tenant.

        """
        if not all(
            fullmatch(pattern=Constants.name_pattern, string=value)
            for value in (agent, session)
        ):
            msg: str = "Invalid agent or session identifier"
            raise InvalidRequestError(msg)
        env_id: str = self.identify(agent=agent, session=session)
        with self._lock:
            existing: EnvironmentRecord | None = self._store.get(env_id=env_id)
            if existing is not None:
                _ = self._owned(principal=principal, record=existing)
            now: float = self._clock()
            record: EnvironmentRecord = existing or EnvironmentRecord(
                id=env_id,
                owner=principal.name,
                agent=agent,
                session=session,
                state="running",
                policy=EnvironmentPolicy(
                    cpus=min(self._settings.cpus, 1.0),
                    memory_mb=min(self._settings.memory_mb, 512),
                    pids=min(self._settings.pids, 128),
                    idle_seconds=self._settings.environment_idle_seconds,
                ),
                created=now,
                seen=now,
            )
            _ = self._open(record=record)
            saved: EnvironmentRecord = replace(
                record,
                state="running",
                seen=now,
            )
            self._store.save(record=saved)
            return saved

    def get(self, *, principal: Principal, env_id: str) -> EnvironmentRecord:
        """Look an environment up.

        Args:
            principal: Caller.
            env_id: Environment identifier.

        Returns:
            The record.

        """
        with self._lock:
            return self._owned(
                principal=principal,
                record=self._known(env_id=env_id),
            )

    def environments(
        self,
        *,
        principal: Principal,
    ) -> tuple[EnvironmentRecord, ...]:
        """List the environments the caller may see.

        Args:
            principal: Caller; administrators see every tenant's.

        Returns:
            Their records, oldest first.

        """
        return tuple(
            record
            for record in self._store.all()
            if principal.permits(scope="read", owner=record.owner)
        )

    def backend(self, *, principal: Principal, env_id: str) -> Backend:
        """Return the live backend of an environment, re-attaching it.

        Args:
            principal: Caller.
            env_id: Environment identifier.

        Returns:
            The started backend; the manager keeps ownership.

        Raises:
            NotFoundError: When the sandbox no longer exists.

        """
        with self._lock:
            record: EnvironmentRecord = self._owned(
                principal=principal,
                record=self._known(env_id=env_id),
            )
            if record.state != "running":
                msg: str = f"Environment {env_id} is gone"
                raise NotFoundError(msg)
            live: Backend = self._open(record=record)
            self._store.save(record=replace(record, seen=self._clock()))
            return live

    def set_policy(
        self,
        *,
        principal: Principal,
        env_id: str,
        policy: EnvironmentPolicy,
    ) -> EnvironmentRecord:
        """Change an environment's policy.

        Docker fixes network and limits when a container is created, so a
        change recreates the backend over the same workspace; commands
        running at that moment end.

        Args:
            principal: Caller.
            env_id: Environment identifier.
            policy: The new policy.

        Returns:
            The updated record.

        Raises:
            ForbiddenError: When leaving the default network or relay-only
                access without the administrator scope.

        """
        with self._lock:
            record: EnvironmentRecord = self._owned(
                principal=principal,
                record=self._known(env_id=env_id),
            )
            if (
                policy.network != Constants.no_network
                or policy.access != Constants.default_route
            ) and Constants.admin not in principal.scopes:
                msg: str = (
                    "Only an administrator may open the network "
                    "or allow direct access"
                )
                raise ForbiddenError(msg)
            if policy == record.policy:
                return record
            changed: EnvironmentRecord = replace(record, policy=policy)
            self._drop(record=record)
            _ = self._open(record=changed)
            self._store.save(record=changed)
            return changed

    def destroy(self, *, principal: Principal, env_id: str) -> None:
        """Remove an environment and its workspace.

        Args:
            principal: Caller.
            env_id: Environment identifier.

        """
        with self._lock:
            record: EnvironmentRecord = self._owned(
                principal=principal,
                record=self._known(env_id=env_id),
            )
            self._remove(record=record)

    def reconcile(self) -> tuple[str, ...]:
        """Re-attach live sessions and remove dead ones after a restart.

        Returns:
            The identifiers that were re-attached.

        """
        attached: list[str] = []
        with self._lock:
            for record in self._store.all():
                alive: bool = self._probe is None or self._probe(
                    *[record.agent, record.session],
                )
                if not alive and record.policy.destroy_on_session_end:
                    self._remove(record=record)
                elif record.state == "running":
                    try:
                        _ = self._open(record=record, create=False)
                        attached.append(record.id)
                    except NotFoundError:
                        self._store.save(record=replace(record, state="gone"))
        return tuple(attached)

    def reap(self) -> tuple[str, ...]:
        """Remove environments idle for longer than their policy allows.

        Returns:
            The identifiers that were removed.

        """
        removed: list[str] = []
        now: float = self._clock()
        with self._lock:
            for record in self._store.all():
                limit: float = record.policy.idle_seconds
                age: float = record.policy.max_age_seconds
                if (limit > 0 and now - record.seen > limit) or (
                    age > 0 and now - record.created > age
                ):
                    self._remove(record=record)
                    removed.append(record.id)
        return tuple(removed)

    def close(self) -> None:
        """Release handles; environments keep running for re-attachment."""
        with self._lock:
            for handle in self._live.values():
                handle.close()
            self._live.clear()
            self._store.close()

    def workspace(self, *, record: EnvironmentRecord) -> Path:
        """Return the host directory backing an environment's workspace.

        Args:
            record: The environment.

        Returns:
            The absolute host path.

        """
        return (
            self._settings.environments_root / record.id / "workspace"
        ).resolve()

    def mount(self, *, record: EnvironmentRecord) -> str:
        """Return where the workspace appears inside the backend.

        Args:
            record: The environment.

        Returns:
            The absolute backend path.

        """
        return self._backends.mount(request=self._request(record=record))

    @staticmethod
    def _owned(
        *,
        principal: Principal,
        record: EnvironmentRecord,
    ) -> EnvironmentRecord:
        """Check the caller may use an environment.

        Args:
            principal: Caller.
            record: The environment.

        Returns:
            The record.

        Raises:
            ForbiddenError: When it belongs to another tenant.

        """
        if not principal.permits(scope="submit", owner=record.owner):
            msg: str = "Environment belongs to another tenant"
            raise ForbiddenError(msg)
        return record

    def _known(self, *, env_id: str) -> EnvironmentRecord:
        """Fetch a record or fail.

        Args:
            env_id: Environment identifier.

        Returns:
            The record.

        Raises:
            NotFoundError: When no such environment is registered.

        """
        record: EnvironmentRecord | None = self._store.get(env_id=env_id)
        if record is None:
            msg: str = f"No environment {env_id}"
            raise NotFoundError(msg)
        return record

    def _request(self, *, record: EnvironmentRecord) -> BackendRequest:
        """Describe the backend an environment needs.

        Args:
            record: The environment.

        Returns:
            The request, with its workspace directory ensured.

        """
        workspace: Path = (
            self._settings.environments_root / record.id / "workspace"
        )
        workspace.mkdir(parents=True, exist_ok=True)
        workspace.chmod(mode=Constants.mode)
        return BackendRequest(
            name=f"{self._settings.environment_prefix}-{record.id}",
            workspace=workspace.resolve(),
            network=record.policy.network,
            cpus=record.policy.cpus,
            memory_mb=record.policy.memory_mb,
            pids=record.policy.pids,
        )

    def _open(
        self,
        *,
        record: EnvironmentRecord,
        create: bool = True,
    ) -> Backend:
        """Attach to the environment's backend, creating it if needed.

        Args:
            record: The environment.
            create: Whether a missing sandbox may be created.

        Returns:
            The started backend, with the lite shell installed.

        Raises:
            NotFoundError: When it is missing and may not be created.

        """
        cached: Backend | None = self._live.get(record.id)
        if cached is not None and cached.is_running:
            return cached
        request: BackendRequest = self._request(record=record)
        handle: Backend | None = self._backends.attach(request=request)
        if handle is None:
            if not create:
                msg: str = f"Environment {record.id} has no sandbox"
                raise NotFoundError(msg)
            handle = self._backends.create(request=request)
        self._live[record.id] = handle
        self._provision(record=record, backend=handle, request=request)
        return handle

    def _provision(
        self,
        *,
        record: EnvironmentRecord,
        backend: Backend,
        request: BackendRequest,
    ) -> None:
        """Install the lite shell through maire when it is missing.

        Args:
            record: The environment.
            backend: Its started backend.
            request: Where the workspace is mounted.

        """
        if not self._client_name:
            return
        mount: str = self._backends.mount(request=request)
        state: str = f"{mount}/{Constants.state_dir}"
        launcher: str = f"{state}/bin/{self._client_name}"
        target: BackendTarget = BackendTarget(backend=backend)
        if target.exists(path=launcher):
            return
        with TemporaryDirectory() as scratch:
            payload: Path = Path(scratch) / "payload"
            payload.mkdir()
            _ = (payload / f"{self._client_name}.pyz").write_bytes(
                data=self._lite.read_bytes(),
            )
            context: Context = Context(
                request=InstallRequest(
                    name=self._client_name,
                    version="1",
                    kind="tool",
                    scope="user",
                    payload_dir=payload,
                    commands=(self._client_name,),
                    module_path=None,
                    extension_dir=None,
                    interpreter=None,
                    editors=(),
                    create_aliases=True,
                    download_python=False,
                    dependencies=(),
                ),
                target=target,
                root=f"{state}/share",
                bin_dir=f"{state}/bin",
            )
            _ = install(
                context=context,
                receipt=(
                    self._settings.environments_root
                    / record.id
                    / "lite.receipt.json"
                ),
            )

    def _drop(self, *, record: EnvironmentRecord) -> None:
        """Release and destroy a backend, keeping the workspace.

        Args:
            record: The environment.

        """
        handle: Backend | None = self._live.pop(record.id, None)
        if handle is not None:
            handle.close()
        self._backends.destroy(request=self._request(record=record))

    def _remove(self, *, record: EnvironmentRecord) -> None:
        """Destroy a backend and forget the environment completely.

        Args:
            record: The environment.

        """
        self._drop(record=record)
        self._store.delete(env_id=record.id)
        rmtree(
            path=self._settings.environments_root / record.id,
            ignore_errors=True,
        )
