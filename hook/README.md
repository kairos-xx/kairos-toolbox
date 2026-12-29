# Application hooks

Application-specific implementations of Hook Shipyard live here, parallel to `mcp/`.
Reusable native provider configuration, ownership, recovery and non-monitoring
guards remain in `tools/hook_shipyard/`.

- `__init__.py` identifies the integration namespace.
- `tools/` contains tool-specific implementations, currently District.

Native products still call their configuration entries hooks. The reusable
tool is named Hook Shipyard; those external configuration keys remain unchanged.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Application-specific Hook Shipyard integrations built on the toolbox.

### Subdirectories

- [`tools/`](tools/README.md) — Contain tools resources and their directory inventory.

<!-- exactus:inventory:end -->
