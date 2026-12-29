# `bowman/`

Issues a capability-scoped ``DelegationGrant``, validates it back into a live token, then revokes it — while a hash-chained ``audit.jsonl`` records every operation. After the run, the example re-reads the chain and verifies link integrity, printing ``chain intact: True``.

Output: ``artifacts/examples/tools/bowman/audit.jsonl``.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Examples for bowman.
- [`__main__.py`](__main__.py) — Execute the bowman example.
- [`run.py`](run.py) — Issue a capability-scoped delegation and record it in an audit chain.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
