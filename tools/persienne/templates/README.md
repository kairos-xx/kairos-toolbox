# Persienne native templates

These files implement Persienne's OS-native popup backends and are loaded as UTF-8 resources by `tools/persienne/core.py`.

- `windows.tps1` — WPF/PowerShell backend for Windows.
- `macos.tjs` — JavaScript for Automation (JXA) using AppKit on macOS.
- `linux.tsh` — POSIX shell wrapper for the GTK/YAD backend on Linux.

Keep all three files beside this README in the `templates` directory. They are runtime resources; changing their names requires updating the corresponding loader call in `core.py`.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`linux.tsh`](linux.tsh) — Provide linux tsh content.
- [`macos.tjs`](macos.tjs) — Provide macos tjs content.
- [`windows.tps1`](windows.tps1) — Provide windows tps1 content.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
