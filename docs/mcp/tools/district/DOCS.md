# District MCP integration

Application-specific code lives in `mcp/tools/district/`; tests live in
`tests/mcp/tools/district/`. Shared protocol, HTTP and telemetry code belongs
to `tools/mcp_shipyard/`. District session and process services remain in
`tools/district/` and are called through their existing APIs.

The `district --mcp` and dashboard MCP interfaces retain their existing
commands, tool names, resource URIs and permissions. Former `district.mcp_*`
imports remain compatibility exports. The District distribution packages the
canonical integration; no separate District-MCP distribution is introduced.

Run `.venv/bin/python -m pytest tests/mcp/tools/district -q` from the root.

Select native clients using either `--target` or `--targets`. Both accept
multiple space-separated names, can be repeated, and deduplicate selections.
The same selection applies to installation and removal:

```sh
python mcp/tools/district/install.py --targets cursor claude-code
python mcp/tools/district/install.py --uninstall --target cursor claude-code
python mcp/tools/district/install.py --list-targets
```
