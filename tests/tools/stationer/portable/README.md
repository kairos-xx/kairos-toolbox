# `stationer/portable/`

Tests for Stationer's internal portable-launcher implementation.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Stationer portable backend test suite.
- [`helpers.py`](helpers.py) — Assertion helpers that avoid ``assert`` in test sources.
- [`test_api_builder.py`](test_api_builder.py) — Exercise the internal portable launcher builder.
- [`test_bootstrap.py`](test_bootstrap.py) — Test the portable installer's private-runtime handoff.
- [`test_container.py`](test_container.py) — Test Stationer portable backend container format.
- [`test_format.py`](test_format.py) — Exercise the container format's rejection and bounds-checking paths.
- [`test_hardening.py`](test_hardening.py) — Production hardening tests.
- [`test_helpers.py`](test_helpers.py) — Exercise the assertion helpers' success and failure paths.
- [`test_icons_signing_toolchains.py`](test_icons_signing_toolchains.py) — Exercise icon conversion, signing, diagnostics, and toolchains.
- [`test_native_progress.py`](test_native_progress.py) — Test the generated dependency-free bootstrap progress sources.
- [`test_toolchains.py`](test_toolchains.py) — Native toolchain discovery and Docker provisioning tests.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
