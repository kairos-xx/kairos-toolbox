# `charter/`

Registers two ``CharterRecord`` tunnels in the JSON registry: one bound to this process (guaranteed alive) and one bound to an already-exited child (guaranteed dead). ``records()`` probes each stored pid and silently prunes dead entries — the listing printed before and after shows the self-healing behavior.

Output: ``artifacts/examples/tools/charter/registry.json``.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Examples for charter.
- [`__main__.py`](__main__.py) — Execute the charter example.
- [`run.py`](run.py) — Track tunnel lifecycles in the CharterRegistry.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
