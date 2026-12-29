"""Bind District's normalized observer to the cursor Hook Shipyard provider."""

from __future__ import annotations

from pathlib import Path
from sys import stdin, stdout
from typing import ClassVar, Final

from hook_shipyard.native import ConsumerBinding, ConsumerHooks, dispatch

from .observer import DistrictObserver


class Constants:
    """Group Cursor hook integration constants.

    Attributes:
        config_relative: Config relative.
        command_marker: Command marker.
        agent: Agent.
        surface: Surface.
        events: Events.
        id_bytes: Number of random bytes used for short session identifiers.

    """

    config_relative: Final[Path] = Path(".cursor/hooks.json")
    command_marker: Final[str] = "--cursor-hook"
    agent: Final[str] = "cursor"
    surface: Final[str] = "cursor-embedded"
    id_bytes: Final[int] = 3
    events: Final[tuple[str, ...]] = (
        "sessionStart",
        "sessionEnd",
        "beforeShellExecution",
        "afterShellExecution",
        "afterAgentThought",
        "afterAgentResponse",
        "stop",
    )


class CursorHooks(ConsumerHooks):
    """Bind native registration to District's consumer-specific observer.

    Attributes:
        binding: Declarative native provider and registration ownership.

    """

    binding: ClassVar[ConsumerBinding] = ConsumerBinding(
        provider="cursor",
        owner="district",
        flag=Constants.command_marker,
    )

    @classmethod
    def run_hook(cls, *, home: Path) -> int:
        """Delegate native parsing and response encoding to Hook Shipyard.

        Args:
            home: Explicit District state owner.

        Returns:
            Native observation hook exit status.

        """
        return dispatch(
            binding=cls.binding,
            home=home,
            reader=stdin,
            writer=stdout,
            observe=DistrictObserver(home=home),
        )
