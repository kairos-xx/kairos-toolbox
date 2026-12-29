# District hook tests

- `__init__.py` defines the test namespace.
- `test_hooks.py` covers registration and provider lifecycle contracts.
- `test_native_hooks.py` covers payload handling and hook-backed sessions.

Run `.venv/bin/python -m pytest tests/hook/tools/district -q` from the root.
Fixtures use isolated homes and configuration; native agents are not started.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Verify District native lifecycle integrations.
- [`test_hooks.py`](test_hooks.py) — Tests for provider hooks, lifecycle, startup, hosts, and resources.
- [`test_native_hooks.py`](test_native_hooks.py) — Tests for hook-backed sessions recorded by Claude Code and Devin hooks.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
