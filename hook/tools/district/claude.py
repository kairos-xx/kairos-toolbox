"""Bind District observation to the Claude Code hook provider."""

from __future__ import annotations

from pathlib import Path
from sys import stdin, stdout
from typing import ClassVar, Final

from hook_shipyard.native import ConsumerBinding, ConsumerHooks, dispatch

from .observer import DistrictObserver


class Constants:
    """Claude Code hook metadata.

    Attributes:
        config_directory_name: Config directory name.
        session_name: Session name.
        settings_relative: Settings relative.
        environment_variable: Environment variable.
        command_marker: Command marker.
        agent: Canonical provider identifier.

    """

    config_directory_name: Final[str] = ".district"
    session_name: Final[str] = "claude_session_id"
    settings_relative: Final[Path] = Path(".claude/settings.json")
    environment_variable: Final[str] = "CLAUDE_SESSION_ID"
    command_marker: Final[str] = "--claude-hook"
    agent: Final[str] = "claude-code"


class ClaudeHooks(ConsumerHooks):
    """Bind native registration to District's consumer-specific observer.

    Attributes:
        binding: Declarative native provider and registration ownership.

    """

    binding: ClassVar[ConsumerBinding] = ConsumerBinding(
        provider="claude-code",
        owner="district",
        flag=Constants.command_marker,
        session_file=Path(".district/claude_session_id"),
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
