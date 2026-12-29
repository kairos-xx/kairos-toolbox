# Arach

Arach is the project-local concurrent HTTP downloader.

## Entry points

Programmatic:

```python
from tools.arach import Download, DownloadManager
```

CLI:

```bash
python -m tools.arach --help
python -m tools.arach -j 5 -c 10 -o downloads URL1 URL2
```

`parallel` limits active files; `max_connections` limits HTTP connections globally. Spare range connections are assigned using predicted ETA reduction and runtime per-domain throughput learning.

The ANSI dashboard internals are shared through `vapour.progress`: `tools.arach` re-exports `ProgressRenderer`, `ProgressTrack`, `RenderBoard`, `TransferJob`, and `TransferWorker` so other tools can drive the same progress abstractions for uploads and downloads.

See `docs/tools/arach/DOCS.md` for complete documentation.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Concurrent ETA-optimized HTTP downloader.
- [`__main__.py`](__main__.py) — Run Arach from ``python -m tools.arach``.
- [`cli.py`](cli.py) — Command-line interface for the Arach parallel HTTP downloader.
- [`core.py`](core.py) — Parallel HTTP downloads with a fixed-height ANSI terminal dashboard.
- [`upload.py`](upload.py) — Concurrent provider-neutral upload orchestration for Arach.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
