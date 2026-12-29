"""Bind District's normalized observer to the codex Hook Shipyard provider."""

from __future__ import annotations

from pathlib import Path
from sys import stdin, stdout
from typing import ClassVar, Final

from hook_shipyard.native import ConsumerBinding, ConsumerHooks, dispatch
from hook_shipyard.templates import template_messages

from .observer import DistrictObserver


class Constants:
    """Codex hook metadata.

    Attributes:
        config_directory_name: Config directory name.
        session_name: Session name.
        hooks_relative: Hooks relative.
        environment_variable: Environment variable.
        command_marker: Command marker.

    """

    config_directory_name: Final[str] = ".district"
    session_name: Final[str] = "codex_session_id"
    hooks_relative: Final[Path] = Path(".codex/hooks.json")
    environment_variable: Final[str] = "CODEX_SESSION_ID"
    command_marker: Final[str] = "--codex-hook"


class CodexHooks(ConsumerHooks):
    """Bind native registration to District's consumer-specific observer.

    Attributes:
        binding: Declarative native provider and registration ownership.

    """

    binding: ClassVar[ConsumerBinding] = ConsumerBinding(
        provider="codex",
        owner="district",
        flag=Constants.command_marker,
        session_file=Path(".district/codex_session_id"),
        status_messages=template_messages(
            package="hook.tools.district",
            name="codex-status.tmd",
        ),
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
