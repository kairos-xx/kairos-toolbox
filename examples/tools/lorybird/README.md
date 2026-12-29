# Lorybird offline demonstration

Runs the same public request, transfer and literal-argv validators used by the CLI. An explicitly synthetic VM identity demonstrates a permitted scoped copy and launch request, a denied cross-VM request, and a denied parent-directory copy. The example creates no files, opens no socket, starts no process/VM and prints a JSON transcript on stdout. It reports native guest execution as NOT_RUN.

Run from the Toolbox root:

    python -m examples.tools.lorybird
    python examples/tools lorybird
    python examples tools lorybird
    python -m tools.lorybird --demo
    lorybird --demo

The last command requires the matching installed source version; public version 0.1.0a1 does not contain this successor.

A real VM demonstration is separate: see [Lorybird operational manual](../../../docs/tools/lorybird/DOCS.md). It requires a verified native app build, owner-selected local IPSW, guest setup and guest-specific consent.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Examples for Lorybird.
- [`__main__.py`](__main__.py) — Execute the Lorybird tool example.
- [`run.py`](run.py) — Run genuine Lorybird offline request validation without native execution.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
