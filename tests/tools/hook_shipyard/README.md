# Hook manager regression tests

`__init__.py` defines the package. `test_manager.py` checks native configuration
schemas, isolated owners, preservation, malformed-input refusal and migration.
`test_cli_guard.py` verifies CLI routing and native non-monitoring denials.
`test_storage.py` checks serialization, recovery, schemas and symlink refusal.
Tests use temporary roots and do not install or trust live agent hooks.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Test standalone native hook management without modifying live settings.
- [`test_cli_guard.py`](test_cli_guard.py) — Verify real CLI routing and native non-monitoring policy responses.
- [`test_installer.py`](test_installer.py) — Verify consumer installers select native targets and preserve user scope.
- [`test_manager.py`](test_manager.py) — Exercise native schemas, ownership, recovery and non-monitoring hooks.
- [`test_migrations.py`](test_migrations.py) — Protect existing ownership while renaming the reusable hook manager.
- [`test_native_limits.py`](test_native_limits.py) — Bound observation payloads before dispatching consumer effects.
- [`test_storage.py`](test_storage.py) — Verify refusal, recovery and serialization of native hook changes.
- [`test_templates.py`](test_templates.py) — Reject unsafe resource names and malformed packaged compatibility data.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
