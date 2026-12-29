# `district/`

Writes synthetic ``ProcessSample`` rows (per-app CPU/memory/network snapshots) into the SQLite ``ActivityStore``, then queries them back through the same tree and series APIs the dashboard uses — printing the aggregated per-app totals and a CPU timeline.

Output: ``artifacts/examples/tools/district/activity.sqlite``.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Examples for district.
- [`__main__.py`](__main__.py) — Execute the district example.
- [`run.py`](run.py) — Record process samples in the District activity store and query them.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
