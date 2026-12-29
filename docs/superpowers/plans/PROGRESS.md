# PROGRESS — maire / evocator / partition plan

Execution log for `2026-10-24-maire-evocator-partition.md`.
Branch: `feat/maire-evocator-partition` (worktree
`~/kairos-toolbox-maire`; the owner's main checkout stayed
dirty, per R12).

## Tool invocations (verified on this machine, 2026-10-24)

- ruff: `/opt/homebrew/bin/ruff` — ruff 0.14.x (not in `.venv`)
- basedpyright: `/opt/anaconda3/bin/basedpyright` — (not in `.venv`)
- pytest: `uv run python -m pytest` — pytest 9.1.1, Python 3.13 venv
- Python: `.venv/bin/python` — 3.13.x

## Baseline (Task 0, commit pending)

| Gate | Command | Result |
|---|---|---|
| ruff | `ruff check tools tests plugins` | 0 diagnostics |
| basedpyright | `basedpyright tools/stationer tools/district` | 0 errors, 0 warnings |
| pytest | `python -m pytest -q` | **1263 passed, 1 failed** (9m31s) |

The one failure is `test_windows_pipeline_via_qemu_worker` in
`tests/tools/stationer/test_real_pipelines.py` — a real-VM pipeline test
that needs the Windows QEMU worker (R6-class environmental failure, not a
regression; the plan expects these to be gated/recorded as "not run").

Gate rule until the owner says otherwise: **no new diagnostics** vs this
baseline.

## Task 0 Step 4 — how stationer provisions PyInstaller

`MacOSBuilder` (tools/stationer/builder.py ~line 1304) does **not** use the
repo venv: it creates `work/venv` per build
(`python -m venv <work>/venv`) and runs
`pip install --disable-pip-version-check pyinstaller ...` inside it
(~line 1345). PyInstaller missing from the repo venv is therefore not a
blocker for Tasks 24/33; each build provisions its own.

## Notes / deviations

- Commit trailer: the plan asks for `Co-Authored-By: Claude Sonnet 5.5`.
  This run is executed by Devin, so commits carry the Devin trailer
  instead — honest attribution. Flag for owner if the Claude trailer is
  required verbatim.
- Worktree: main checkout had uncommitted owner edits; all work happens in
  `~/kairos-toolbox-maire` on `feat/maire-evocator-partition`.
- Exactus source of truth is `~/Exactus/exactus/` (repo);
  `package_bundle.zip` supplies only the six `bin/zstd_portable/*.zip`
  archives. Read-only in both cases.

## Task log

| Task | Commit | Gate summary | Notes |
|---|---|---|---|
| 0 | 776dcd0 | ruff 0, basedpyright 0 | baselines above |
| 1 | 95ec727 | ruff 0, basedpyright 0, 26 tests, 96% cov | notes below |
| 2 | 6d3a726 | ruff 0, basedpyright 0, 38 tests, 96% cov, stationer 337 pass | notes below |
| 3 | 4da722c | ruff 0, basedpyright 0, 45 partition tests | notes below |

### Task 1 — zstd_portable port

- Module: `tools/stationer/partition/zstd_portable/__init__.py` (~700 lines)
  ported from `~/Exactus/exactus/packages/zstd_portable/`.
- Dropped: `export_package` / `directory_inventory` dependency (per plan;
  installer staging now belongs to maire).
- Dropped: `Path.parents[3]` fallback payload lookup — payloads only resolve
  from `zstd_portable/bin/` inside the package.
- Added: `bin/SHA256SUMS` (pinned digests from plan) verified before any
  extraction or export; missing manifest / missing entry / digest mismatch
  all raise `RuntimeError` before the archive is opened.
- Payloads: six zips in `bin/` — `shasum -a 256 -c SHA256SUMS` → all `OK`.
- Tests: `tests/tools/stationer/partition/test_zstd_portable.py`, 26 cases —
  normalization, validation, round-trips (incl. 1 MiB random on host),
  cache/digest-marker behavior, invalid/tampered payloads, manifest tests,
  export staging. Fake-package tests write their own matching `SHA256SUMS`.
- Gates: ruff clean, basedpyright 0 errors, coverage 96% on the module.
- Deviation: helper `_call` uses `helper=` kwarg (source `name=` collides
  when forwarding `name=` to `_expected_digest`).

### Task 2 — content-addressed store port

- Module: `tools/stationer/partition/store.py` (2,277 lines) ported from
  `Exactus/exactus/packages/package/partition_fs.py`.
- The conditional `portable_name`/`import_module` zstd resolution replaced
  with one top-level `from .zstd_portable import Zstd, ZstdOptions`;
  `ZstdType`/`ZstdOptionsType` aliases collapsed to the real classes;
  `ModuleType`/`import_module` imports dropped. Zero `exactus` strings left.
- Tests: `tests/tools/stationer/partition/test_store.py` (1,739 lines, 38
  cases) ported from `test_partition_fs.py`. Helper mapping:
  `expect_equal`→`expect`, `expect_true`→`check` (7 call sites needed a
  `reason` added — kairos `check` requires it), `fail`→local `_fail`,
  `private_result`→local `_private_result` (getattr + isinstance + cast).
- Added `test_catalog_has_no_exactus_strings` per Step 5.
- Known warning: `test_partition_zip_update_rejections` emits
  `UserWarning: Duplicate name: 'catalog.json'` — inherent to building the
  intentionally malformed duplicate-member zip fixture; same warning exists
  upstream in Exactus. Not suppressed.
- Gates: ruff clean, basedpyright 0, coverage 96% on `store.py`, full
  `tests/tools/stationer` suite 337 passed in 6m06s (no regressions).

### Task 3 — launcher runtime port

- Module: `tools/stationer/partition/launcher.py` ported from
  `partition_launcher.py`; conditional import block collapsed to one
  `from .store import ...`; `PackRecord`/`Recipe`/`Catalog`/`Json` stay
  `TYPE_CHECKING`-only.
- `closure` generalized to the plan signature
  `closure(*, components: Mapping[str, tuple[str, ...]], requested:
  tuple[str, ...]) -> tuple[str, ...]`; catalog adaptation via new
  `_requires(catalog)` helper used by `Runtime.ensure`/`environment`.
- `main` is now kw-only `main(*, catalog_path, arguments: tuple |
  None, replace_process)` per plan; `_maintenance` takes the tuple.
- Removed `conflict_copies` dependency, `_bundle_root`, and its call in
  `main` (Exactus-specific cleanup).
- Renames: `EXACTUS_TOOLS_*` env vars → `KAIROS_TOOLS_*`; `exactus-tools`
  cache dirs → `kairos-tools`; help text updated.
- Tests: 7 new cases in `test_launcher.py` — closure order/diamond/cycle/
  ghost, spawn-process lock serialization (line-interleave check),
  per-owner cache-root fallback, `main` dispatch through the injected
  `ProcessReplacement` seam (fake is `NoReturn` raising `SystemExit`,
  matching `execvpe`), ready-tree reuse, dependency-first env merge.
- Reuses `component_tree`/`publish`/`scan_recipe` from `test_store.py`
  rather than duplicating fixtures.
- Gates: ruff clean, basedpyright 0, partition suite 45 passed.

### Task 4 — generic tool model, bounded fetch, build target

- Modules: `partition/model.py` (`ToolSpec`, `ComponentSpec`,
  `resolve_components` over an injected mapping — drops Exactus
  Node/Playwright/GROUPS coupling), `partition/fetch.py` (`FetchError`,
  `FetchOptions(timeout_seconds, max_bytes, retries, allowed_schemes)`,
  `fetch(*, url, destination, options)` streaming to an atomic
  `mkstemp`+`replace` destination), `partition/target.py` (`BuildTarget`
  os/arch/abi triple).
- `fetch` uses the repo's `import_module("urllib.request")` +
  `build_opener` pattern (S310-safe, matches charter/district); HTTPS
  only by default, tests inject `{"http","https"}` for loopback servers.
- Added `Content-Length` reconciliation: CPython `read(amt)` silently
  returns short bodies, so a truncated stream now raises `FetchError`
  (verified mid-body abort leaves no destination or temp file).
- Tests: `test_model.py` (5) + `test_fetch.py` (5, scripted local
  `ThreadingHTTPServer`): scheme rejection, size cap, retry-then-fail,
  atomic write, transitive/tool-name resolution, frozen target.
- Rework repair: `builder.py` `remote_root` default `.stationer`
  (remote-home-relative; `/tmp` trips S108, `~` never expands under the
  argv-quoted remote commands); `PosixBuild` carrier + `_PosixLayout`
  split `build`/`worker_script` under the arg/statement limits;
  `test_real_pipelines.open_agent` widened to the `SshOpener` union.
- Gates: ruff clean, basedpyright 0 on `tools/stationer` +
  `tests/tools/stationer`, 81 tests pass.
| 4 | 6a6b3f0 | ruff 0, basedpyright 0, 10 tests, 81 suite pass | notes above |
| 5 | 194e285 | ruff 0, basedpyright 0, 5 CLI tests, 76 suite pass | notes below |

### Task 5 — partition CLI

- `tools/stationer/partition/cli.py`: `main(*, arguments) -> int` with
  `build` (component dirs -> catalog+packs, `--cache`, `--pack-target`),
  `verify` (`--deep`), `update --from/--to/--out` (delta packs + manifest),
  `rollback <root> <digest>` (restores `catalogs/<digest>.json`),
  `gc <root> [--dry-run]`.
- Registered in `tools/stationer/cli.py` as a `partition` subcommand with
  `nargs=REMAINDER`, dispatched inside `main()` before `load_config` so
  partition ops need no release.toml (keeps `_run` at its return limit).
- Tests: 5 cases covering build, corruption detection, delta pack count,
  rollback, and selective GC. Verified `partition --help` routes.
- Gates: ruff clean, basedpyright 0, 76 tests pass (partition + cli).

### Task 5A Step 1 — naming contract reconciliation

- `gh release view lake-terminal/v1.0.1`: tags are `<project>/v<version>`;
  assets are `<name>-<version>-<platform>[.<ext>]` (`lake-1.0.1-macos-arm64`,
  `lake_1.0.1_arm64.deb`, `BUILD.md`). No checksum asset shipped yet.
- Checksum name conflict: stationer writes `SHA256SUMS` (build_report,
  artifacts), district's updater reads `SHA256SUMS.txt` (update.py:72).
  Decision: `SHA256SUMS.txt` wins — it is the name the updater contract
  already demands; stationer's writer gains the suffix via
  `naming.CHECKSUM_NAME` when it produces release assets (Task 21+).
- Golden platform tags kept: `macos-arm64`, `linux-x86_64`, `windows-amd64`.

### Task 5A — shared foundation, lazy package, architecture guard

- New modules: `partition/checksums.py` (sha256 manifest read/write/
  verify, `write_sums/parse_sums/expected_digest/verify_file/file_digest`),
  `partition/json_types.py` (`JsonValue`, `JsonObject`),
  `tools/stationer/naming.py` (`Constants.checksum_name`,
  `asset_name`, `tag_name`, `parse_tag` for `<project>/v<version>`).
- `target.py`: `Platform` dataclass, `host_platform` (injected ambient
  values), `release_tag` — golden tags `macos-arm64`, `linux-x86_64`,
  `windows-amd64` verified.
- `versioning.is_newer`: semver ordering, stable > prerelease,
  `allow_prerelease` opt-in, malformed → False, `rc` suffix normalized.
- `store.atomic_bytes(private=True)`: 0o600 on POSIX.
- `fetch.fetch_bytes`/`fetch_json` wrappers.
- Lazy `tools/stationer/__init__.py`: `__getattr__` + `_SOURCES` map +
  `_PublicAttribute` union; `import tools.stationer.partition` verified
  builder-free in a subprocess.
- Repointed owners: `artifacts.checksum_directory` -> `checksums.write_sums`;
  `pyz_builder.archive_name` -> `naming.asset_name`; `builder.py` uses
  `remote_exposure.ExposureConstants` (charter seam) instead of a direct
  charter import.
- `tools/stationer/architecture_allowlist.toml` + AST guard
  `test_architecture.py`: partition-layer purity, no sibling-product
  imports outside sanctioned seams, execution-boundary allowlist
  (remote_builder/upload subprocess sites tagged with retiring phase).
- Style: repo-wide UPPER_CASE -> lower_case:Final inside @final classes
  (153 defs + call sites); stdlib-mirroring Protocols (`_PosixLock`,
  `_WindowsLock`, `_Termios`) intentionally keep real attribute names.
- Gates: ruff 0, basedpyright 0, stationer suite 393 passed / 1
  environmental failure (test_windows_pipeline_via_qemu_worker —
  baseline, needs a real Windows UTM guest).

### Phase 1 gate

- Stationer suite: 393 passed, 1 known environmental failure.
- Partition CLI round trip: 5 test_cli cases + architecture guard green.
- Tag: checkpoint/phase-1 on ae35eb0.

## 2026-10-25 — coverage fixes and build-piece cache (Claude session)

Coverage violations reported by `exactus --coverage_tests`:

| File | Reported | Measured on a clean run | Action |
|---|---|---|---|
| `tools/stationer/remote_builder.py` | 48.58% | 86% (the report came from an aborted run: top-level imports showed as uncovered) | none needed |
| `tools/stationer/__main__.py` | 0% | 0% → **100%** | `tests/tools/stationer/test_main.py` (16 tests) |
| `tools/stationer/partition/launcher.py` | 66.82% | 67% → **89%** | `tests/tools/stationer/partition/test_launcher_edges.py` (23 tests) |

Two `Runtime` branches in `launcher.py` ("Unsupported tool kind", "Duplicate
tool name") cannot be reached through a validated catalog; they remain
defensive and uncovered on purpose.

Task 22C (build-piece cache) added to the plan at the owner's request;
Slice A (keys and planning) implemented: `tools/stationer/build_cache/`,
23 tests, 100% coverage. Slices B–F open.

Not yet confirmed: the full `exactus --coverage_tests` gate (run started in
the background; result to be recorded here). The earlier baseline had one
environmental failure (`test_windows_pipeline_via_qemu_worker`, needs the
Windows QEMU worker) which can make the gate report "run did not complete".

### Gate result after the fixes (2026-10-25, `exactus --coverage_tests`)

- Findings 4 → 1. Resolved: `tools/stationer/__main__.py` (untested), `remote_builder.py` and `partition/launcher.py` (per-file minimum).
- 1398 tests ran and passed, 0 failed; Python coverage 94.0% (min 90), JavaScript 95.1%.
- Remaining finding: `coverage-evidence`. Pytest shard 0 exits with status -15 (SIGTERM) after the tests complete, so the evidence check reports "run did not complete". **Owner is handling this**; not investigated further from this side. Do not weaken the gate.

### Plan additions requested on 2026-10-25

- Task 22C Slice G: prepared pieces (unpacked, organized, pruned, smoke-tested).
- Task 22D: parallel runs, grouped payload, global + step progress.
- Task 22 now builds from one grouped payload per guest.

### Task 6 — maire scaffold (2026-10-25, Claude session)

- Files: `tools/maire/{__init__,__main__,cli,product,maire_entry}.py`, `pyproject.toml`, `templates/stationer.toml`, `README.md`; docs in `docs/tools/maire/`; tests in `tests/tools/maire/` (cli, main, product/manifest).
- Gates: ruff 0, `ruff format --check` clean, basedpyright 0 errors, 13 tests passed, coverage 98% (`maire_entry.py` 80%: the `if __name__ == "__main__"` false branch is unreachable when the script is run).
- Packaging proof: `uv build --wheel tools/maire` → `maire-0.1.0-py3-none-any.whl`; installed into a scratch venv, `maire --version`, `python -m maire --version`, `import maire`, and `maire/maire_entry.py` all work. No repo litter.
- Deviations from the plan text: relative imports inside `tools/maire` (so the code runs as `tools.maire` and as `maire`, like district); `--version` and `--help` are real, no placeholder subcommands.
- Findings recorded as R25 (L0 foundation is not a distribution, so a frozen/PyPI maire cannot import the partition engine) and R26 (generic pyz bootstrap should live once in stationer).
- Test helper duplication noted for Task 32C: `tests/tools/{stationer,conjure}/helpers.py` carry their own `expect/check`; maire's tests import stationer's for now.
- Not run: the full `exactus --coverage_tests` gate after adding maire; the owner is handling the unrelated -15 pytest-shard exit.

### Plan revision — updates live in maire (2026-10-25, owner request)

> Superseded the same day: `evocator` was merged into `maire` (see the entry "evocator merged into maire" below). The `tools/evocator` thin tool described here no longer exists in the plan.

- Update checking and management is now `maire.updates` with a public, easy-to-use `Updater` API (`check`, `plan`, `apply`); see Task 28A in the plan and the revision note in the spec's evocator section.
- `tools/evocator` becomes the thin tool (command, scheduler wiring, self-update, installer). `district` imports `maire.updates` directly. No evocator code has been written yet, so nothing needed to be undone.
- This was the owner's "maybe"; recommendation recorded as a design call. Revert path: move `tools/maire/updates/` back under `tools/evocator/` before Task 28.

### Plan addition — the skin wraps the whole app (2026-10-25, owner idea)

- Owner idea: the same thin shell that creates the pre-installer can wrap the finished application as a version-aware, download-on-demand launcher.
- Recorded as spec section "The skin: one thin shell, three modes" and plan Task 24A (`maire.shell`). No new binary: the skin is the small `maire` flavor in install / launch / update mode, composed from `partition/launcher`, `EnsurePython` and `maire.updates`.
- Task 28A gains `Updater.stage` and `Updater.ensure` for the skin. Ownership map gains the launcher row; `district/pyz_main.py` is retired in 32B. Effort for Phase 4 raised to 2.5–3 sessions.
- New risks R27–R31 (startup cost of onefile binaries, Windows has no exec, update during launch, trust of the download path, one skin for many apps). Trust and signing remain an open decision, not claimed solved.
- Nothing built; Task 24A starts with a throwaway startup-cost spike. Marked proposed until the owner confirms the open calls.

### Plan revision — evocator merged into maire (2026-10-25, owner decision)

- `tools/evocator` no longer exists in the plan. Updates are `maire.updates` and the `maire update` command; launching is the skin `maire.shell`. Projects are now 6 tools and 4 plugins (10, not 11); the layer table has one layer fewer (stationer and district are L3).
- Task 28 to 32 now live entirely under `tools/maire/updates/`; the scheduler runs `maire update --all --apply`; kill switch is `MAIRE_UPDATES_DISABLE=1`; update state lives under `~/.maire/updates/<project>/`.
- Task 28A gains the trust seam (`trust.check_root`, `ChecksumTrust` default) and a Step 1b to check whether Bowman can sign before any new crypto code. The partition catalog's `root_sha256` is the single value a later signature covers.
- Kept: the plan file name and the branch name still contain `evocator` (history and links). Code touched: only `tests/tools/stationer/test_architecture.py` (removed the dead sibling name).

### Owner priority: build layout first (2026-10-25)

- Owner direction: builds belong inside `build/`; existing content goes under `build/bin/...`; `build/lib/tools/<name>/` holds the frozen snapshots; installers and `lib` must exist for **all** plugins and packages (10 projects).
- Done: Task 20 (`layout.py`, routing, PyPI builder, publisher, docs) and the writer of Task 25 (`snapshot.py`). Existing `build/` migrated by rename into `build/bin/{linux,macos,windows}/<arch>/<abi>/tools/district` and `build/bin/pypi/tools/{bowman,district}`; `SHA256SUMS`, `artifacts.json`, `BUILD.md` rewritten and all 24 digests re-verified. `build/lib/tools/district/1.0.1` (28 files) and `build/lib/tools/bowman/0.1.0` (4 files) created and verified with `shasum -c`.
- Config: `maire`, `bowman`, `district` `pyproject.toml` wheel scratch moved from `.build-cache/` to `build/.work/<name>/`; stray `tools/maire/{build,maire.egg-info}` and `.build-cache` removed (they came from my direct `uv build`, contrary to my earlier "no repo litter" note).
- Task 6A in progress: `tests/tools/hermetic.py`, `tests/tools/conftest.py`, root-conftest hooks and `test_hermetic.py` (37 tests) pass; the dogfood step over the whole suite is the next check. Exception named `RealMachineAccessError` (the rules require the `Error` suffix).
- **Not yet true:** installers and `lib` for the other 4 tools (`charter`, `conjure`, `stationer`, `maire`) and the 4 plugins. That needs Task 21 (manifests and kinds for all 10) and real builds on Docker/VMs through `conjure`; nothing has been built for them yet.
- Not mine: `tests/tools/stationer/partition/test_launcher_runtime.py` appeared untracked with 26 ruff line-length errors.

### Tasks 7–9 — Maire model and declarative wizards (2026-10-25)

- Task 7: frozen typed answers, install requests, dependency specs, ordered
  effects and atomic versioned receipts. Schema 0 upgrades to schema 1;
  newer schemas fail with upgrade guidance.
- Task 8: portable expression AST (`Eq`, `In`, `HasValue`, `Not`, `And`,
  `Or`) with deterministic evaluation and validated JSON round trips.
- Task 9: renderer-independent fields, pages, transitions and the tool,
  extension and uninstall wizards. Validation covers required controls,
  control value types, progressive disclosure and file/directory paths.
- Integration: the wizard's automatic, browse, download and detected-Python
  choices now map directly into `InstallRequest`; `maire.model` and
  `maire.tree` are included in the wheel.
- Focused gates: 61 Maire tests passed before the integration cases were
  added; Ruff and BasedPyright were clean. Final gate results follow below.

### Task 10 — Injected discovery (2026-10-25)

- Added immutable `Environment` snapshots so discovery does not read ambient
  home, PATH or environment variables.
- Interpreter discovery covers PATH, uv, pyenv, conda and conventional
  system layouts; results are deduplicated, filtered to Python 3.13+ and
  sorted newest first with deterministic source/path tie-breaks.
- The existing six-product VS Code-compatible editor table now has one owner
  in Maire and detects editors by injected PATH or product directory. The
  four old installer copies remain until Task 27, as planned.
- Focused gate: 73 Maire tests passed; Ruff and BasedPyright reported zero
  diagnostics. Packaging verification and broader gates follow below.
- Better Design review found that the planned `Page` model left primary
  action labels to each renderer, which would produce ambiguous “Continue”
  controls and cross-platform drift. `Page.action` now carries an explicit
  outcome label for every interactive step; progress pages intentionally
  have no primary action.

---

## 2026-10-26 — District `tmux` shell promotion, Bowman status frame, hooks, and fresh audit

### Completed in this session

1. **Hook-to-`tmux` promotion with durable history (`tools/district/core.py`, `tools/district/cli.py`, `tools/district/hook_session.py`):**
   - `District.attach` and `HookSessions.ensure_tmux` promote hook-backed agent sessions (`codex`, `devin`, `claude-code`) into persistent `tmux` sessions (`district-<id>`) while preserving `id`, `uuid`, `agent`, `agent_session`, `surface`, `editor`, `cwd`, `workspace`, and `agent_state`.
   - `District._prepare_history` materializes SQLite `command_transcript` records into `~/.district/history/<id>/transcript.ansi` (replayed into `tmux` pane scrollback with `history-limit 50000`) and seeds `~/.district/history/<id>/.zsh_history` / `.bash_history` via `HISTFILE`.
2. **Bowman `tmux` layout, mouse scroll, persistent selection, and right-click menu (`tools/district/core.py`):**
   - `District.configure_tmux` applies `bowman.tmux.TmuxStatusManager` (`status-position bottom`, `status-interval 60`, `DISTRICT │ <id> │ <agent>` on the left, `<state> │ attached: <n> │ <cmd> │ Ctrl+K stop · Ctrl+B d detach │ %H:%M` on the right).
   - Enabled `mouse on` for terminal I/O scrollback (`copy-mode -e`), bound `MouseDragEnd1Pane` to `copy-pipe-no-clear pbcopy \; send-keys -X stop-selection` and `MouseDown1Pane` to `clear-selection`, and bound `MouseDown3Pane` / `MouseDown3StatusLeft` to `display-menu -O`.
3. **Devin hook parity & native PNG QR (`tools/district/devin.py`, `tools/district/hook_prompt.py`, `pyproject.toml`):**
   - `DevinHooks` registers and handles `SessionStart`, `UserPromptSubmit`, `PreToolUse` (`exec`), `PostToolUse` (`exec`), `PostToolUseFailure` (`exec`), `Stop`, `StopFailure`, and `SessionEnd`.
   - `DevinHooks.run_hook` injects `DEVIN_SESSION_ID`, `DISTRICT_AGENT=devin`, `DISTRICT_AGENT_SESSION`, `DISTRICT_SESSION_ID`, and `DISTRICT_SESSION_UUID` via `PreToolUse` `updatedInput` and tees live stdout/stderr into the session's `tmux` pane TTY (`#{pane_tty}`).
   - Calibrated `devin.{agent,vscode,desktop,plugin}` in `pyproject.toml` to use `presentation = "image"` (`ratio = 3.4`).
4. **`WatchTui` viewport bounding & change-only redraws (`tools/district/tui.py`):**
   - Bounded `WatchTui.render` to terminal `(columns, lines)` with a pinned bottom status bar and suppressed 1-second redraws when only `age_seconds` changes.

### Fresh Exactus Audit Summary (2026-10-26 12:02 UTC)

| Gate | Status | Details |
| --- | --- | --- |
| `docs` | **PASS** | 0 findings across 574 targets |
| `kwargs_typehints` | **PASS** | 0 findings across 468 Python files (100% signature hint coverage) |
| `readme` | **PASS** | 0 findings across 115 targets |
| `performance` | **PASS** | 0 findings |
| `lints` | **FAIL** | 150 findings across 17 files (2 Python `PY007`, 3 test `bad-assignment`, 3 `HTML002`, 142 JS/TS in `web/js/activity/*.js`, `passkeys.js`, `ansi.js`, and 2 JS test files) — cataloged in `TODO.md` §2 and `2026-10-26-district-frontend-roadmap.md` §22 |
| `coverage_tests` | **FAIL** | 1773 passed, 0 failed, 7 skipped (`--real-machine` VM/Docker tests in `test_real_pipelines.py` and `test_portable_installer_qemu.py`) |
