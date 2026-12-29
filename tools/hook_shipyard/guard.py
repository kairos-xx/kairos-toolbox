"""Implement a standalone non-monitoring pre-tool policy for native hosts."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from json import dumps, loads
from sys import stdin, stdout
from typing import TYPE_CHECKING, Final, cast, final

from .providers import provider

if TYPE_CHECKING:
    from .models import JsonObject, JsonValue, Provider


@final
class Constants:
    """Bound policy input independently of any monitoring implementation.

    Attributes:
        request_bytes: Maximum JSON input bytes.
        reason: Fixed denial text, without reflecting sensitive input.

    """

    request_bytes: Final[int] = 1024 * 1024
    reason: Final[str] = "Tool is denied by the configured hook policy"


def check_tool(
    *,
    host: Provider,
    payload: JsonObject,
    blocked: frozenset[str],
) -> JsonObject:
    """Emit a native denial for an explicitly blocked tool identifier.

    Args:
        host: Native provider contract.
        payload: Pre-tool JSON object from that provider.
        blocked: Operator-selected exact tool names.

    Returns:
        Native denial, or an empty object making no permission decision.

    Raises:
        ValueError: When the payload lacks a tool identifier.

    """
    name: JsonValue = payload.get(
        "toolName" if host.name == "vscode" else "tool_name",
    )
    if not isinstance(name, str) or not name:
        msg: str = "Pre-tool input requires a native tool name"
        raise ValueError(msg)
    if name not in blocked:
        return {}
    if host.name == "cursor":
        return {"permission": "deny", "user_message": Constants.reason}
    if host.name == "devin":
        return {"decision": "block", "reason": Constants.reason}
    decision: JsonObject = {
        "permissionDecision": "deny",
        "permissionDecisionReason": Constants.reason,
    }
    if host.name == "vscode":
        return decision
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", **decision}}


def main(arguments: list[str] | None = None) -> int:
    """Run a bounded pre-tool policy without logs, monitoring or shell eval.

    Args:
        arguments: Explicit CLI arguments, or process arguments by default.

    Returns:
        Zero after a native response; malformed input exits through argparse.

    """
    parser: ArgumentParser = ArgumentParser(description=__doc__)
    parser.add_argument("--provider", required=True)
    parser.add_argument("--deny-tool", required=True, action="append")
    parsed: Namespace = parser.parse_args(args=arguments)
    try:
        raw: bytes = stdin.buffer.read(Constants.request_bytes + 1)
        if len(raw) > Constants.request_bytes:
            parser.error(message="Hook input exceeded its byte limit")
        payload: JsonValue = cast(typ="JsonValue", val=loads(s=raw))
        if not isinstance(payload, dict):
            parser.error(message="Hook input must be a JSON object")
        result: JsonObject = check_tool(
            host=provider(name=parsed.provider),
            payload=payload,
            blocked=frozenset(parsed.deny_tool),
        )
        _ = stdout.write(dumps(obj=result) + "\n")
    except (ValueError, OSError) as error:
        parser.error(message=str(object=error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
