# Lorybird

Native Apple Silicon macOS VM workspace in Kairos Toolbox. The published PyPI alpha remains 0.1.0a1; the Toolbox source candidate is 0.1.0a5, not yet a published release; core native runtime acceptance is documented.

- [Operational manual (DOCS.md)](DOCS.md): installation, demo, CLI, architecture, authorization, troubleshooting and Exactus acceptance.
- [Tool guide](../../../tools/lorybird/README.md): menu-bar management, CLI, authorized guest display/input, file exchange, snapshots and local web routes.
- [Offline golden-base provisioning](../../../tools/lorybird/native/provision/README.md): exact artifacts, profiles and proof gate.
- [Validation status](../../../tools/lorybird/VALIDATION.md): actual runtime acceptance and remaining limits.


<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`DOCS.md`](DOCS.md) — Lorybird is Kairos Toolbox's dedicated Apple Silicon macOS VM workspace. It uses Apple's Virtualization.framework and a native AppKit menu-bar application, not a generic QEMU/container runner. The CLI controls only Lorybird-owned, owner-authorized instances. Conjure remains the Toolbox's cross-platform job execution tool; existing Conjure, District and Bowman functionality is unchanged.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
