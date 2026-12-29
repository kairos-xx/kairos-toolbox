"""Translate normalized Hook Shipyard events into District session effects."""

from __future__ import annotations

from os import environ
from pathlib import Path
from shlex import quote
from typing import TYPE_CHECKING

from district.agent_identity import AgentIdentity
from district.identity import IdentityStore
from district.provider_state import ProviderState
from district.storage import DistrictDatabase
from hook_shipyard.events import NativeReply

from .cursor_state import record_cursor
from .hook_prompt import HookPrompt
from .hook_session import HookSessions

if TYPE_CHECKING:
    from district.models import SessionEntry
    from hook_shipyard.events import NativeEvent


class DistrictObserver:
    """Observe normalized events without parsing native provider protocols."""

    def __init__(self, *, home: Path) -> None:
        """Bind District state ownership.

        Args:
            home: Explicit District state owner.

        """
        self._home: Path = home

    def __call__(self, *, event: NativeEvent) -> NativeReply:
        """Update District state and return consumer-specific context.

        Args:
            event: Hook Shipyard-normalized event, including native identity.

        Returns:
            Context and explicit District environment variables.

        """
        if event.provider == "cursor":
            record_cursor(home=self._home, event=event)
            return NativeReply(
                variables={
                    "DISTRICT_AGENT": "cursor",
                    "DISTRICT_AGENT_SESSION": event.session,
                    "DISTRICT_AGENT_SURFACE": "cursor-embedded",
                    "DISTRICT_EDITOR": "cursor",
                },
            )
        workspace: str = event.workspace or str(object=Path.cwd())
        if event.provider == "devin":
            DistrictDatabase(home=self._home).set_agent_context(
                provider=event.provider,
                session_id=event.session,
                workspace=workspace,
            )
        entry: SessionEntry | None = HookSessions.ensure(
            home=self._home,
            agent=event.provider,
            agent_session=event.session,
            workspace=workspace,
            create=event.phase != "end",
        )
        self._command(event=event, entry=entry, workspace=workspace)
        ProviderState.record(
            home=self._home,
            agent=event.provider,
            agent_session=event.session,
            hook_event=event.name,
        )
        variables: dict[str, str] = self._variables(event=event, entry=entry)
        command: str | None = None
        if entry is not None and event.provider == "devin" and event.command:
            tty: str = HookSessions.pane_tty(entry=entry)
            if tty:
                command = (
                    f"{{ {event.command}\n}} > >(tee -a {quote(s=tty)}) "
                    f"2> >(tee -a {quote(s=tty)} >&2)"
                )
        return NativeReply(
            context=self._context(event=event, entry=entry),
            variables=variables,
            command=command,
        )

    @staticmethod
    def _variables(
        *,
        event: NativeEvent,
        entry: SessionEntry | None,
    ) -> dict[str, str]:
        """Select District attribution without encoding native hook responses.

        Args:
            event: Normalized native identity.
            entry: Matching District session.

        Returns:
            Environment additions for the native hook response writer.

        """
        native: str = {
            "claude-code": "CLAUDE_SESSION_ID",
            "codex": "CODEX_SESSION_ID",
            "devin": "DEVIN_SESSION_ID",
        }[event.provider]
        variables: dict[str, str] = {
            native: event.session,
            "DISTRICT_AGENT": event.provider,
            "DISTRICT_AGENT_SESSION": event.session,
        }
        if event.provider == "claude-code":
            identity: AgentIdentity | None = AgentIdentity.from_environment(
                environment={**environ, **variables},
            )
            if identity is not None:
                variables.update(identity.district_variables())
        if event.provider == "devin" and entry is not None:
            variables.update(
                {
                    "DISTRICT_SESSION_ID": entry.id,
                    "DISTRICT_SESSION_UUID": entry.uuid,
                },
            )
        return variables

    def _command(
        self,
        *,
        event: NativeEvent,
        entry: SessionEntry | None,
        workspace: str,
    ) -> None:
        """Record District command boundaries from normalized shell events.

        Args:
            event: Normalized lifecycle event.
            entry: Matching District session.
            workspace: Resolved workspace.

        """
        if entry is None or (
            event.provider == "claude-code" and event.tool != "Bash"
        ):
            return
        identifier: str = event.command_id
        if not identifier and event.phase != "before_tool":
            identifier = entry.current_command_id
        if event.phase == "before_tool" and event.command:
            if not identifier and event.provider == "devin":
                identifier = IdentityStore.new_id()
            if identifier:
                HookSessions.command_started(
                    home=self._home,
                    entry=entry,
                    tool_use_id=identifier,
                    command=event.command,
                    cwd=workspace,
                )
        elif event.phase in {"after_tool", "tool_failed"} and identifier:
            HookSessions.command_finished(
                home=self._home,
                entry=entry,
                tool_use_id=identifier,
                failed=event.phase == "tool_failed",
                response=event.response,
            )

    def _context(
        self,
        *,
        event: NativeEvent,
        entry: SessionEntry | None,
    ) -> str:
        """Render District context once at the appropriate session boundary.

        Args:
            event: Normalized lifecycle event.
            entry: Matching District session.

        Returns:
            District identity instructions or an empty string.

        """
        if entry is None:
            return ""
        if event.provider == "devin" and event.phase in {"start", "prompt"}:
            marker: Path = self._home / ".district/qr" / f"prompted-{entry.id}"
            if event.phase == "prompt" and marker.is_file():
                return ""
            marker.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            _ = marker.write_text(data=entry.id + "\n", encoding="utf-8")
        elif event.phase != "start":
            return ""
        return HookPrompt.render(home=self._home, entry=entry)
