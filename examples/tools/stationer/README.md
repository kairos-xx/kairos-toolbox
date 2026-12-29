# `stationer/`

Feeds a TOML build manifest through ``ManifestLoader`` against a throwaway project tree staged under the artifact directory — the loader validates required keys, resolvable paths and per-platform matrices into a ``BuildConfiguration``. Only ``macos`` and ``linux`` are selected; the ``windows`` section would need a real SSH identity file.

Output: ``artifacts/examples/tools/stationer/`` staged project plus the parsed configuration on stdout.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Examples for stationer.
- [`__main__.py`](__main__.py) — Execute the stationer example.
- [`run.py`](run.py) — Load and inspect a Stationer build manifest.

### Subdirectories

- [`templates/`](templates/README.md) — Provide stationer.example toml content.

<!-- exactus:inventory:end -->
