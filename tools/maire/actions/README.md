# `actions/`

Reversible install actions, their runner and the targets they act on.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Reversible install actions, their runner and the targets they act on.
- [`alias.py`](alias.py) — Create the command aliases of an install.
- [`base.py`](base.py) — The contract of reversible install actions and where they act.
- [`host.py`](host.py) — The local machine as an install target.
- [`install.py`](install.py) — Install and uninstall a request through the standard actions.
- [`place_payload.py`](place_payload.py) — Place the staged payload on the target.
- [`runner.py`](runner.py) — Run actions with a write-ahead journal, rolling back on failure.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
