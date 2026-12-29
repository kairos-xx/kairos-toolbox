# `tools/`

`hook_shipyard/` tests the independent hook manager and non-monitoring native policies.

Point pytest at the workspace source root for package imports.

`mcp_shipyard/` contains the application-neutral host, environment policy and bootstrap
regression tests.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Tool test packages.
- [`conftest.py`](conftest.py) — Run every tool test against a throwaway machine.
- [`hermetic.py`](hermetic.py) — Helpers that keep tests away from the real machine.
- [`test_hermetic.py`](test_hermetic.py) — Tests for the sandbox that keeps tests off the real machine.

### Subdirectories

- [`arach/`](arach/README.md) — The suite covers the downloader and runnable example without external network services.
- [`bowman/`](bowman/README.md) — Bowman native-elevation platform branch tests.
- [`charter/`](charter/README.md) — Tests for the charter package.
- [`conjure/`](conjure/README.md) — Additional AttachedVm coverage.
- [`district/`](district/README.md) — Point pytest at the workspace source root for package imports.
- [`hook_shipyard/`](hook_shipyard/README.md) — `__init__.py` defines the package. `test_manager.py` checks native configuration schemas, isolated owners, preservation, malformed-input refusal and migration. `test_cli_guard.py` verifies CLI routing and native non-monitoring denials. `test_storage.py` checks serialization, recovery, schemas and symlink refusal. Tests use temporary roots and do not install or trust live agent hooks.
- [`local_access/`](local_access/README.md) — Tests for the local-access package.
- [`maire/`](maire/README.md) — maire tests.
- [`mcp_shipyard/`](mcp_shipyard/README.md) — `test_leases.py` checks durable ownership, capacity, restart recovery, expiration, provisioning failure and policy-change cleanup.
- [`persienne/`](persienne/README.md) — Run from the project root:
- [`qrpen/`](qrpen/README.md) — Provide test api py content.
- [`stationer/`](stationer/README.md) — Tests for the cross-platform release builder and publishing control plane.
- [`vapour/`](vapour/README.md) — Tests for the vapour provider layer, TeraBox backend, and CLI.

<!-- exactus:inventory:end -->
