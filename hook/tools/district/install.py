#!/usr/bin/env python3
"""Install or remove District observation hooks in selected native targets."""

from hook_shipyard.installer import Integration, main

from hook.tools.district.claude import ClaudeHooks
from hook.tools.district.codex import CodexHooks
from hook.tools.district.cursor import CursorHooks
from hook.tools.district.devin import DevinHooks


def install() -> int:
    """Delegate target selection and ownership to Hook Shipyard.

    Returns:
        Installer process exit status.

    """
    return main(
        integration=Integration(
            name="district",
            launcher="district",
            targets={
                "claude-code": ClaudeHooks,
                "codex": CodexHooks,
                "cursor": CursorHooks,
                "devin": DevinHooks,
            },
        ),
    )


if __name__ == "__main__":
    raise SystemExit(install())
