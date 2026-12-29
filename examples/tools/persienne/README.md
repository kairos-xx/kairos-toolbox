# `persienne/`

Runs the full argument-to-config pipeline — ``build_parser()`` + ``config_from_args()`` on the built-in ``--demo`` document — exactly as the CLI does, then prints the resulting ``PopupConfig`` (title, geometry, corner, timeout, topmost/borderless flags) and the bundled native helper templates persienne could delegate the window to on each platform. No display is required, so it runs anywhere.

Output: configuration summary on stdout only.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Examples for persienne.
- [`__main__.py`](__main__.py) — Execute the persienne example.
- [`run.py`](run.py) — Build a persienne popup configuration without opening a window.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
