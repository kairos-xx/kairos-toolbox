"""Normalize native agent lifecycle payloads for any hook consumer."""

from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .models import JsonObject, JsonValue


@dataclass(frozen=True, slots=True, kw_only=True)
class NativeEvent:
    """Carry provider-independent hook input without consumer dependencies.

    Attributes:
        provider: Native agent identifier.
        name: Original native event name.
        phase: Normalized lifecycle phase.
        session: Native session or conversation identifier.
        workspace: Preferred native workspace.
        tool: Native tool name.
        command: Shell command when supplied.
        command_id: Correlation identifier, including deterministic fallback.
        response: Native tool result, when present.
        description: Original tool input description.

    """

    provider: str
    name: str
    phase: str
    session: str
    workspace: str
    tool: str
    command: str
    command_id: str
    response: JsonObject | None
    description: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class NativeReply:
    """Describe a consumer's effects without prescribing native JSON shapes.

    Attributes:
        context: Optional context to append to the agent's prompt.
        variables: Explicit environment additions supplied by the consumer.
        command: Optional consumer-specific replacement shell command.

    """

    context: str = ""
    variables: dict[str, str] = field(default_factory=dict)
    command: str | None = None


def normalize(*, provider: str, payload: JsonObject) -> NativeEvent:
    """Decode native fields into one consumer-neutral lifecycle contract.

    Args:
        provider: Registered native provider.
        payload: Validated native JSON object.

    Returns:
        Normalized event, including empty identity for unscoped payloads.

    """
    name: str = scalar(value=payload.get("hook_event_name"))
    session: str = scalar(value=payload.get("session_id")) or scalar(
        value=payload.get("conversation_id"),
    )
    workspace: str = scalar(value=payload.get("cwd"))
    roots: JsonValue = payload.get("workspace_roots")
    if provider == "cursor" and isinstance(roots, list) and roots:
        workspace = scalar(value=roots[0]) or workspace
    tool_input: JsonValue = payload.get("tool_input")
    inputs: JsonObject = tool_input if isinstance(tool_input, dict) else {}
    command: str = (
        scalar(value=inputs.get("command"))
        or scalar(
            value=inputs.get("cmd"),
        )
        or scalar(value=payload.get("command"))
    )
    command_id: str = scalar(value=payload.get("tool_use_id"))
    if not command_id and command and provider == "codex":
        command_id = (
            "codex-"
            + sha256(
                string=f"{session}\0{command}".encode(),
            ).hexdigest()[:16]
        )
    response: JsonValue = payload.get("tool_response")
    return NativeEvent(
        provider=provider,
        name=name,
        phase=phase(name=name),
        session=session,
        workspace=workspace,
        tool=scalar(value=payload.get("tool_name", payload.get("toolName"))),
        command=command,
        command_id=command_id,
        response=response if isinstance(response, dict) else None,
        description=scalar(value=inputs.get("description")),
    )


def phase(*, name: str) -> str:
    """Map native event spelling without adding consumer behavior.

    Args:
        name: Native lifecycle event name.

    Returns:
        Stable semantic phase or the original unknown name.

    """
    names: dict[str, str] = {
        "SessionStart": "start",
        "sessionStart": "start",
        "SessionEnd": "end",
        "sessionEnd": "end",
        "PreToolUse": "before_tool",
        "preToolUse": "before_tool",
        "beforeShellExecution": "before_tool",
        "PostToolUse": "after_tool",
        "postToolUse": "after_tool",
        "afterShellExecution": "after_tool",
        "PostToolUseFailure": "tool_failed",
        "UserPromptSubmit": "prompt",
        "userPromptSubmitted": "prompt",
        "beforeSubmitPrompt": "prompt",
        "Stop": "stop",
        "stop": "stop",
        "agentStop": "stop",
        "afterAgentThought": "thinking",
        "afterAgentResponse": "response",
    }
    return names.get(name, name)


def scalar(*, value: JsonValue) -> str:
    """Convert native scalar fields without stringifying structured data.

    Args:
        value: Native JSON field.

    Returns:
        Scalar text or an empty string.

    """
    return (
        str(object=value) if isinstance(value, (str, bool, int, float)) else ""
    )
