"""Record normalized embedded-agent activity in District's session model."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from secrets import token_hex
from typing import TYPE_CHECKING

from district.core import SessionRepository
from district.events import DistrictEvent, EventDetails, EventTypes
from district.identity import IdentityStore
from district.models import SessionEntry
from district.privacy import Redactor
from district.recorder import EventRecorder
from district.runtime import RuntimePlatform

if TYPE_CHECKING:
    from pathlib import Path

    from hook_shipyard.events import NativeEvent


def record_cursor(*, home: Path, event: NativeEvent) -> None:
    """Record embedded activity without learning the provider's JSON schema.

    Args:
        home: District state owner.
        event: Normalized lifecycle event.

    """
    repository: SessionRepository = SessionRepository(home=home)
    entries: tuple[SessionEntry, ...] = repository.read()
    entry: SessionEntry | None = next(
        (
            item
            for item in entries
            if item.agent == event.provider
            and item.agent_session == event.session
        ),
        None,
    )
    now: str = datetime.now(tz=UTC).isoformat()
    if entry is None:
        runtime: RuntimePlatform = RuntimePlatform.detect()
        reserved: set[str] = {item.id for item in entries}
        identifier: str = token_hex(nbytes=3)
        while identifier in reserved:
            identifier = token_hex(nbytes=3)
        entry = SessionEntry(
            id=identifier,
            command="",
            session="",
            created_at=now,
            initiator="agent",
            cwd=event.workspace,
            shell_location=runtime.shell_location,
            invocation="cursor-hook",
            agent=event.provider,
            agent_session=event.session,
            backend="hook",
            operating_system=runtime.os,
            architecture=runtime.architecture,
            surface="cursor-embedded",
            editor="cursor",
            workspace=event.workspace,
            attribution="cursor-native-hook",
            reconnectable=False,
            last_activity_at=now,
            uuid=IdentityStore.new_id(),
            host_id=IdentityStore(home=home).host_id(),
            agent_state="IDLE",
        )
        repository.add(entry=entry)
    states: dict[str, str] = {
        "start": "IDLE",
        "before_tool": "EXECUTING",
        "after_tool": "IDLE",
        "thinking": "THINKING",
        "response": "IDLE",
        "stop": "WAITING_FOR_USER",
        "end": "DEAD",
    }
    state: str = states.get(event.phase, entry.agent_state)
    command: str = Redactor.redact(value=event.command)
    updated: SessionEntry = replace(
        entry,
        workspace=event.workspace or entry.workspace,
        cwd=event.workspace or entry.cwd,
        last_activity_at=now,
        agent_state=state,
        current_command=command if state == "EXECUTING" else "",
    )
    _ = repository.update(
        transform=lambda values: tuple(
            updated if item.id == updated.id else item for item in values
        ),
    )
    event_type: str = {
        "before_tool": EventTypes.command_started,
        "after_tool": EventTypes.command_finished,
    }.get(event.phase, EventTypes.agent_state)
    EventRecorder(home=home).record(
        event=DistrictEvent.create(
            event_type=event_type,
            host_id=updated.host_id,
            details=EventDetails(
                session_uuid=updated.uuid,
                session_id=updated.id,
                agent=updated.agent,
                agent_session=updated.agent_session,
                state=state,
                cwd=updated.cwd,
                command=command,
                surface=updated.surface,
                editor=updated.editor,
            ),
        ),
    )
