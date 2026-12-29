# `multitunnel/`

Integration and unit tests for the tunnel manager.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Integration and unit tests for the tunnel manager.
- [`support.py`](support.py) — Typed test factories for isolated manager services.
- [`test_auth.py`](test_auth.py) — Authentication, OAuth state, OIDC verification, and revocation tests.
- [`test_config_providers.py`](test_config_providers.py) — Configuration parser and provider command tests.
- [`test_dashboard.py`](test_dashboard.py) — Execute the dashboard's browserless JavaScript regression suite.
- [`test_e2e.py`](test_e2e.py) — End-to-end security, registry, recovery, update and controller tests.
- [`test_gateway.py`](test_gateway.py) — ASGI gateway integration tests against local HTTP.
- [`test_integration.py`](test_integration.py) — Extended CLI, native startup, discovery, credentials.
- [`test_native.py`](test_native.py) — Validate native process allowlisting.
- [`test_operations.py`](test_operations.py) — Security counters, fleet enrollment, agent dispatch.
- [`test_supervisor_cli.py`](test_supervisor_cli.py) — Async process supervisor.

### Subdirectories

- [`web/`](web/README.md) — Browserless behavioral and security tests for the operator dashboard.

<!-- exactus:inventory:end -->
