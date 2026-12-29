# Arach Tests

The suite covers the downloader and runnable example without external network services.

```bash
python -m pytest tests/tools/arach -q
python -m coverage run --branch -m pytest tests/tools/arach -q
python -m coverage report -m --fail-under=90
```

Fixtures bind only to loopback interfaces.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Tests for tools.arach.
- [`test_arach.py`](test_arach.py) — Behavioral tests for Arach.
- [`test_upload.py`](test_upload.py) — Tests for Arach provider-neutral upload scheduling.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
