# Tool integrations

- `__init__.py` defines the tool integration namespace.
- `district/` implements District's Hook Shipyard lifecycle handlers.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Application hook implementations for toolbox tools.

### Subdirectories

- [`district/`](district/README.md) — District's consumer-specific lifecycle handlers live here. They use `hook_shipyard` for native configuration management and District's public services for session recording. They do not implement another hook manager.

<!-- exactus:inventory:end -->
