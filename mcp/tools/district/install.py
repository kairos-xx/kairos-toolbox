#!/usr/bin/env python3
"""Install or remove District MCP in selected native clients."""

from mcp_shipyard.installer import Integration, main


def install() -> int:
    """Delegate native target management to MCP Shipyard.

    Returns:
        Installer process exit status.

    """
    return main(
        integration=Integration(
            name="district",
            command=("district", "--mcp"),
        ),
    )


if __name__ == "__main__":
    raise SystemExit(install())
