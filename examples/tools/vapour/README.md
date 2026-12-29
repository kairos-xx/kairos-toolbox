# `vapour/`

Plays a three-file transfer through the shared progress UI: three ``RenderBoard`` snapshots (starting, mid-flight, finished) rendered via ``render_dashboard`` — the same function the real loop calls per refresh — plus the standalone ``format_bytes``/``format_speed``/``format_duration`` helpers the CLI uses for summaries. Each snapshot is drawn as a full frame so every stage stays legible in non-TTY output.

Output: dashboard frames on stdout only.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Examples for vapour.
- [`__main__.py`](__main__.py) — Execute the vapour example.
- [`run.py`](run.py) — Render a simulated multi-file transfer on vapour's progress board.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
