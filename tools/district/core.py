# Copyright (c) 2026 Project contributors.
"""District Terminal session lifecycle and canonical SQLite session state."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime
from json import loads
from operator import attrgetter
from os import environ, getpid, getppid
from pathlib import Path
from platform import node
from re import Pattern
from re import compile as compile_pattern
from secrets import token_hex
from shlex import join, quote
from subprocess import CalledProcessError, CompletedProcess
from sys import executable, stdout
from time import monotonic, sleep
from typing import TYPE_CHECKING, Final, Literal, Protocol, cast

from bowman.tmux import (
    Formats,
    StatusPosition,
    TmuxCommand,
    TmuxDistrictState,
    TmuxFormat,
    TmuxStatusConfig,
    TmuxStatusManager,
)

from .agent_identity import AgentIdentity
from .conpty import ConPtyClient, ConPtyInfo
from .daemon_control import DaemonControl
from .events import DistrictEvent, EventDetails, EventTypes
from .identity import IdentityStore, ProcessIdentity
from .keys import KeyGrammar
from .models import SessionEntry
from .privacy import Redactor
from .process import run
from .process_tree import ProcessInspector, ProcessNode
from .recorder import EventRecorder
from .runtime import RuntimePlatform
from .storage import DistrictDatabase

if TYPE_CHECKING:
    from collections.abc import Callable


class SessionBackend(Protocol):
    """Define the lifecycle contract for execution backends."""

    def alive(self, *, session_id: str) -> bool:
        """Return whether a backend session is alive.

        Args:
            session_id: Backend session identifier.

        Returns:
            Whether the session is alive.

        """
        ...

    def capture(self, *, session_id: str) -> str:
        """Capture current backend output.

        Args:
            session_id: Backend session identifier.

        Returns:
            Captured backend output.

        """
        ...

    def kill(self, *, session_id: str) -> None:
        """Terminate a backend session.

        Args:
            session_id: Backend session identifier.

        """
        ...


type TmuxState = Literal["live", "absent", "unknown"]


class Constants:
    """Group immutable application constants.

    Attributes:
        id_bytes: Number of random bytes used for short IDs.
        session_prefix: Prefix used for tmux session names.
        config_directory_name: District Terminal configuration directory name.
        exec_poll_seconds: Delay between command completion checks.
        exec_timeout_seconds: Maximum command execution wait.
        create_attempts: Maximum tmux session creation attempts.
        respawn_delay_seconds: Delay before respawning a root shell.
        history_size: Default number of interactive shell history entries.
        tmux_history_limit: Scrollback line limit configured on tmux panes.
        status_left_length: Maximum width of the left tmux status segment.
        status_right_length: Maximum width of the right tmux status segment.
        status_interval_seconds: Seconds between periodic tmux status redraws.
        iso_time_start: Slice start of ``HH:MM:SS`` inside an ISO timestamp.
        iso_time_end: Slice end of ``HH:MM:SS`` inside an ISO timestamp.
        ansi_text: Pattern matching SGR styling and printable text.
        shell_names: Known interactive shell process names.
        sendable_keys: Key names accepted for pane input injection.
        tmux_absent_markers: Fragments of the messages tmux prints when a
            session, or the server that held it, no longer exists.

    """

    id_bytes: Final[int] = 3
    session_prefix: Final[str] = "district-"
    tmux_absent_markers: Final[tuple[str, ...]] = (
        "can't find session",
        "no server running",
    )
    config_directory_name: Final[str] = ".district"
    exec_poll_seconds: Final[float] = 0.1
    exec_timeout_seconds: Final[float] = 120.0
    create_attempts: Final[int] = 5
    respawn_delay_seconds: Final[int] = 1
    history_size: Final[int] = 10_000
    tmux_history_limit: Final[int] = 50_000
    status_left_length: Final[int] = 100
    status_right_length: Final[int] = 160
    status_interval_seconds: Final[int] = 60
    iso_time_start: Final[int] = 11
    iso_time_end: Final[int] = 19
    ansi_text: Final[Pattern[str]] = compile_pattern(
        pattern=r"\x1b\[[0-9;]*m|[^\x00-\x08\x0b-\x1f\x7f]+",
    )
    shell_names: Final[frozenset[str]] = frozenset(
        {"bash", "csh", "dash", "fish", "ksh", "sh", "tcsh", "zsh"},
    )
    sendable_keys: Final[frozenset[str]] = frozenset(
        {
            "BSpace",
            "DC",
            "Down",
            "End",
            "Enter",
            "Escape",
            "Home",
            "Left",
            "PageDown",
            "PageUp",
            "Right",
            "Space",
            "Tab",
            "Up",
            *(f"C-{letter}" for letter in "abcdefghijklmnopqrstuvwxyz"),
        },
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class ExecResult:
    """Captured result of one command run inside a district session.

    Attributes:
        output: Captured command output.
        exit_status: Command exit status.

    """

    output: str
    exit_status: int


@dataclass(frozen=True, slots=True, kw_only=True)
class _ExecutionContext:
    """Persisted metadata for one active command execution.

    Attributes:
        entry: Original session entry.
        active_entry: Session entry while the command is executing.
        command_id: Stable command identifier.
        command: Redacted persisted command.
        started_at: Command start timestamp.

    """

    entry: SessionEntry
    active_entry: SessionEntry
    command_id: str
    command: str
    started_at: datetime


class SessionRepository:
    """Expose transactional SQLite-backed session operations."""

    def __init__(self, *, home: Path) -> None:
        """Initialize the canonical session repository.

        Args:
            home: User home directory.

        """
        self.home: Path = home
        self._database: DistrictDatabase = DistrictDatabase(home=home)

    @property
    def database(self) -> DistrictDatabase:
        """Return the canonical SQLite store.

        Returns:
            Canonical database.

        """
        return self._database

    def read(self) -> tuple[SessionEntry, ...]:
        """Return all canonical session rows.

        Returns:
            Canonical session entries.

        """
        return self._database.sessions()

    def add(self, *, entry: SessionEntry) -> None:
        """Add one session atomically.

        Args:
            entry: Session entry.

        """
        _ = self.update(transform=lambda entries: (*entries, entry))

    def remove(self, *, session_id: str) -> None:
        """Remove one session if present.

        Args:
            session_id: Public session identifier.

        """
        _ = self.update(
            transform=lambda entries: tuple(
                entry for entry in entries if entry.id != session_id
            ),
        )

    def replace(self, *, entries: tuple[SessionEntry, ...]) -> None:
        """Replace the complete canonical session set.

        Args:
            entries: Replacement session entries.

        """
        self._database.replace_sessions(entries=entries)

    def update(
        self,
        *,
        transform: Callable[
            [tuple[SessionEntry, ...]],
            tuple[SessionEntry, ...],
        ],
    ) -> tuple[SessionEntry, ...]:
        """Atomically transform the canonical session set.

        Args:
            transform: Session-set transformation.

        Returns:
            Updated session entries.

        """
        return self._database.update_sessions(transform=transform)


class District:
    """Create, attach, list, reconcile, and kill district sessions."""

    def __init__(self, *, repository: SessionRepository) -> None:
        """Initialize the session service.

        Args:
            repository: Canonical session repository.

        """
        self.repository: SessionRepository = repository
        self._identity: IdentityStore = IdentityStore(home=repository.home)
        self.recorder: EventRecorder = EventRecorder(home=repository.home)

    @classmethod
    def session_command(
        cls,
        *,
        session_id: str,
        session_uuid: str = "",
        initial_command: tuple[str, ...] = (),
    ) -> str:
        """Build the tmux-owned root-shell lifecycle command.

        Args:
            session_id: Public session identifier.
            session_uuid: Stable session UUID.
            initial_command: Initial command.

        Returns:
            Root-shell command.

        """
        shell: str = environ.get("SHELL", "/bin/zsh")
        session_name: str = f"{Constants.session_prefix}{session_id}"
        prefix: str = (
            f"{join(split_command=initial_command)}; "
            if initial_command
            else ""
        )
        history_environment: str = cls._history_environment(shell=shell)
        script: str = (
            "export DISTRICT_SESSION_ID="
            f"{quote(s=session_id)}; "
            "export DISTRICT_SESSION_UUID="
            f"{quote(s=session_uuid)}; "
            f"{history_environment}"
            f"{prefix}"
            f"while :; do {quote(s=shell)} -l; "
            "tmux detach-client -s "
            f"{quote(s=session_name)} "
            "2>/dev/null; "
            f"sleep {Constants.respawn_delay_seconds}; "
            "clear; "
            "done"
        )
        return f"{quote(s=shell)} -lc {quote(s=script)}"

    @classmethod
    def configure_tmux(cls, *, entry: SessionEntry) -> None:
        """Apply the Bowman District status-bar layout to a tmux session.

        Args:
            entry: Session whose tmux status frame should be configured.

        """
        if entry.backend != "tmux" or not entry.session:
            return
        manager: TmuxStatusManager = TmuxStatusManager()
        district_left: TmuxFormat = (
            TmuxFormat.literal(value=" DISTRICT │ ")
            .then(other=TmuxFormat.user_option(name="district_id"))
            .then(other=" │ ")
            .then(other=TmuxFormat.user_option(name="district_agent"))
            .then(other=" ")
        )
        district_right: TmuxFormat = (
            TmuxFormat.user_option(name="district_state")
            .then(other=" │ attached: ")
            .then(other=Formats.session_attached)
            .then(other=" │ ")
            .then(other=Formats.pane_command)
            .then(other=" │ Ctrl+K stop · Ctrl+B d detach │ %H:%M ")
        )
        config: TmuxStatusConfig = TmuxStatusConfig(
            rows=True,
            position=StatusPosition.bottom,
            interval_seconds=Constants.status_interval_seconds,
            left=district_left,
            left_length=Constants.status_left_length,
            right=district_right,
            right_length=Constants.status_right_length,
            window_format=" #I:#W ",
            window_current_format="#[bold] #I:#W #[default]",
            window_separator="│",
        )
        commands: tuple[TmuxCommand, ...] = (
            *manager.config_commands(
                config=config,
                session_target=entry.session,
                window_target=f"{entry.session}:",
            ),
            *manager.district_state_commands(
                target=entry.session,
                state=TmuxDistrictState(
                    agent=entry.agent or entry.initiator or "user",
                    agent_state=entry.agent_state or "IDLE",
                    id=entry.id,
                    initiator=entry.initiator or "user",
                ),
            ),
            manager.refresh_status(),
        )
        for extra in (
            ("tmux", "set-option", "-t", entry.session, "mouse", "on"),
            ("tmux", "set-option", "-s", "set-clipboard", "on"),
            (
                "tmux",
                "bind-key",
                "-T",
                "copy-mode",
                "MouseDragEnd1Pane",
                "send-keys",
                "-X",
                "copy-pipe-no-clear",
                "pbcopy",
                r"\;",
                "send-keys",
                "-X",
                "stop-selection",
            ),
            (
                "tmux",
                "bind-key",
                "-T",
                "copy-mode-vi",
                "MouseDragEnd1Pane",
                "send-keys",
                "-X",
                "copy-pipe-no-clear",
                "pbcopy",
                r"\;",
                "send-keys",
                "-X",
                "stop-selection",
            ),
            (
                "tmux",
                "bind-key",
                "-T",
                "copy-mode",
                "MouseDown1Pane",
                "select-pane",
                r"\;",
                "send-keys",
                "-X",
                "clear-selection",
            ),
            (
                "tmux",
                "bind-key",
                "-T",
                "copy-mode-vi",
                "MouseDown1Pane",
                "select-pane",
                r"\;",
                "send-keys",
                "-X",
                "clear-selection",
            ),
            *cls._tmux_menu_bindings(),
        ):
            _ = run(args=extra, check=False, capture_output=True)
        for command in commands:
            _ = run(args=command.argv, check=False, capture_output=True)

    @classmethod
    def exists(cls, *, session: str) -> bool:
        """Return whether tmux reports a named session as live.

        Args:
            session: Tmux session name.

        Returns:
            Whether the session is known to exist.

        """
        return cls.tmux_state(session=session) == "live"

    @staticmethod
    def tmux_state(*, session: str) -> TmuxState:
        """Ask tmux whether a named session is live, absent or unknowable.

        Only an answer from tmux itself means a session is gone. A failure
        to reach tmux, such as a stale ``TMUX`` socket or a transient error,
        says nothing about the session and must not be read as its death,
        because losing track of a live session cannot be undone. The
        inherited ``TMUX`` variable is dropped so the default server is
        always the one asked.

        Args:
            session: Tmux session name.

        Returns:
            ``live``, ``absent`` when tmux says the session or its server is
            gone, or ``unknown`` when tmux could not be asked.

        """
        environment: dict[str, str] = {
            name: value for name, value in environ.items() if name != "TMUX"
        }
        try:
            result: CompletedProcess[str] = run(
                args=("tmux", "has-session", "-t", session),
                check=False,
                capture_output=True,
                env=environment,
            )
        except FileNotFoundError:
            return "absent"
        except OSError:
            return "unknown"
        if result.returncode == 0:
            return "live"
        message: str = (result.stderr or "").strip().lower()
        if not message or any(
            marker in message for marker in Constants.tmux_absent_markers
        ):
            return "absent"
        return "unknown"

    @staticmethod
    def new_id(*, entries: tuple[SessionEntry, ...]) -> str:
        """Generate a collision-free short identifier.

        Args:
            entries: Existing session entries.

        Returns:
            New short session identifier.

        """
        reserved: frozenset[str] = frozenset(entry.id for entry in entries)
        while (candidate := token_hex(nbytes=Constants.id_bytes)) in reserved:
            continue
        return candidate

    @staticmethod
    def live_session_names() -> frozenset[str] | None:
        """Return all live tmux session names in one query.

        Returns:
            Live tmux session names, or None when unavailable.

        """
        try:
            result: CompletedProcess[str] = run(
                args=("tmux", "list-sessions", "-F", "#{session_name}"),
                check=False,
                capture_output=True,
            )
        except OSError:
            return None
        if result.returncode != 0:
            return frozenset()
        return frozenset(result.stdout.split())

    @staticmethod
    def pane_pid(*, session: str) -> int:
        """Return the active pane process ID when tmux exposes it.

        Args:
            session: Tmux session name.

        Returns:
            Active pane process identifier, or zero.

        """
        try:
            result: CompletedProcess[str] = run(
                args=(
                    "tmux",
                    "display-message",
                    "-p",
                    "-t",
                    session,
                    "#{pane_pid}",
                ),
                check=False,
                capture_output=True,
            )
        except TypeError:
            return 0
        value: str = result.stdout.strip()
        return (
            int(value) if (result.returncode == 0 and value.isdigit()) else 0
        )

    @staticmethod
    def pane_is_shell(*, session: str) -> bool:
        """Return whether the active tmux pane is an interactive shell.

        Args:
            session: Tmux session name.

        Returns:
            Whether the active process is a known shell.

        """
        result: CompletedProcess[str] = run(
            args=(
                "tmux",
                "display-message",
                "-p",
                "-t",
                session,
                "#{pane_current_command}",
            ),
            check=False,
            capture_output=True,
        )
        if result.returncode != 0:
            return False
        return result.stdout.strip() in Constants.shell_names

    @staticmethod
    def parse_exec(
        *,
        captured: str,
        start: str,
        end: str,
    ) -> ExecResult | None:
        """Extract one exec result between sentinel lines in scrollback.

        Args:
            captured: Captured terminal output.
            start: Start sentinel.
            end: End sentinel.

        Returns:
            Parsed execution result when both sentinels are present.

        """
        lines: list[str] = captured.splitlines()
        end_index: int = -1
        exit_status: int = 0
        for index in range(len(lines) - 1, -1, -1):
            line: str = lines[index].strip()
            if not line.startswith(f"{end}:"):
                continue
            try:
                exit_status = int(line.split(sep=":", maxsplit=1)[1])
            except ValueError:
                continue
            end_index = index
            break
        if end_index < 0:
            return None
        for index in range(end_index - 1, -1, -1):
            if lines[index].strip() == start:
                return ExecResult(
                    output="\n".join(lines[index + 1 : end_index]),
                    exit_status=exit_status,
                )
        return None

    def create(
        self,
        *,
        initial_command: tuple[str, ...] = (),
        initiator: str = "user",
    ) -> int:
        """Create a new session, register it, and attach the caller.

        Args:
            initial_command: Initial command.
            initiator: Session initiator.

        Returns:
            Backend exit status.

        Raises:
            RuntimeError: When a unique session cannot be allocated.

        """
        runtime: RuntimePlatform = RuntimePlatform.detect()
        if runtime.backend == "conpty":
            return self.create_conpty(
                initial_command=initial_command,
                initiator=initiator,
            )
        entry: SessionEntry = self.spawn(
            initial_command=initial_command,
            initiator=initiator,
        )
        _ = stdout.write(
            "".join(
                (
                    f"District session {entry.id}\n",
                    (f"Attach elsewhere with: district {entry.id}\n"),
                ),
            ),
        )
        try:
            return run(
                args=("tmux", "attach-session", "-t", entry.session),
                check=False,
            ).returncode
        finally:
            _ = self.reconcile()

    def spawn(
        self,
        *,
        initial_command: tuple[str, ...] = (),
        initiator: str = "user",
        cwd: str = "",
        agent_identity: AgentIdentity | None = None,
        promoted_entry: SessionEntry | None = None,
    ) -> SessionEntry:
        """Create one detached district session and register it.

        Args:
            initial_command: Initial command.
            initiator: Session initiator.
            cwd: Pane working directory; defaults to the current directory.
            agent_identity: Provider identity supplied by a hook promotion.
            promoted_entry: Hook session being promoted into a tmux session.

        Returns:
            Registered session entry.

        Raises:
            RuntimeError: When a unique session cannot be allocated, or the
                platform backend cannot spawn detached sessions.

        """
        runtime: RuntimePlatform = RuntimePlatform.detect()
        if runtime.backend == "conpty":
            msg: str = "Detached spawn is not supported on this platform."
            raise RuntimeError(msg)
        workdir: str = cwd or str(object=Path.cwd())
        entries: tuple[SessionEntry, ...] = self.reconcile()
        identity: AgentIdentity | None = (
            agent_identity or AgentIdentity.from_environment()
        )
        hook_entry: SessionEntry | None = self._resolve_hook_entry(
            entries=entries,
            identity=identity,
            initiator=initiator,
            promoted_entry=promoted_entry,
        )
        shell: str = environ.get("SHELL", "/bin/zsh")
        session_uuid: str = (
            hook_entry.uuid
            if hook_entry is not None
            else IdentityStore.new_id()
        )
        session_id, session_name = self._create_tmux_session(
            entries=entries,
            hook_entry=hook_entry,
            session_uuid=session_uuid,
            workdir=workdir,
            initial_command=initial_command,
        )
        self._apply_tmux_session_options(
            session_id=session_id,
            session_name=session_name,
        )
        pane_pid: int = self.pane_pid(session=session_name)
        process_identity: ProcessIdentity = ProcessIdentity.capture(
            pid=pane_pid if pane_pid > 0 else getpid(),
        )
        host_id: str = self._identity.host_id()
        agent, agent_session = self._resolve_agent_metadata(
            identity=identity,
            hook_entry=hook_entry,
            initiator=initiator,
            workdir=workdir,
        )
        is_agent: bool = initiator == "agent" or hook_entry is not None
        base: SessionEntry = hook_entry or SessionEntry(
            id=session_id,
            command=f"district {session_id}",
            session=session_name,
            created_at=datetime.now(tz=UTC).isoformat(),
            initiator=initiator,
            invocation=join(split_command=("district", *initial_command)),
            surface=RuntimePlatform.surface(),
            editor=RuntimePlatform.editor(),
            workspace=environ.get("DISTRICT_WORKSPACE", workdir),
            attribution=environ.get(
                "DISTRICT_ATTRIBUTION",
                ("environment" if is_agent else "user"),
            ),
            agent_state="IDLE",
        )
        entry: SessionEntry = SessionEntry(
            id=session_id,
            command=f"district {session_id}",
            session=session_name,
            created_at=base.created_at or datetime.now(tz=UTC).isoformat(),
            initiator=base.initiator or initiator,
            pid=process_identity.pid,
            parent_pid=getppid(),
            hostname=node(),
            cwd=workdir,
            shell_location=shell,
            term=environ.get("TERM", ""),
            terminal_program=environ.get("TERM_PROGRAM", ""),
            tty=environ.get("TTY", ""),
            invocation=(
                base.invocation
                or join(split_command=("district", *initial_command))
            ),
            initial_command=join(split_command=initial_command),
            agent=agent if is_agent else "",
            agent_session=agent_session if is_agent else "",
            backend="tmux",
            operating_system=runtime.os,
            architecture=runtime.architecture,
            surface=base.surface or RuntimePlatform.surface(),
            editor=base.editor or RuntimePlatform.editor(),
            workspace=base.workspace or workdir,
            attribution=base.attribution
            or ("environment" if is_agent else "user"),
            reconnectable=True,
            last_activity_at=datetime.now(tz=UTC).isoformat(),
            uuid=session_uuid,
            host_id=host_id,
            process_started_token=process_identity.started_token,
            agent_state=base.agent_state or "IDLE",
            current_command=base.current_command,
            current_command_id=base.current_command_id,
        )
        self.configure_tmux(entry=entry)
        if hook_entry is not None:
            self.repository.remove(session_id=hook_entry.id)
        self.repository.add(entry=entry)
        self.recorder.record(
            event=DistrictEvent.create(
                event_type=EventTypes.session_created,
                host_id=host_id,
                details=EventDetails(
                    session_uuid=session_uuid,
                    session_id=session_id,
                    agent=entry.agent,
                    agent_session=entry.agent_session,
                    state=entry.agent_state,
                    cwd=entry.cwd,
                    surface=entry.surface,
                    editor=entry.editor,
                ),
            ),
        )
        return entry

    def ensure_agent(self, *, initial_command: tuple[str, ...] = ()) -> int:
        """Attach to the newest live agent session, creating one if needed.

        Args:
            initial_command: Initial command.

        Returns:
            Backend exit status.

        """
        identity: AgentIdentity | None = AgentIdentity.from_environment()
        agent: str = identity.agent if identity else ""
        agent_session: str = identity.session if identity else ""
        agents: list[SessionEntry] = [
            entry
            for entry in self.reconcile()
            if entry.initiator == "agent"
            and (not agent or entry.agent == agent)
            and (not agent_session or entry.agent_session == agent_session)
        ]
        if not agents:
            return self.create(
                initial_command=initial_command,
                initiator="agent",
            )
        entry: SessionEntry = max(agents, key=attrgetter("created_at"))
        _ = stdout.write(
            f"District session {entry.id}\n"
            f"Attach elsewhere with: district {entry.id}\n",
        )
        if entry.backend == "conpty":
            if initial_command:
                _ = self.execute(
                    session_id=entry.id,
                    command=join(split_command=initial_command),
                )
            return ConPtyClient(home=self.repository.home).attach(
                session_uuid=entry.uuid,
            )
        if initial_command and self.pane_is_shell(session=entry.session):
            _ = run(
                args=(
                    "tmux",
                    "send-keys",
                    "-t",
                    entry.session,
                    "-l",
                    "--",
                    join(split_command=initial_command),
                ),
                check=True,
            )
            _ = run(
                args=("tmux", "send-keys", "-t", entry.session, "Enter"),
                check=True,
            )
        return run(
            args=("tmux", "attach-session", "-t", entry.session),
            check=False,
        ).returncode

    def attach(self, *, session_id: str) -> int:
        """Attach the current terminal to an existing district session.

        Args:
            session_id: Public session identifier.

        Returns:
            Backend exit status.

        """
        entry: SessionEntry = self._require_entry(session_id=session_id)
        if entry.backend == "hook":
            if RuntimePlatform.detect().backend != "tmux":
                return 2
            entry = self.spawn(
                initiator=entry.initiator or "agent",
                cwd=entry.cwd or entry.workspace,
                agent_identity=AgentIdentity(
                    agent=entry.agent,
                    session=entry.agent_session,
                    source=entry.attribution or "hook",
                ),
                promoted_entry=entry,
            )
        self.recorder.record(
            event=DistrictEvent.create(
                event_type=EventTypes.session_attached,
                host_id=(entry.host_id or self._identity.host_id()),
                details=EventDetails(
                    session_uuid=entry.uuid,
                    session_id=entry.id,
                    agent=entry.agent,
                    agent_session=entry.agent_session,
                    state=entry.agent_state,
                    cwd=entry.cwd,
                    surface=entry.surface,
                    editor=entry.editor,
                ),
            ),
        )
        if entry.backend == "conpty":
            return ConPtyClient(home=self.repository.home).attach(
                session_uuid=entry.uuid,
            )
        self.configure_tmux(entry=entry)
        return run(
            args=("tmux", "attach-session", "-t", entry.session),
            check=False,
        ).returncode

    def kill(self, *, session_id: str) -> None:
        """Destroy one session and remove its persisted session row.

        Args:
            session_id: Public session identifier.

        """
        entry: SessionEntry = self._require_entry(session_id=session_id)
        try:
            if entry.backend == "conpty":
                _ = ConPtyClient(home=self.repository.home).kill(
                    session_uuid=entry.uuid,
                )
            else:
                _ = run(
                    args=("tmux", "kill-session", "-t", entry.session),
                    check=True,
                )
        finally:
            self.repository.remove(session_id=entry.id)
            self.recorder.record(
                event=DistrictEvent.create(
                    event_type=EventTypes.session_exited,
                    host_id=(entry.host_id or self._identity.host_id()),
                    details=EventDetails(
                        session_uuid=entry.uuid,
                        session_id=entry.id,
                        agent=entry.agent,
                        agent_session=entry.agent_session,
                        state="DEAD",
                        cwd=entry.cwd,
                        surface=entry.surface,
                        editor=entry.editor,
                    ),
                ),
            )

    def send(
        self,
        *,
        session_id: str,
        text: str = "",
        keys: tuple[str, ...] = (),
    ) -> None:
        """Inject literal input and key presses into a session pane.

        Args:
            session_id: Public session identifier.
            text: Literal text typed into the pane.
            keys: Key names pressed after the text.

        Raises:
            RuntimeError: When the backend cannot accept input.
            ValueError: When a key name is not sendable.

        """
        rejected: tuple[str, ...] = tuple(
            key for key in keys if not KeyGrammar.accepts(key=key)
        )
        if rejected:
            msg: str = f"Unsupported key name: {rejected[0]!r}."
            raise ValueError(msg)
        entry: SessionEntry = self._require_entry(session_id=session_id)
        if entry.backend != "tmux":
            msg = "Input injection only supports tmux sessions."
            raise RuntimeError(msg)
        if text:
            _ = run(
                args=(
                    "tmux",
                    "send-keys",
                    "-t",
                    entry.session,
                    "-l",
                    "--",
                    text,
                ),
                check=True,
            )
        for key in keys:
            _ = run(
                args=("tmux", "send-keys", "-t", entry.session, key),
                check=True,
            )

    def execute(self, *, session_id: str, command: str) -> ExecResult:
        """Run one shell command inside a persistent session and capture it.

        Args:
            session_id: Public session identifier.
            command: Shell command.

        Returns:
            Captured command result.

        Raises:
            TimeoutError: When execution exceeds the configured timeout.
            KeyError: When the session disappears during execution.

        """
        context: _ExecutionContext = self._start_execute(
            session_id=session_id,
            command=command,
        )
        if context.entry.backend == "conpty":
            conpty_result: ExecResult = self._execute_conpty_io(
                entry=context.entry,
                command=command,
            )
            return self._complete_execute(
                context=context,
                result=conpty_result,
            )
        token: str = token_hex(nbytes=Constants.id_bytes)
        start_marker: str = f"__DISTRICT_START_{token}__"
        end_marker: str = f"__DISTRICT_END_{token}__"
        line: str = (
            f"echo {start_marker}; {command}; "
            "__district_rc=$?; "
            f"echo {end_marker}:$__district_rc"
        )
        try:
            _ = run(
                args=(
                    "tmux",
                    "send-keys",
                    "-t",
                    context.entry.session,
                    "-l",
                    "--",
                    line,
                ),
                check=True,
            )
            _ = run(
                args=(
                    "tmux",
                    "send-keys",
                    "-t",
                    context.entry.session,
                    "Enter",
                ),
                check=True,
            )
            deadline: float = monotonic() + Constants.exec_timeout_seconds
            while monotonic() < deadline:
                captured: str = run(
                    args=(
                        "tmux",
                        "capture-pane",
                        "-t",
                        context.entry.session,
                        "-p",
                        "-J",
                        "-S",
                        "-",
                    ),
                    check=True,
                    capture_output=True,
                ).stdout
                parsed_result: ExecResult | None = self.parse_exec(
                    captured=captured,
                    start=start_marker,
                    end=end_marker,
                )
                if parsed_result is not None:
                    return self._complete_execute(
                        context=context,
                        result=parsed_result,
                    )
                sleep(Constants.exec_poll_seconds)
        except CalledProcessError:
            if self.tmux_state(session=context.entry.session) != "absent":
                raise
            raise KeyError(session_id) from None
        msg: str = f"Command in district session {session_id} timed out."
        raise TimeoutError(msg)

    def cleanup(self, *, session_id: str) -> None:
        """Remove lifecycle metadata after the session shell exits.

        Args:
            session_id: Public session identifier.

        """
        entry: SessionEntry | None = next(
            (item for item in self.repository.read() if item.id == session_id),
            None,
        )
        if entry is None or self.tmux_state(session=entry.session) != "absent":
            return
        self.repository.remove(session_id=session_id)

    def list_entries(self) -> tuple[SessionEntry, ...]:
        """Return all currently live registered sessions.

        Returns:
            Live session entries.

        """
        return self.reconcile()

    def reconcile(self) -> tuple[SessionEntry, ...]:
        """Reconcile canonical state against live backend/process identity.

        Returns:
            Live canonical session entries.

        """
        current: tuple[SessionEntry, ...] = self.repository.read()
        live: list[SessionEntry] = []
        stale: list[SessionEntry] = []
        for entry in current:
            alive: bool = self.entry_alive(entry=entry)
            (live if alive else stale).append(entry)
        result: tuple[SessionEntry, ...] = tuple(live)
        for entry in result:
            descendants: tuple[ProcessNode, ...] = (
                ProcessInspector.descendants(root_pid=entry.pid)
                if entry.pid > 0
                else ()
            )
            self.repository.database.observe_processes(
                session_uuid=entry.uuid,
                processes=tuple(
                    (
                        process.pid,
                        process.started_token,
                        entry.current_command_id,
                    )
                    for process in descendants
                ),
            )
        if result != current:
            self.repository.replace(entries=result)
        for entry in stale:
            self.recorder.record(
                event=DistrictEvent.create(
                    event_type=EventTypes.session_stale,
                    host_id=(entry.host_id or self._identity.host_id()),
                    details=EventDetails(
                        session_uuid=entry.uuid,
                        session_id=entry.id,
                        agent=entry.agent,
                        agent_session=entry.agent_session,
                        state="STALE",
                        cwd=entry.cwd,
                        surface=entry.surface,
                        editor=entry.editor,
                    ),
                ),
            )
        return result

    def status(self, *, session_id: str) -> SessionEntry:
        """Return metadata for one live session.

        Args:
            session_id: Public session identifier.

        Returns:
            Live session entry.

        """
        return self._require_entry(session_id=session_id)

    def create_conpty(
        self,
        *,
        initial_command: tuple[str, ...],
        initiator: str,
    ) -> int:
        """Create a daemon-owned persistent Windows PowerShell ConPTY.

        Args:
            initial_command: Initial command.
            initiator: Session initiator.

        Returns:
            Backend exit status.

        """
        if not DaemonControl.start(home=self.repository.home):
            return 127
        entries: tuple[SessionEntry, ...] = self.reconcile()
        session_id: str = self.new_id(entries=entries)
        session_uuid: str = IdentityStore.new_id()
        runtime: RuntimePlatform = RuntimePlatform.detect()
        agent_identity: AgentIdentity | None = AgentIdentity.from_environment()
        client: ConPtyClient = ConPtyClient(home=self.repository.home)
        info: ConPtyInfo = client.create(
            session_uuid=session_uuid,
            cwd=str(object=Path.cwd()),
            command=("powershell.exe", "-NoLogo"),
        )
        identity: ProcessIdentity = ProcessIdentity.capture(pid=info.pid)
        entry: SessionEntry = SessionEntry(
            id=session_id,
            command=f"district {session_id}",
            session=session_uuid,
            created_at=datetime.now(tz=UTC).isoformat(),
            initiator=initiator,
            pid=info.pid,
            parent_pid=getpid(),
            hostname=node(),
            cwd=str(object=Path.cwd()),
            shell_location="powershell.exe",
            term=environ.get("TERM", ""),
            terminal_program=environ.get("TERM_PROGRAM", ""),
            tty="",
            invocation=join(split_command=("district", *initial_command)),
            initial_command=join(split_command=initial_command),
            agent=(
                agent_identity.agent
                if agent_identity and initiator == "agent"
                else ""
            ),
            agent_session=(
                agent_identity.session
                if agent_identity and initiator == "agent"
                else ""
            ),
            backend="conpty",
            operating_system=runtime.os,
            architecture=runtime.architecture,
            surface=RuntimePlatform.surface(),
            editor=RuntimePlatform.editor(),
            workspace=environ.get(
                "DISTRICT_WORKSPACE",
                str(object=Path.cwd()),
            ),
            attribution=environ.get(
                "DISTRICT_ATTRIBUTION",
                ("environment" if initiator == "agent" else "user"),
            ),
            reconnectable=True,
            last_activity_at=datetime.now(tz=UTC).isoformat(),
            uuid=session_uuid,
            host_id=self._identity.host_id(),
            process_started_token=(identity.started_token),
            agent_state="IDLE",
        )
        self.repository.add(entry=entry)
        self.recorder.record(
            event=DistrictEvent.create(
                event_type=EventTypes.session_created,
                host_id=entry.host_id,
                details=EventDetails(
                    session_uuid=entry.uuid,
                    session_id=entry.id,
                    agent=entry.agent,
                    agent_session=entry.agent_session,
                    state="IDLE",
                    cwd=entry.cwd,
                    surface=entry.surface,
                    editor=entry.editor,
                ),
            ),
        )
        _ = stdout.write(
            f"District session {session_id}\n"
            "Attach elsewhere with: "
            f"district {session_id}\n",
        )
        if initial_command:
            _ = self.execute(
                session_id=session_id,
                command=join(split_command=initial_command),
            )
        return client.attach(session_uuid=session_uuid)

    def entry_alive(self, *, entry: SessionEntry) -> bool:
        """Return whether one canonical session still has a live backend.

        Args:
            entry: Session entry.

        Returns:
            Whether the session is alive.

        """
        if entry.backend == "tmux":
            return self.tmux_state(session=entry.session) != "absent"
        if entry.backend == "conpty":
            try:
                return ConPtyClient(home=self.repository.home).alive(
                    session_uuid=entry.uuid,
                )
            except (ConnectionError, OSError, EOFError):
                return False
        if entry.backend == "hook":
            return entry.agent_state.upper() != "DEAD"
        try:
            identity: ProcessIdentity = ProcessIdentity.capture(pid=entry.pid)
        except OSError:
            return False
        return entry.pid > 0 and (
            not entry.process_started_token
            or identity.started_token == entry.process_started_token
        )

    @staticmethod
    def _tmux_menu_bindings() -> tuple[tuple[str, ...], ...]:
        """Return persistent right-click menu bindings with ``-O`` enabled.

        Returns:
            ``tmux bind-key`` argv tuples for pane and status-bar menus.

        """
        pane_menu: tuple[str, ...] = (
            "display-menu",
            "-O",
            "-T",
            "#[align=centre]District #{@district_id} (#{pane_id})",
            "-t",
            "=",
            "-x",
            "M",
            "-y",
            "M",
            "#{?selection_present,Copy Selection,}",
            "c",
            (
                "send-keys -X copy-pipe-no-clear pbcopy "
                "\\; send-keys -X stop-selection"
            ),
            "Paste",
            "v",
            (
                "copy-mode -q \\; "
                "run-shell 'pbpaste | tmux load-buffer - "
                "&& tmux paste-buffer -d'"
            ),
            "#{?selection_present,Clear Selection,}",
            "u",
            "send-keys -X clear-selection",
            "",
            "#{?#{m/r:(copy|view)-mode,#{pane_mode}},Go To Top,}",
            "<",
            "send-keys -X history-top",
            "#{?#{m/r:(copy|view)-mode,#{pane_mode}},Go To Bottom,}",
            ">",
            "send-keys -X history-bottom",
            "#{?#{m/r:(copy|view)-mode,#{pane_mode}},Exit Copy Mode,}",
            "q",
            "copy-mode -q",
            "",
            "#{?mouse_word,Copy Word #[underscore]#{=/9/...:mouse_word},}",
            "w",
            'set-buffer -w -- "#{q:mouse_word}"',
            "#{?mouse_line,Copy Line,}",
            "l",
            'set-buffer -w -- "#{q:mouse_line}"',
            "",
            "Horizontal Split",
            "h",
            "split-window -h",
            "Vertical Split",
            "s",
            "split-window -v",
            (
                "#{?#{>:#{window_panes},1},,-}"
                "#{?window_zoomed_flag,Unzoom,Zoom}"
            ),
            "z",
            "resize-pane -Z",
            "",
            "Detach",
            "d",
            "detach-client",
            "Kill District",
            "X",
            "kill-session",
        )
        return (
            ("tmux", "bind-key", "-T", "root", "MouseDown3Pane", *pane_menu),
            (
                "tmux",
                "bind-key",
                "-T",
                "copy-mode",
                "MouseDown3Pane",
                *pane_menu,
            ),
            (
                "tmux",
                "bind-key",
                "-T",
                "copy-mode-vi",
                "MouseDown3Pane",
                *pane_menu,
            ),
            (
                "tmux",
                "bind-key",
                "-T",
                "root",
                "MouseDown3StatusLeft",
                "display-menu",
                "-O",
                "-T",
                "#[align=centre]#{session_name}",
                "-t",
                "=",
                "-x",
                "M",
                "-y",
                "W",
                "Detach",
                "d",
                "detach-client",
                "New Window",
                "w",
                "new-window",
                "Kill District",
                "X",
                "kill-session",
            ),
        )

    @staticmethod
    def _history_environment(*, shell: str) -> str:
        """Return persistent-history defaults for the selected shell.

        Existing user values always win. Shells with their own automatic
        history configuration need no injected defaults.

        Args:
            shell: Interactive shell executable path.

        Returns:
            Shell fragment exporting history defaults, or an empty string.

        """
        size: int = Constants.history_size
        name: str = Path(shell).name
        if name == "zsh":
            return (
                'export HISTFILE="${HISTFILE:-${ZDOTDIR:-$HOME}/'
                '.zsh_history}"; '
                f'export HISTSIZE="${{HISTSIZE:-{size}}}"; '
                f'export SAVEHIST="${{SAVEHIST:-{size}}}"; '
            )
        if name == "bash":
            return (
                'export HISTFILE="${HISTFILE:-$HOME/.bash_history}"; '
                f'export HISTSIZE="${{HISTSIZE:-{size}}}"; '
                f'export HISTFILESIZE="${{HISTFILESIZE:-{size}}}"; '
            )
        return ""

    @staticmethod
    def _transcript_text(*, value: str) -> str:
        """Keep printable text and SGR styling while dropping control codes.

        Args:
            value: Raw terminal text that may contain control codes.

        Returns:
            Sanitized text preserving SGR color sequences.

        """
        return "".join(Constants.ansi_text.findall(string=value))

    @staticmethod
    def _resolve_hook_entry(
        *,
        entries: tuple[SessionEntry, ...],
        identity: AgentIdentity | None,
        initiator: str,
        promoted_entry: SessionEntry | None,
    ) -> SessionEntry | None:
        """Select a hook entry to promote into a tmux session when present.

        Args:
            entries: Existing live session entries.
            identity: Resolved agent identity.
            initiator: Session initiator kind.
            promoted_entry: Explicitly supplied hook entry to promote.

        Returns:
            Matching hook entry, or ``None``.

        """
        if promoted_entry is not None:
            return promoted_entry
        if initiator != "agent" or identity is None:
            return None
        return next(
            (
                item
                for item in entries
                if item.backend == "hook"
                and item.agent == identity.agent
                and item.agent_session == identity.session
            ),
            None,
        )

    @staticmethod
    def _apply_tmux_session_options(
        *,
        session_id: str,
        session_name: str,
    ) -> None:
        """Configure core lifecycle options and cleanup hook on a tmux session.

        Args:
            session_id: Public District session identifier.
            session_name: Backend tmux session name.

        """
        for name, value in (
            ("remain-on-exit", "off"),
            ("exit-empty", "on"),
            ("window-size", "latest"),
            ("mouse", "on"),
            ("history-limit", str(object=Constants.tmux_history_limit)),
        ):
            _ = run(
                args=("tmux", "set-option", "-t", session_name, name, value),
                check=True,
            )
        _ = run(
            args=(
                "tmux",
                "set-hook",
                "-t",
                session_name,
                "session-closed",
                (
                    f"run-shell '{quote(s=executable)} "
                    f"-m district --cleanup {session_id}'"
                ),
            ),
            check=True,
        )

    def _create_tmux_session(
        self,
        *,
        entries: tuple[SessionEntry, ...],
        hook_entry: SessionEntry | None,
        session_uuid: str,
        workdir: str,
        initial_command: tuple[str, ...],
    ) -> tuple[str, str]:
        """Allocate a unique ID and spawn the detached tmux session.

        Args:
            entries: Existing live session entries.
            hook_entry: Hook session being promoted, if any.
            session_uuid: Stable session UUID.
            workdir: Working directory for the pane.
            initial_command: Initial command tuple.

        Returns:
            Allocated public ``session_id`` and tmux ``session_name``.

        Raises:
            RuntimeError: When a unique session cannot be allocated.

        """
        shell: str = environ.get("SHELL", "/bin/zsh")
        if hook_entry is not None:
            stale_session: str = f"{Constants.session_prefix}{hook_entry.id}"
            if self.exists(session=stale_session):
                _ = run(
                    args=("tmux", "kill-session", "-t", stale_session),
                    check=False,
                )
        _ = run(
            args=(
                "tmux",
                "set-option",
                "-g",
                "history-limit",
                str(object=Constants.tmux_history_limit),
            ),
            check=False,
        )
        for attempt in range(Constants.create_attempts):
            session_id: str = (
                hook_entry.id
                if hook_entry is not None and attempt == 0
                else self.new_id(entries=entries)
            )
            session_name: str = f"{Constants.session_prefix}{session_id}"
            transcript_path, histfile_path = self._prepare_history(
                session_id=session_id,
                shell=shell,
            )
            startup_command: tuple[str, ...] = (
                ("cat", str(object=transcript_path))
                if transcript_path is not None and not initial_command
                else initial_command
            )
            environment_args: list[str] = [
                "-e",
                f"HOME={self.repository.home}",
                "-e",
                f"USERPROFILE={self.repository.home}",
            ]
            if histfile_path is not None:
                environment_args.extend(("-e", f"HISTFILE={histfile_path}"))
            created: CompletedProcess[str] = run(
                args=(
                    "tmux",
                    "new-session",
                    "-d",
                    *environment_args,
                    "-s",
                    session_name,
                    "-c",
                    workdir,
                    self.session_command(
                        session_id=session_id,
                        session_uuid=session_uuid,
                        initial_command=startup_command,
                    ),
                ),
                check=False,
            )
            if created.returncode == 0:
                return session_id, session_name
            if not self.exists(session=session_name):
                created.check_returncode()
        msg: str = "Could not allocate a unique district session id."
        raise RuntimeError(msg)

    def _resolve_agent_metadata(
        self,
        *,
        identity: AgentIdentity | None,
        hook_entry: SessionEntry | None,
        initiator: str,
        workdir: str,
    ) -> tuple[str, str]:
        """Resolve agent provider and session identifiers for a spawned shell.

        Args:
            identity: Environment or explicit agent identity.
            hook_entry: Hook session being promoted, if any.
            initiator: Session initiator kind.
            workdir: Working directory for database fallback lookup.

        Returns:
            Resolved ``(agent, agent_session)`` pair.

        """
        agent: str = (
            identity.agent
            if identity
            else (hook_entry.agent if hook_entry is not None else "")
        )
        agent_session: str = (
            identity.session
            if identity
            else (hook_entry.agent_session if hook_entry is not None else "")
        )
        if initiator == "agent" and (not agent or not agent_session):
            context: tuple[str, str] | None = (
                self.repository.database.agent_context(workspace=workdir)
            )
            if context is not None:
                agent = agent or context[0]
                agent_session = agent_session or context[1]
        return agent, agent_session

    def _prepare_history(
        self,
        *,
        session_id: str,
        shell: str,
    ) -> tuple[Path | None, Path | None]:
        """Materialize visible transcript and shell history for a session.

        Args:
            session_id: Public District session identifier.
            shell: Interactive shell executable path.

        Returns:
            Transcript file path and shell HISTFILE path when history exists.

        """
        records: tuple[str, ...] = self.repository.database.command_transcript(
            session_id=session_id,
            limit=Constants.history_size,
        )
        if not records:
            return None, None
        blocks: list[str] = []
        commands: list[str] = []
        for payload in records:
            decoded: object = cast(typ="object", val=loads(s=payload))
            if not isinstance(decoded, dict):
                continue
            record: dict[str, object] = cast(
                typ="dict[str, object]",
                val=decoded,
            )
            stamp: object = record.get("started_at", "")
            command: object = record.get("command", "")
            output: object = record.get("output", "")
            time_text: str = (
                stamp[Constants.iso_time_start : Constants.iso_time_end]
                if isinstance(stamp, str)
                and len(stamp) >= Constants.iso_time_end
                else ""
            )
            command_text: str = (
                self._transcript_text(value=command)
                if isinstance(command, str)
                else ""
            )
            output_text: str = (
                self._transcript_text(value=output)
                if isinstance(output, str)
                else ""
            )
            if command_text:
                commands.append(command_text)
            line: str = (
                f"\x1b[2m{time_text}\x1b[0m  "
                f"\x1b[36m$\x1b[0m \x1b[1m{command_text}\x1b[0m"
                if time_text
                else f"\x1b[36m$\x1b[0m \x1b[1m{command_text}\x1b[0m"
            )
            blocks.append(f"{line}\n{output_text}" if output_text else line)
        if not blocks:
            return None, None
        history_dir: Path = (
            self.repository.home
            / Constants.config_directory_name
            / "history"
            / session_id
        )
        history_dir.mkdir(parents=True, exist_ok=True)
        transcript_path: Path = history_dir / "transcript.ansi"
        _ = transcript_path.write_text(
            data="\n".join(blocks) + "\n",
            encoding="utf-8",
        )
        shell_name: str = Path(shell).name
        histfile_name: str = (
            ".bash_history" if shell_name == "bash" else ".zsh_history"
        )
        histfile_path: Path = history_dir / histfile_name
        formatted_commands: list[str] = [
            item.replace("\n", "\\\n") if shell_name == "zsh" else item
            for item in commands
        ]
        _ = histfile_path.write_text(
            data="\n".join(formatted_commands) + "\n",
            encoding="utf-8",
        )
        return transcript_path, histfile_path

    def _execute_conpty_io(
        self,
        *,
        entry: SessionEntry,
        command: str,
    ) -> ExecResult:
        """Execute one command through the daemon-owned PowerShell ConPTY.

        Args:
            entry: Session entry.
            command: Command to execute.

        Returns:
            Captured command result.

        Raises:
            TimeoutError: When execution exceeds the configured timeout.

        """
        client: ConPtyClient = ConPtyClient(home=self.repository.home)
        token: str = token_hex(nbytes=Constants.id_bytes)
        start_marker: str = f"__DISTRICT_START_{token}__"
        end_marker: str = f"__DISTRICT_END_{token}__"
        baseline: str = client.output(session_uuid=entry.uuid)
        line: str = (
            f"Write-Output '{start_marker}'; "
            f"& {{ {command} }}; "
            "$__district_rc=$LASTEXITCODE; "
            "if ($null -eq $__district_rc) "
            "{ $__district_rc=0 }; "
            f"Write-Output "
            f"'{end_marker}:'$__district_rc`r`n"
        )
        _ = client.write(session_uuid=entry.uuid, text=line)
        deadline: float = monotonic() + Constants.exec_timeout_seconds
        while monotonic() < deadline:
            output: str = client.output(session_uuid=entry.uuid)
            captured: str = output.removeprefix(baseline)
            parsed_result: ExecResult | None = self.parse_exec(
                captured=captured,
                start=start_marker,
                end=end_marker,
            )
            if parsed_result is not None:
                return parsed_result
            sleep(Constants.exec_poll_seconds)
        msg: str = f"Command in district session {entry.id} timed out."
        raise TimeoutError(msg)

    def _complete_execute(
        self,
        *,
        context: _ExecutionContext,
        result: ExecResult,
    ) -> ExecResult:
        """Persist common completion state for every persistent backend.

        Args:
            context: Active command execution metadata.
            result: Captured execution result.

        Returns:
            Captured execution result.

        """
        finished_at: datetime = datetime.now(tz=UTC)
        idle_entry: SessionEntry = replace(
            context.active_entry,
            current_command="",
            current_command_id="",
            agent_state="IDLE",
            last_activity_at=finished_at.isoformat(),
        )
        _ = self.repository.update(
            transform=lambda entries: tuple(
                (idle_entry if item.id == context.entry.id else item)
                for item in entries
            ),
        )
        duration: float = (finished_at - context.started_at).total_seconds()
        self.repository.database.command_finished(
            command_id=context.command_id,
            finished_at=finished_at.isoformat(),
            exit_code=result.exit_status,
            duration_seconds=duration,
        )
        self.recorder.record(
            event=DistrictEvent.create(
                event_type=EventTypes.command_finished,
                host_id=(context.entry.host_id or self._identity.host_id()),
                details=EventDetails(
                    session_uuid=context.entry.uuid,
                    session_id=context.entry.id,
                    command_id=context.command_id,
                    agent=context.entry.agent,
                    agent_session=(context.entry.agent_session),
                    state="IDLE",
                    cwd=context.entry.cwd,
                    command=context.command,
                    exit_code=result.exit_status,
                    duration_seconds=duration,
                    surface=context.entry.surface,
                    editor=context.entry.editor,
                ),
            ),
        )
        return result

    def _start_execute(
        self,
        *,
        session_id: str,
        command: str,
    ) -> _ExecutionContext:
        """Persist command-start state shared by every backend.

        Args:
            session_id: Public session identifier.
            command: Command to execute.

        Returns:
            Active execution context.

        """
        entry: SessionEntry = self._require_entry(session_id=session_id)
        started_at: datetime = datetime.now(tz=UTC)
        command_id: str = IdentityStore.new_id()
        persisted_command: str = Redactor.redact(value=command)
        active_entry: SessionEntry = replace(
            entry,
            current_command=persisted_command,
            current_command_id=command_id,
            agent_state="EXECUTING",
            last_activity_at=started_at.isoformat(),
        )
        _ = self.repository.update(
            transform=lambda entries: tuple(
                (active_entry if item.id == session_id else item)
                for item in entries
            ),
        )
        host_id: str = entry.host_id or self._identity.host_id()
        self.repository.database.command_started(
            command_id=command_id,
            session_uuid=entry.uuid,
            session_id=entry.id,
            host_id=host_id,
            agent=entry.agent,
            agent_session=entry.agent_session,
            surface=entry.surface,
            editor=entry.editor,
            command=persisted_command,
            cwd=entry.cwd,
            started_at=started_at.isoformat(),
        )
        self.recorder.record(
            event=DistrictEvent.create(
                event_type=EventTypes.command_started,
                host_id=host_id,
                details=EventDetails(
                    session_uuid=entry.uuid,
                    session_id=entry.id,
                    command_id=command_id,
                    agent=entry.agent,
                    agent_session=entry.agent_session,
                    state="EXECUTING",
                    cwd=entry.cwd,
                    command=persisted_command,
                    surface=entry.surface,
                    editor=entry.editor,
                ),
            ),
        )
        return _ExecutionContext(
            entry=entry,
            active_entry=active_entry,
            command_id=command_id,
            command=persisted_command,
            started_at=started_at,
        )

    def _require_entry(self, *, session_id: str) -> SessionEntry:
        """Resolve one live entry.

        Args:
            session_id: Public session identifier.

        Returns:
            Live session entry.

        Raises:
            KeyError: When the session does not exist.

        """
        for entry in self.reconcile():
            if session_id in (entry.id, entry.session):
                return entry
        raise KeyError(session_id)


def default_service() -> District:
    """Build the command-line service from the current environment.

    Returns:
        Configured District Terminal service.

    """
    return District(
        repository=SessionRepository(
            home=Path(environ.get("HOME", str(object=Path.home()))),
        ),
    )
