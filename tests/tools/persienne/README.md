# Persienne tests

Run from the project root:

```bash
python -m pytest tests/tools/persienne -q
python -m coverage run -m pytest tests/tools/persienne -q
python -m coverage report --include='tools/persienne/*.py' --fail-under=90
```

The suite covers configuration and validation, CLI help/demo behavior, native resource loading, environment serialization, Windows/macOS/Linux backend success and failure paths, native-to-Tk fallback selection, URI dispatch, and headless Tk behavior.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Tests for the persienne popup tool.
- [`test_persienne.py`](test_persienne.py) — Tests for the persienne native QR popup tool.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
