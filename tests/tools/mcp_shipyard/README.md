# MCP host tests

`test_leases.py` checks durable ownership, capacity, restart recovery, expiration,
provisioning failure and policy-change cleanup.

`__init__.py` identifies the test package.

`test_host.py` exercises a sample application unrelated to Exactus, including
protocol negotiation, payload validation, tool authorization, result encoding,
pipeline delegation, observation, and bounded stdio transport.

`test_cli.py` verifies the independent CLI and invalid application targets.
`test_environments.py` checks policy refusal, identical lifecycle contracts for
guest identifiers, and preservation of execution plus cleanup failures.
`test_bootstrap.py` checks deterministic client hashes and rejects unsafe URLs.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Tests for the application-independent MCP hosting library.
- [`test_bootstrap.py`](test_bootstrap.py) — Verify scoped bootstrap integrity and reject unsafe download targets.
- [`test_bridge.py`](test_bridge.py) — Verify bounded bridge transport and credential isolation over loopback.
- [`test_broker.py`](test_broker.py) — Verify catalog-only package grants and owner-scoped environment tools.
- [`test_cli.py`](test_cli.py) — Verify the generic MCP launcher's actual module and application loading.
- [`test_client_json.py`](test_client_json.py) — Preserve JSONC strings, comments and native server ownership boundaries.
- [`test_environments.py`](test_environments.py) — Verify backend-neutral policy enforcement and disposable ownership.
- [`test_host.py`](test_host.py) — Exercise a standalone application through the shared MCP host.
- [`test_host_optional.py`](test_host_optional.py) — Keep optional environment tools fail-closed on an unconfigured host.
- [`test_installer.py`](test_installer.py) — Verify installer choices, bridge registration and fail-closed options.
- [`test_installer_targets.py`](test_installer_targets.py) — Test target aliases through real integration installer entry points.
- [`test_leases.py`](test_leases.py) — Verify durable worker ownership, expiry, recovery and serialization.
- [`test_managed.py`](test_managed.py) — Prove generic managed pipelines share authenticated REST and MCP wiring.
- [`test_registration.py`](test_registration.py) — Protect foreign client configurations and recover owned registrations.
- [`test_standby.py`](test_standby.py) — Verify paused workers retain tenant isolation and bounded cleanup.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
