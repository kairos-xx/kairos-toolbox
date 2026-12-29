#!/usr/bin/env python3
"""Install or remove Exactus MCP in selected native clients."""

from mcp_shipyard.installer import Integration, main


def install() -> int:
    """Delegate HTTP endpoint registration to MCP Shipyard.

    Returns:
        Installer process exit status.

    """
    return main(integration=Integration(name="exactus"))


if __name__ == "__main__":
    raise SystemExit(install())
