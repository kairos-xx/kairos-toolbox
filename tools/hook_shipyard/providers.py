"""Keep provider schema differences outside every consuming tool."""

from pathlib import Path

from .models import Provider


def event_name(*, host: Provider, phase: str) -> str:
    """Map a common lifecycle phase to the host's actual native event.

    Args:
        host: Selected native provider contract.
        phase: Common lifecycle identifier documented in the package guide.

    Returns:
        Supported native event name.

    Raises:
        ValueError: When the phase has no supported native equivalent.

    """
    names: dict[str, str] = {
        "session_start": "SessionStart",
        "session_end": "SessionEnd",
        "before_tool": "PreToolUse",
        "after_tool": "PostToolUse",
        "prompt": "UserPromptSubmit",
        "stop": "Stop",
    }
    if host.name in {"cursor", "vscode"}:
        names = {
            "session_start": "sessionStart",
            "session_end": "sessionEnd",
            "before_tool": "preToolUse",
            "after_tool": "postToolUse",
            "prompt": "beforeSubmitPrompt"
            if host.name == "cursor"
            else "userPromptSubmitted",
            "stop": "stop" if host.name == "cursor" else "agentStop",
        }
    selected: str = names.get(phase, "")
    if selected not in host.events:
        msg: str = "Provider has no supported event for this lifecycle phase"
        raise ValueError(msg)
    return selected


def provider(*, name: str, project: bool = False) -> Provider:
    """Resolve a native configuration profile without touching user files.

    Args:
        name: claude-code, codex, cursor, devin, or vscode.
        project: Choose repository rather than user configuration paths.

    Returns:
        Native provider contract.

    Raises:
        ValueError: When no provider with this identifier exists.

    """
    common: frozenset[str] = frozenset(
        {
            "SessionStart",
            "SessionEnd",
            "UserPromptSubmit",
            "PreToolUse",
            "PostToolUse",
            "PermissionRequest",
            "Stop",
        },
    )
    match name:
        case "claude-code":
            return Provider(
                name=name,
                relative=Path(".claude/settings.json"),
                events=common
                | {
                    "PostToolUseFailure",
                    "StopFailure",
                    "Notification",
                    "SubagentStart",
                    "SubagentStop",
                    "PreCompact",
                    "PostCompact",
                },
            )
        case "codex":
            return Provider(
                name=name,
                relative=Path(".codex/hooks.json"),
                events=common
                | {
                    "PostToolUseFailure",
                    "SubagentStart",
                    "SubagentStop",
                    "PreCompact",
                    "Interrupt",
                },
                status_messages=True,
            )
        case "devin":
            return Provider(
                name=name,
                relative=Path(
                    ".devin/config.json"
                    if project
                    else ".config/devin/config.json",
                ),
                events=common | {"PostCompaction"},
            )
        case "cursor":
            return Provider(
                name=name,
                relative=Path(".cursor/hooks.json"),
                grouped=False,
                versioned=True,
                failure_policy=True,
                events=frozenset(
                    {
                        "sessionStart",
                        "sessionEnd",
                        "preToolUse",
                        "postToolUse",
                        "postToolUseFailure",
                        "subagentStart",
                        "subagentStop",
                        "beforeShellExecution",
                        "afterShellExecution",
                        "beforeMCPExecution",
                        "afterMCPExecution",
                        "beforeReadFile",
                        "afterFileEdit",
                        "beforeSubmitPrompt",
                        "preCompact",
                        "stop",
                        "afterAgentResponse",
                        "afterAgentThought",
                        "beforeTabFileRead",
                        "afterTabFileEdit",
                        "workspaceOpen",
                    },
                ),
            )
        case "vscode":
            return Provider(
                name=name,
                relative=Path(
                    ".github/hooks/kairos.json"
                    if project
                    else ".copilot/hooks/kairos.json",
                ),
                grouped=False,
                versioned=True,
                timeout_key="timeoutSec",
                matchers=False,
                events=frozenset(
                    {
                        "sessionStart",
                        "sessionEnd",
                        "userPromptSubmitted",
                        "preToolUse",
                        "postToolUse",
                        "preCompact",
                        "subagentStart",
                        "subagentStop",
                        "agentStop",
                    },
                ),
            )
        case _:
            msg: str = "Unknown hook provider"
            raise ValueError(msg)
