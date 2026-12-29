# `build_cache/`

Cache the pieces a build guest downloads (interpreter, pip cache,
Inno Setup) in the partition store on the first run, then preload only
what the guest lacks on the next run. Design: Task 22C of
`docs/superpowers/plans/2026-10-24-maire-evocator-partition.md`.

- `pieces.py` — piece identity (`Piece`) and requirement fingerprints.
- `plan.py` — preload and collect planning (`plan_preload`,
  `collect_plan`).

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Cache the pieces a build guest downloads, then preload them next run.
- [`pieces.py`](pieces.py) — Identity of the build pieces a guest downloads and the host can cache.
- [`plan.py`](plan.py) — Plan which build pieces to preload into a guest and which to collect.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
