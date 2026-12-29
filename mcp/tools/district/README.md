# District MCP integration

District-specific MCP tool and resource implementations live here. Reusable
protocol, transport and telemetry code lives in `tools/mcp_shipyard/`.

- `__init__.py` identifies the integration package.
- `server.py` maps MCP operations to District services.
- `resources.py` supplies District resources and prompts.
- `registration.py` registers District with native MCP clients.
- `token.py` issues scoped District dashboard credentials.

The existing District distribution includes this integration. Session,
process, storage and monitoring services remain in `tools/district/`.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Expose District services through the shared MCP infrastructure.
- [`install.py`](install.py) — Install or remove District MCP in selected native clients.
- [`registration.py`](registration.py) — Register the District Terminal MCP server with Claude clients.
- [`resources.py`](resources.py) — MCP resources and prompts exposed by the District server.
- [`server.py`](server.py) — Minimal-latency MCP stdio server for District Terminal.
- [`telemetry.py`](telemetry.py) — Select District's existing metric namespace over shared MCP telemetry.
- [`tokens.py`](tokens.py) — Mint a bearer token for remote MCP clients of the District dashboard.

### Subdirectories

- [`templates/`](templates/README.md) — No subdirectories.

<!-- exactus:inventory:end -->
