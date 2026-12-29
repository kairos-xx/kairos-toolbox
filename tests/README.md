# `tests/`

Provide core.test js content.

`hook/` tests application-specific Hook Shipyard implementations independently of the
reusable manager tests in `tools/hook_shipyard/`.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Test package root for shared helpers and fixtures.
- [`conftest.py`](conftest.py) — Point pytest at the workspace root and share path helpers.

### Subdirectories

- [`examples/`](examples/README.md) — Tests for the runnable examples.
- [`frontend/`](frontend/README.md) — Frontend tests.
- [`hook/`](hook/README.md) — Contain hook resources and their directory inventory.
- [`mcp/`](mcp/README.md) — No direct files besides this README.
- [`plugins/`](plugins/README.md) — Provide core.test js content.
- [`tools/`](tools/README.md) — `hook_shipyard/` tests the independent hook manager and non-monitoring native policies.
- [`tools_pipelines/`](tools_pipelines/README.md) — Tests for root-level declarative project pipelines.

<!-- exactus:inventory:end -->
