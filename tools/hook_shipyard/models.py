"""Define consumer-neutral native hook registrations."""

from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from typing import Final, final

type JsonValue = (
    None | bool | int | float | str | list[JsonValue] | dict[str, JsonValue]
)
type JsonObject = dict[str, JsonValue]


@final
class Constants:
    """Bound provider-specific compatibility contracts.

    Attributes:
        codex_end_timeout: Maximum Codex end/interrupt hook deadline.
        legacy_arguments: Exact argv length of a legacy launcher.

    """

    codex_end_timeout: Final[int] = 3
    legacy_arguments: Final[int] = 2


@dataclass(frozen=True, slots=True, kw_only=True)
class HookSpec:
    """Register an operator-selected native command, with no monitoring.

    Attributes:
        event: Native provider event name, not a guessed normalized alias.
        command: Trusted shell command; never constructed from event input.
        matcher: Optional provider-native filter.
        timeout: Optional positive execution deadline in seconds.
        status_message: Optional Codex status text.
        fail_closed: Request Cursor's explicit failure-blocking behavior.

    """

    event: str
    command: str
    matcher: str | None = None
    timeout: float | None = None
    status_message: str | None = None
    fail_closed: bool = False

    def __post_init__(self) -> None:
        """Reject empty commands and unbounded timeout values.

        Raises:
            ValueError: When a registration is malformed.

        """
        if (
            not self.event
            or not self.command.strip()
            or "\x00" in self.command
            or type(self.fail_closed) is not bool
            or (
                self.timeout is not None
                and (
                    isinstance(self.timeout, bool)
                    or not isfinite(self.timeout)
                    or self.timeout <= 0
                )
            )
        ):
            msg: str = "Hook event, command and timeout must be valid"
            raise ValueError(msg)


@dataclass(frozen=True, slots=True, kw_only=True)
class Provider:
    """Describe one native configuration contract.

    Attributes:
        name: Host identifier.
        relative: Path relative to an explicitly selected user/project root.
        events: Supported native events.
        grouped: Whether commands live inside matcher groups.
        versioned: Whether the root requires version 1.
        timeout_key: Native deadline field.
        matchers: Whether native command filters are supported.
        status_messages: Whether statusMessage is supported.
        failure_policy: Whether failClosed is supported.

    """

    name: str
    relative: Path
    events: frozenset[str]
    grouped: bool = True
    versioned: bool = False
    timeout_key: str = "timeout"
    matchers: bool = True
    status_messages: bool = False
    failure_policy: bool = False

    def render(self, *, spec: HookSpec) -> JsonObject:
        """Validate capabilities and render one native registration.

        Args:
            spec: Operator-owned command registration.

        Returns:
            Native command or matcher group.

        Raises:
            ValueError: When the host cannot honor an option.

        """
        if (
            spec.event not in self.events
            or (spec.matcher is not None and not self.matchers)
            or (spec.status_message is not None and not self.status_messages)
            or (spec.fail_closed and not self.failure_policy)
            or (
                self.name == "codex"
                and spec.event in {"SessionEnd", "Interrupt"}
                and spec.timeout is not None
                and spec.timeout > Constants.codex_end_timeout
            )
        ):
            msg: str = "Provider cannot honor this hook event or option"
            raise ValueError(msg)
        command: JsonObject = {"type": "command", "command": spec.command}
        if spec.timeout is not None:
            command[self.timeout_key] = spec.timeout
        if spec.status_message is not None:
            command["statusMessage"] = spec.status_message
        if spec.fail_closed:
            command["failClosed"] = True
        result: JsonObject = {"hooks": [command]} if self.grouped else command
        if spec.matcher is not None:
            result["matcher"] = spec.matcher
        return result
