# District Hook Shipyard integration

District-specific lifecycle implementations live in `hook/tools/district/`.
Their tests live in `tests/hook/tools/district/`. The installed Python package
is `hook.tools.district`, included in the existing District distribution.

The reusable manager remains in `tools/hook_shipyard/`. It owns provider schemas,
configuration merging, registration ownership, backups, atomic writes and
recovery. District handlers use it rather than maintaining their own manager.

## Install and invoke

From the repository root, install the local integration and District together:

```shell
uv pip install -e tools/hook_shipyard -e tools/district
district --help
```

District's existing installer and CLI remain the entry points. Existing
`--claude-hook`, `--codex-hook`, `--cursor-hook` and `--devin-hook` flags are
preserved, as are native provider configuration paths, keys and event names.
No live configuration is changed by importing the package or running tests.

## Implementations

`claude.py`, `codex.py`, `cursor.py` and `devin.py` bind the generic native
dispatcher to District's observer. Native payload normalization, registration
and response encoding belong to Hook Shipyard; `observer.py` owns District's
lifecycle attribution.
`hook_session.py` records hook-backed sessions through District's session
services; `hook_prompt.py` renders the corresponding session instructions.
`__init__.py` identifies the application integration package.

Provider support in the generic manager does not imply a District-specific
handler exists for every provider. In particular, the generic VS Code provider
is distinct from these four District integrations.

## Ownership and compatibility

Registrations belong to the `district` consumer. Uninstall removes owned
registrations while preserving other consumers. Legacy District registrations
are recognized through their existing command markers. Backups and ownership
receipts remain available for operator-controlled recovery.

The former `district.claude`, `district.codex`, `district.cursor`,
`district.devin`, `district.hook_session` and `district.hook_prompt` modules
were removed. Python consumers must import `hook.tools.district` instead.
The District CLI, installer and provider registry use that canonical package.
Rollback requires reinstalling the previous District distribution; native
configuration files require no path migration.

Non-monitoring policy guards remain generic features of `tools/hook_shipyard/` and do
not depend on District's recording handlers. Moving files does not grant agent
trust, change permission settings or enable automatic approval.

## Validation

```shell
.venv/bin/python -m pytest tests/hook/tools/district -q
.venv/bin/python -m pytest tests/tools/hook_shipyard tests/tools/district -q
ruff check hook tests/hook
basedpyright hook tests/hook
uv build --wheel --sdist \
  --out-dir artifacts/hook/tools/district/dist tools/district
```

Tests exercise isolated configuration and payload contracts. Live execution
inside the native agent applications and execution on Windows or Linux are
separate acceptance checks; unit-test success does not establish those results.

Select native clients using either `--target` or `--targets`. Both accept
multiple space-separated names, can be repeated, and deduplicate selections.
The same selection applies to installation and removal:

```sh
python hook/tools/district/install.py --targets cursor claude-code
python hook/tools/district/install.py --uninstall --target cursor claude-code
python hook/tools/district/install.py --list-targets
```
