# `discovery/`

Interpreter and editor discovery over an injected machine snapshot.

- `environment.py` owns the immutable ambient-facts boundary.
- `interpreters.py` discovers PATH, uv, pyenv, conda and conventional system
  interpreters, then filters to Python 3.13 or newer.
- `editors.py` owns the supported VS Code-compatible editor table and detects
  products by command or extension directory.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Discover interpreters and VS Code-compatible editors.
- [`editors.py`](editors.py) — Discover supported VS Code-compatible editor installations.
- [`environment.py`](environment.py) — Injected machine facts used by discovery and installation.
- [`interpreters.py`](interpreters.py) — Discover supported Python interpreters from injected machine facts.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
