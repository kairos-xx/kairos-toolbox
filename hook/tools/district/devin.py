"""Bind District's normalized observer to the devin Hook Shipyard provider."""

from __future__ import annotations

from pathlib import Path
from sys import stdin, stdout
from typing import ClassVar, Final

from hook_shipyard.native import ConsumerBinding, ConsumerHooks, dispatch

from .observer import DistrictObserver


class Constants:
    """Group immutable Devin integration paths and hook metadata.

    Attributes:
        config_directory_name: Config directory name.
        user_config_relative: User config relative.
        events: Events.
        environment_variable: Environment variable naming the Devin session.
        command_marker: Command marker.
        agent: Canonical provider identifier.

    """

    config_directory_name: Final[str] = ".district"
    user_config_relative: Final[Path] = Path(".config/devin/config.json")
    events: Final[tuple[tuple[str, str | None], ...]] = (
        ("SessionStart", None),
        ("UserPromptSubmit", None),
        ("PreToolUse", "exec"),
        ("PostToolUse", "exec"),
        ("Stop", None),
        ("SessionEnd", None),
    )
    environment_variable: Final[str] = "DEVIN_SESSION_ID"
    command_marker: Final[str] = "--devin-hook"
    agent: Final[str] = "devin"


class DevinHooks(ConsumerHooks):
    """Bind native registration to District's consumer-specific observer.

    Attributes:
        binding: Declarative native provider and registration ownership.

    """

    binding: ClassVar[ConsumerBinding] = ConsumerBinding(
        provider="devin",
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
