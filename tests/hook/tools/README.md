# Tool hook tests

- `__init__.py` defines the test namespace.
- `district/` tests District lifecycle handlers.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Test tool-specific Hook Shipyard consumers.

### Subdirectories

- [`district/`](district/README.md) — Run `.venv/bin/python -m pytest tests/hook/tools/district -q` from the root. Fixtures use isolated homes and configuration; native agents are not started.

<!-- exactus:inventory:end -->
