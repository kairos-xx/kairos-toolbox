# `maire/`

Stages the smallest legal maire package — a payload file plus an ``install.json`` manifest — inside the example's artifact tree, then runs ``installer_main`` with ``--dry-run``. Maire prints the planned actions (``PlacePayload``, ``CreateAlias`` …) with per-example ``--root``/``--bin-dir``/``--receipts`` targets, so nothing outside the staged tree would be touched even without the dry run.

Output: ``artifacts/examples/tools/maire/`` (payload, manifest, planned receipts) and the action plan on stdout.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Examples for maire.
- [`__main__.py`](__main__.py) — Execute the maire example.
- [`run.py`](run.py) — Plan a reversible package install with maire's ``--dry-run``.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
