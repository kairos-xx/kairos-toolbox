# Lorybird tests

Tests exercise CLI boundaries, scoped policy, provisioning and client behavior; native Swift tests are run independently on macOS.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Local Lorybird protocol tests.
- [`test_cli_boundaries.py`](test_cli_boundaries.py) — Exercise actual local CLI parsing, scope, transport and file boundaries.
- [`test_cli_operations.py`](test_cli_operations.py) — Exercise CLI parsing and dispatch with isolated owner/guest fixtures.
- [`test_cli_sessions.py`](test_cli_sessions.py) — Exercise owner pointer resolution, SSH pinning, logs and watch semantics.
- [`test_client.py`](test_client.py) — Exercise the bounded local client without booting or reaching a VM.
- [`test_demo.py`](test_demo.py) — Exercise the actual offline example and Toolbox CLI entrypoints.
- [`test_provision.py`](test_provision.py) — Exercise offline manifest, archive and command boundaries without a VM.
- [`test_provision_execution.py`](test_provision_execution.py) — Exercise provisioning decisions with synthetic guest boundaries.
- [`test_successor_contract.py`](test_successor_contract.py) — Exercise the successor's local CLI contract without VM or network use.
- [`test_verify_vm1.py`](test_verify_vm1.py) — Frozen VM1 verifier tests using synthetic host and command boundaries.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
