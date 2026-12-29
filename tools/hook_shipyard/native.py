"""Manage native lifecycle registration and wire responses for any consumer."""

from __future__ import annotations

from dataclasses import dataclass, field
from json import dumps, loads
from os import environ
from pathlib import Path
from shlex import quote
from typing import TYPE_CHECKING, ClassVar, Protocol, cast

from .events import NativeEvent, NativeReply, normalize
from .manager import HookManager
from .models import HookSpec, JsonObject, JsonValue
from .providers import provider

if TYPE_CHECKING:
    from typing import TextIO


class EventObserver(Protocol):
    """Receive normalized events independently of native agent JSON."""

    def __call__(self, *, event: NativeEvent) -> NativeReply:
        """Apply consumer-specific effects to one normalized event.

        Args:
            event: Normalized native lifecycle event.

        Returns:
            Consumer effects for the native response encoder.

        """
        ...


@dataclass(frozen=True, slots=True, kw_only=True)
class ConsumerBinding:
    """Select a native provider without embedding consumer business logic.

    Attributes:
        provider: Native agent identifier.
        owner: Configuration registration owner.
        flag: Existing trusted launcher argument.
        session_file: Optional consumer-owned native session marker.
        status_messages: Optional consumer-supplied native progress wording.

    """

    provider: str
    owner: str
    flag: str
    session_file: Path | None = None
    status_messages: dict[str, str] = field(default_factory=dict)


class ConsumerHooks:
    """Supply reusable install/remove/path behavior to thin integrations.

    Attributes:
        binding: Concrete integration's declarative native registration.

    """

    binding: ClassVar[ConsumerBinding]

    @classmethod
    def install(cls, *, home: Path, launcher: Path) -> Path:
        """Install consumer-owned handlers using the native provider catalog.

        Args:
            home: Explicit configuration root.
            launcher: Trusted consumer executable.

        Returns:
            Native configuration path.

        """
        command: str = f"{quote(s=str(object=launcher))} {cls.binding.flag}"
        return cls._manager(home=home).install(
            specs=selections(
                binding=cls.binding,
                command=command,
            ),
        )

    @classmethod
    def uninstall(cls, *, home: Path) -> None:
        """Remove only this consumer's registrations.

        Args:
            home: Explicit configuration root.

        """
        cls._manager(home=home).uninstall()

    @classmethod
    def config_path(cls, *, home: Path) -> Path:
        """Resolve the provider's native configuration location.

        Args:
            home: Explicit configuration root.

        Returns:
            Native configuration path.

        """
        return home / provider(name=cls.binding.provider).relative

    @classmethod
    def session_path(cls, *, home: Path) -> Path:
        """Resolve an explicitly configured consumer-owned session marker.

        Args:
            home: Explicit configuration root.

        Returns:
            Native session marker path.

        Raises:
            ValueError: When the consumer did not configure a session marker.

        """
        if cls.binding.session_file is None:
            msg: str = "This consumer does not persist a session marker"
            raise ValueError(msg)
        return home / cls.binding.session_file

    @classmethod
    def _manager(cls, *, home: Path) -> HookManager:
        """Bind registration ownership and legacy migration explicitly.

        Args:
            home: Configuration root.

        Returns:
            Consumer-neutral registration manager.

        """
        return HookManager(
            provider=provider(name=cls.binding.provider),
            root=home,
            owner=cls.binding.owner,
            legacy_flag=cls.binding.flag,
            backup_suffix=f".{cls.binding.owner}-bak",
        )


def dispatch(
    *,
    binding: ConsumerBinding,
    home: Path,
    reader: TextIO,
    writer: TextIO,
    observe: EventObserver,
) -> int:
    """Normalize input and format a consumer's native hook response.

    Args:
        binding: Declarative provider and registration owner.
        home: Consumer state root.
        reader: Caller-owned native input stream.
        writer: Caller-owned native response stream.
        observe: Consumer business logic over normalized events.

    Returns:
        Zero for observation hooks; malformed input grants no new permission.

    """
    decoded: JsonValue = _read_payload(reader=reader)
    if not isinstance(decoded, dict):
        if binding.provider == "cursor":
            _ = writer.write("{}\n")
        return 0
    event: NativeEvent = normalize(provider=binding.provider, payload=decoded)
    reply: NativeReply = (
        observe(event=event) if event.session else NativeReply()
    )
    if event.session and binding.session_file is not None:
        target: Path = home / binding.session_file
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary: Path = target.with_suffix(suffix=".tmp")
        _ = temporary.write_text(data=event.session + "\n", encoding="utf-8")
        _ = temporary.replace(target=target)
    if (
        binding.provider == "claude-code"
        and event.phase == "start"
        and (env_file := environ.get("CLAUDE_ENV_FILE"))
    ):
        with Path(env_file).open(mode="a", encoding="utf-8") as stream:
            for name, value in reply.variables.items():
                _ = stream.write(f"export {name}={quote(s=value)}\n")
    result: JsonObject | None = response(event=event, reply=reply)
    if result is not None:
        _ = writer.write(dumps(obj=result, separators=(",", ":")) + "\n")
    return 0


def _read_payload(*, reader: TextIO) -> JsonValue:
    """Read one bounded native JSON value without consumer effects.

    Args:
        reader: Caller-owned text input.

    Returns:
        Decoded JSON, or None for oversized or malformed input.

    """
    limit: int = 1024 * 1024
    raw: str = reader.read(limit + 1)
    if len(raw.encode(encoding="utf-8")) > limit:
        return None
    try:
        return cast(typ="JsonValue", val=loads(s=raw))
    except ValueError:
        return None


def response(*, event: NativeEvent, reply: NativeReply) -> JsonObject | None:
    """Encode native continuation, context and environment response fields.

    Args:
        event: Normalized input.
        reply: Explicit consumer response.

    Returns:
        Native response or None when the host expects no output.

    """
    if event.provider == "cursor":
        if event.phase == "start":
            environment: JsonObject = {}
            environment.update(reply.variables)
            return {"env": environment}
        if event.name == "beforeShellExecution":
            return {"permission": "allow"}
        return {}
    if reply.context:
        return {
            "hookSpecificOutput": {
                "hookEventName": event.name,
                "additionalContext": reply.context,
            },
        }
    if event.provider in {"codex", "devin"} and (
        event.phase == "before_tool"
        and event.command
        and event.session
        and reply.variables
    ):
        prefix: str = " ".join(
            f"export {name}={quote(s=value)};"
            for name, value in reply.variables.items()
        )
        updated: JsonObject = {
            "command": prefix + " " + (reply.command or event.command),
        }
        if event.description:
            updated["description"] = event.description
        return {
            "hookSpecificOutput": {
                "hookEventName": event.name,
                "updatedInput": updated,
            },
        }
    return None


def selections(*, binding: ConsumerBinding, command: str) -> list[HookSpec]:
    """Select the provider's supported lifecycle observation events.

    Args:
        binding: Native provider and consumer identity.
        command: Trusted launcher command.

    Returns:
        Native registration specifications.

    """
    if binding.provider == "cursor":
        return [
            HookSpec(event=event, command=command)
            for event in (
                "sessionStart",
                "sessionEnd",
                "beforeShellExecution",
                "afterShellExecution",
                "afterAgentThought",
                "afterAgentResponse",
                "stop",
            )
        ]
    events: list[tuple[str, str | None, str]] = [
        ("SessionStart", None, "handling session start"),
        ("UserPromptSubmit", None, "recording prompt activity"),
        (
            "PreToolUse",
            "exec" if binding.provider == "devin" else "Bash",
            "preparing shell attribution",
        ),
        ("PermissionRequest", "Bash", "recording shell permission"),
        (
            "PostToolUse",
            "exec" if binding.provider == "devin" else "Bash",
            "recording shell result",
        ),
        ("PostToolUseFailure", "Bash", "recording failed shell result"),
        ("Stop", None, "marking session idle"),
        ("StopFailure", None, "recording failed session"),
        ("SessionEnd", None, "closing session"),
    ]
    supported: frozenset[str] = provider(name=binding.provider).events
    if binding.provider == "devin":
        supported = supported - {
            "PermissionRequest",
            "PostToolUseFailure",
            "StopFailure",
        }
    return [
        HookSpec(
            event=event,
            command=command,
            matcher=matcher,
            status_message=(
                binding.status_messages.get(
                    event,
                    f"{binding.owner.title()}: {description}",
                )
                if binding.provider == "codex"
                else None
            ),
        )
        for event, matcher, description in events
        if event in supported
    ]
