# Arach Example

Two loopback HTTP servers exercise the real downloader: a fast one on ``127.0.0.1`` and a deliberately delayed one on ``localhost``, so Arach's runtime domain weights learn the two hosts independently. Both servers synthesize file bytes on the fly (no source files exist) and honor HTTP ``Range`` requests.

The example downloads four synthetic files in parallel, records resume state in ``@activity.json``, and writes ``report.json``. Output lands under ``artifacts/examples/tools/arach/``.

Pass ``--shell`` to drive the same download through the real ``tools.arach`` CLI instead of the API:

```bash
python -m examples.tools.arach --shell
```

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Arach runnable examples.
- [`__main__.py`](__main__.py) — Run the Arach dual-server demonstration.
- [`run.py`](run.py) — Run two in-memory HTTP servers and download their synthetic files.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
