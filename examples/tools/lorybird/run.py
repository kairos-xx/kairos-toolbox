# Copyright (c) 2026
"""Run genuine Lorybird offline request validation without native execution."""

from tools.lorybird.cli import demo


def main() -> int:
    """Run the in-process, explicitly synthetic Lorybird example.

    Returns:
        Actual local policy-validation status, not a VM execution status.

    """
    return demo()
