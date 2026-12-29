# Copyright (c) 2026 Project contributors.
"""Entry script embedded by Stationer in portable District artifacts."""

from __future__ import annotations

from os import environ

from district.cli import main
from district.portable_installer import main as installer_main


def dispatch() -> int:
    """Run the installer skin or the installed District command.

    Returns:
        Process exit code.

    """
    if environ.get("STATIONER_INSTALLER_MODE") == "1":
        return installer_main()
    return main()


if __name__ == "__main__":
    raise SystemExit(dispatch())
