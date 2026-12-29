# Copyright (c) 2026 Project contributors.
"""Run the Exactus MCP service: ``python -m mcp.external.exactus``."""

from sys import exit as exit_process

from mcp.external.exactus.cli import main

if __name__ == "__main__":
    exit_process(main())
