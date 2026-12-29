# `charter/`

Tests for the charter package.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Tests for the charter package.
- [`fakes.py`](fakes.py) — Shared fakes for the charter backend tests.
- [`helpers.py`](helpers.py) — Assertion helpers that avoid ``assert`` in test sources.
- [`test_backends.py`](test_backends.py) — Tests for the charter backends.
- [`test_cli.py`](test_cli.py) — Tests for the charter command-line interface.
- [`test_helpers.py`](test_helpers.py) — Coverage for the shared expectation helpers.
- [`test_http.py`](test_http.py) — Tests for the minimal HTTP request seam.
- [`test_lifecycle.py`](test_lifecycle.py) — Tests for charter lifetime: keep alive, expire, stop on command.
- [`test_main.py`](test_main.py) — Module entry-point coverage.
- [`test_settings.py`](test_settings.py) — Tests for layered charter settings.
- [`test_shorten.py`](test_shorten.py) — Tests for anonymous URL shortening.

### Subdirectories

- [`multitunnel/`](multitunnel/README.md) — Integration and unit tests for the tunnel manager.

<!-- exactus:inventory:end -->
