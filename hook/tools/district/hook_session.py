# Copyright (c) 2026 Project contributors.
"""Hook-backed sessions for agents whose shells District cannot own."""

from __future__ import annotations

from contextlib import suppress
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from secrets import token_hex
from typing import TYPE_CHECKING, Final

from district.agent_identity import AgentIdentity
from district.core import District, SessionRepository
from district.identity import IdentityStore
from district.lifecycle import CommandLifecycle
from district.models import SessionEntry
from district.privacy import Redactor
from district.process import run
from district.runtime import RuntimePlatform
from district.storage import DistrictDatabase

if TYPE_CHECKING:
    from collections.abc import Mapping
    from subprocess import CompletedProcess

    from district.json_config import JsonValue


class Constants:
    """Group hook-session constants.

    Attributes:
        backend: Backend label of non-reconnectable hook sessions.
        id_bytes: Random bytes used for a short session identifier.
        failure_exit: Exit code recorded for a failed tool call.
        output_limit: Most characters of one command's output kept; the end
            is kept, since that is where a failure is reported.
        output_keys: Tool-response fields that carry text, in display order.

    """

    backend: Final[str] = "hook"
    id_bytes: Final[int] = 3
    failure_exit: Final[int] = 1
    output_limit: Final[int] = 65_536
    output_keys: Final[tuple[str, ...]] = ("stdout", "stderr")


class HookSessions:
    """Record provider-native tool activity as an observable session.

    Claude Code and Devin execute shell commands in their own non-interactive
    processes, so there is no PTY to reconnect to. A hook session still gives
    those executions one honest identity: provider, provider session,
    workspace, state, and command history.
    """

    @classmethod
    def command_finished(
        cls,
        *,
        home: Path,
        entry: SessionEntry,
        tool_use_id: str,
        failed: bool,
        response: Mapping[str, JsonValue] | None = None,
    ) -> None:
        """Record completion of a provider shell tool call.

        Args:
            home: District home directory.
            entry: Hook session owning the command.
            tool_use_id: Identifier given to :meth:`command_started`.
            failed: Whether the provider reported the call as failed.
            response: Provider tool response, read for an explicit exit code.

        """
        exit_code: int = Constants.failure_exit if failed else 0
        for key in ("exit_code", "exitCode", "returncode"):
            value: JsonValue = (response or {}).get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                exit_code = value
                break
        output: str = cls.output_of(response=response)
        CommandLifecycle(home=home).finish(
            session_id=entry.id,
            command_id=tool_use_id,
            exit_code=exit_code,
            output=output,
        )
        if output:
            cls._mirror_pane(
                entry=entry,
                text=f"{Redactor.redact(value=output)}\r\n",
            )

    @classmethod
    def command_started(
        cls,
        *,
        home: Path,
        entry: SessionEntry,
        tool_use_id: str,
        command: str,
        cwd: str,
    ) -> None:
        """Record the start of a provider shell tool call.

        Args:
            home: District home directory.
            entry: Hook session owning the command.
            tool_use_id: Provider tool-use identifier, correlating the
                later completion hook.
            command: Shell command.
            cwd: Working directory.

        """
        _ = CommandLifecycle(home=home).start(
            session_id=entry.id,
            command=command,
            cwd=cwd or entry.cwd or str(object=Path.cwd()),
            command_id=tool_use_id,
        )
        stamp: str = datetime.now(tz=UTC).isoformat()[11:19]
        redacted: str = Redactor.redact(value=command)
        cls._mirror_pane(
            entry=entry,
            text=(
                f"\r\x1b[K\x1b[2m{stamp}\x1b[0m  "
                f"\x1b[36m$\x1b[0m \x1b[1m{redacted}\x1b[0m\r\n"
            ),
        )

    @classmethod
    def ensure(
        cls,
        *,
        home: Path,
        agent: str,
        agent_session: str,
        workspace: str,
        create: bool = True,
    ) -> SessionEntry | None:
        """Return the hook session for a provider session, creating it.

        Args:
            home: District home directory.
            agent: Canonical provider identifier.
            agent_session: Provider session identifier.
            workspace: Working directory reported by the provider.
            create: Whether a missing session may be created.

        Returns:
            The session, or None when absent and ``create`` is false.

        """
        found: list[SessionEntry] = []
        now: str = datetime.now(tz=UTC).isoformat()
        runtime: RuntimePlatform = RuntimePlatform.detect()
        identity: IdentityStore = IdentityStore(home=home)
        host_id: str = identity.host_id()
        database: DistrictDatabase = DistrictDatabase(home=home)
        durable_identity: tuple[str, str] | None = (
            database.latest_agent_identity(
                agent=agent,
                agent_session=agent_session,
            )
        )

        def transform(
            entries: tuple[SessionEntry, ...],
        ) -> tuple[SessionEntry, ...]:
            """Add or refresh the matching hook session atomically.

            Args:
                entries: Current canonical sessions.

            Returns:
                Sessions including the hook session.

            """
            existing: SessionEntry | None = next(
                (
                    item
                    for item in sorted(
                        entries,
                        key=lambda candidate: candidate.reconnectable,
                        reverse=True,
                    )
                    if item.agent == agent
                    and item.agent_session == agent_session
                    and item.agent_state.upper() != "DEAD"
                ),
                None,
            )
            if existing is not None:
                refreshed: SessionEntry = replace(
                    existing,
                    cwd=workspace or existing.cwd,
                    workspace=workspace or existing.workspace,
                    last_activity_at=now,
                )
                found.append(refreshed)
                return tuple(
                    refreshed if item.id == existing.id else item
                    for item in entries
                )
            if not create:
                return entries
            reserved: frozenset[str] = frozenset(item.id for item in entries)
            short_id: str = durable_identity[0] if durable_identity else ""
            while short_id in reserved:
                short_id = token_hex(nbytes=Constants.id_bytes)
            if not short_id:
                short_id = token_hex(nbytes=Constants.id_bytes)
            created: SessionEntry = SessionEntry(
                id=short_id,
                command=f"district {short_id}",
                session="",
                created_at=now,
                initiator="agent",
                cwd=workspace,
                shell_location=runtime.shell_location,
                invocation=f"{agent}-hook",
                agent=agent,
                agent_session=agent_session,
                backend=Constants.backend,
                operating_system=runtime.os,
                architecture=runtime.architecture,
                surface=RuntimePlatform.surface(),
                editor=RuntimePlatform.editor(),
                workspace=workspace,
                attribution=f"{agent}-native-hook",
                reconnectable=False,
                last_activity_at=now,
                uuid=(
                    durable_identity[1]
                    if durable_identity is not None
                    else IdentityStore.new_id()
                ),
                host_id=host_id,
                agent_state="IDLE",
            )
            found.append(created)
            return (*entries, created)

        _ = database.update_sessions(transform=transform)
        if not found:
            return None
        resolved: SessionEntry = found[0]
        if create and resolved.backend == Constants.backend:
            resolved = cls.ensure_tmux(home=home, entry=resolved)
        return resolved

    @staticmethod
    def ensure_tmux(*, home: Path, entry: SessionEntry) -> SessionEntry:
        """Promote a hook session into a live tmux session when available.

        Args:
            home: District home directory.
            entry: Hook session entry.

        Returns:
            Promoted tmux session entry, or the original entry when
            unavailable.

        """
        if (
            entry.backend != Constants.backend
            or RuntimePlatform.detect().backend != "tmux"
        ):
            return entry
        with suppress(OSError, RuntimeError):
            return District(repository=SessionRepository(home=home)).spawn(
                initiator=entry.initiator or "agent",
                cwd=entry.cwd or entry.workspace,
                agent_identity=AgentIdentity(
                    agent=entry.agent,
                    session=entry.agent_session,
                    source=entry.attribution or "hook",
                ),
                promoted_entry=entry,
            )
        return entry

    @staticmethod
    def pane_tty(*, entry: SessionEntry) -> str:
        """Return the writable PTY device path for a session's tmux pane.

        Args:
            entry: Session that may own a live tmux pane.

        Returns:
            Device path under ``/dev/``, or empty string when unavailable.

        """
        if entry.backend != "tmux":
            return ""
        session_name: str = entry.session or f"district-{entry.id}"
        with suppress(OSError, RuntimeError):
            result: CompletedProcess[str] = run(
                args=(
                    "tmux",
                    "display-message",
                    "-p",
                    "-t",
                    session_name,
                    "#{pane_tty}",
                ),
                check=False,
                capture_output=True,
            )
            tty_value: str = result.stdout.strip()
            if (
                result.returncode == 0
                and tty_value.startswith("/dev/")
                and Path(tty_value).exists()
            ):
                return tty_value
        return ""

    @staticmethod
    def output_of(*, response: Mapping[str, JsonValue] | None) -> str:
        """Extract the text a provider reported for a finished command.

        Args:
            response: Provider tool response.

        Returns:
            Standard output followed by standard error, limited to the last
            :attr:`Constants.output_limit` characters; empty when the
            provider reported none.

        """
        parts: list[str] = []
        for key in Constants.output_keys:
            value: JsonValue = (response or {}).get(key)
            if isinstance(value, str) and value:
                parts.append(value)
        return "\n".join(parts)[-Constants.output_limit :]

    @classmethod
    def _mirror_pane(cls, *, entry: SessionEntry, text: str) -> None:
        """Echo live hook command activity into an attached tmux pane TTY.

        Args:
            entry: Session that may own a live tmux pane.
            text: Formatted command or output text to write.

        """
        tty_value: str = cls.pane_tty(entry=entry)
        if not tty_value:
            return
        with (
            suppress(OSError),
            Path(tty_value).open(mode="wb", buffering=0) as handle,
        ):
            _ = handle.write(text.encode(encoding="utf-8"))
