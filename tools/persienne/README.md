# `persienne/`

Persienne native QR popup package.

Runtime entry point: `python -m tools.persienne`. The package map lives in the
`__init__.py` docstring; full documentation is in
`docs/tools/persienne/DOCS.md`.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Persienne native QR popup package.
- [`__main__.py`](__main__.py) — Run Persienne from ``python -m tools.persienne``.
- [`core.py`](core.py) — Display a compact cross-platform QR-code popup from the command line.

### Subdirectories

- [`templates/`](templates/README.md) — These files implement Persienne's OS-native popup backends and are loaded as UTF-8 resources by `tools/persienne/core.py`.

<!-- exactus:inventory:end -->
