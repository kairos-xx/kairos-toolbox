# Kairos Toolbox & District Platform — Unified TODO & Technical Implementation Roadmap

<!-- ROADMAP_PROGRESS_DASHBOARD_START -->

## Overall implementation status

> Generated from real Markdown checkboxes outside fenced examples, HTML
> comments and this managed block. Only `[x]` counts as complete.
> Every checkbox counts equally, including parent and child items.
> These totals are not release-readiness evidence.

<div role="progressbar" aria-label="Roadmap completion" aria-valuenow="10" aria-valuemin="0" aria-valuemax="54" style="width:100%;height:1.5rem;background:#e5e7eb;border-radius:.75rem;overflow:hidden;">
<div style="width:18.5%;height:100%;background:hsl(22.2 80% 45%);"></div>
</div>
<p><strong>10/54 (18.5%)</strong></p>

**Done:** 10 · **Open:** 44 · **ONGOING:** 0 · **Total:** 54

### Priority progress

| Priority | Done | Open | Total | Progress |
| --- | ---: | ---: | ---: | ---: |
| P0 | 8 | 21 | 29 | 27.6% |
| P1 | 2 | 22 | 24 | 8.3% |
| P2 | 0 | 1 | 1 | 0.0% |

### Engineering category progress

> Categories come from explicit task labels in the source Markdown (legacy glyphs remain supported). Unmarked tasks are Uncategorized.

| Category | Done | Open | Total | Progress |
| --- | ---: | ---: | ---: | ---: |
| Frontend | 1 | 17 | 18 | 5.6% |
| Backend | 8 | 16 | 24 | 33.3% |
| Documentation | 0 | 0 | 0 | 0.0% |
| Testing / QA | 1 | 10 | 11 | 9.1% |
| DevOps / Release | 0 | 1 | 1 | 0.0% |
| Uncategorized | 0 | 0 | 0 | 0.0% |

### Workstream progress

| Workstream | Done | Open | Total | Progress |
| --- | ---: | ---: | ---: | ---: |
| [1. Done since the last audit](#1-done-since-the-last-audit) | 10 | 0 | 10 | 100.0% |
| [3. Immediate Queue — Exactus Gate & Lint Remediation (`PQ` / `LNT`)](#3-immediate-queue--exactus-gate--lint-remediation-pq--lnt) | 0 | 19 | 19 | 0.0% |
| [4. Platform & Subsystem Feature Queue](#4-platform--subsystem-feature-queue) | 0 | 21 | 21 | 0.0% |
| &nbsp;&nbsp;[4.1 District Core, `tmux` Engine, Hooks, & TUI (`DIS` / `TMX` / `HOK`)](#41-district-core-tmux-engine-hooks--tui-dis--tmx--hok) | 0 | 4 | 4 | 0.0% |
| &nbsp;&nbsp;[4.2 Delegated Authorization, Invitations, Passkeys, & Remote Pairing (`AUT`)](#42-delegated-authorization-invitations-passkeys--remote-pairing-aut) | 0 | 4 | 4 | 0.0% |
| &nbsp;&nbsp;[4.3 District Lite & Secure Remote Tunnel (`LIT`)](#43-district-lite--secure-remote-tunnel-lit) | 0 | 2 | 2 | 0.0% |
| &nbsp;&nbsp;[4.4 Browser Console, Activity Workspace, & Shared Frontend SDK (`WEB` / `ACT`)](#44-browser-console-activity-workspace--shared-frontend-sdk-web--act) | 0 | 5 | 5 | 0.0% |
| &nbsp;&nbsp;[4.5 Stationer Unified Backend & Partition Store (`STA`)](#45-stationer-unified-backend--partition-store-sta) | 0 | 2 | 2 | 0.0% |
| &nbsp;&nbsp;[4.6 Maire Declarative Installer, `Updater`, & `maire.shell` Skin (`MAI`)](#46-maire-declarative-installer-updater--maireshell-skin-mai) | 0 | 2 | 2 | 0.0% |
| &nbsp;&nbsp;[4.7 Conjure Guest Readiness & QEMU/UTM/Docker End-to-End Matrix (`CNJ` / `QEM`)](#47-conjure-guest-readiness--qemuutmdocker-end-to-end-matrix-cnj--qem) | 0 | 2 | 2 | 0.0% |
| [5. Design-Quality, CSS Token Hierarchy, & Omission Audit (`UI-D` / `UI-O`)](#5-design-quality-css-token-hierarchy--omission-audit-ui-d--ui-o) | 0 | 4 | 4 | 0.0% |

### Priority task matrix

| Task | P0 | P1 | P2 | P3 | Untriaged | Done |
| --- | :---: | :---: | :---: | :---: | :---: | :---: |
| [1. Done since the last audit](#1-done-since-the-last-audit) | | | | | | |
| [EV01 Backend](#1-done-since-the-last-audit) | ● |  |  |  |  | ● |
| [EV02 Backend](#1-done-since-the-last-audit) | ● |  |  |  |  | ● |
| [EV03 Backend](#1-done-since-the-last-audit) | ● |  |  |  |  | ● |
| [EV04 Backend](#1-done-since-the-last-audit) | ● |  |  |  |  | ● |
| [EV05 Backend](#1-done-since-the-last-audit) |  | ● |  |  |  | ● |
| [EV06 Backend](#1-done-since-the-last-audit) | ● |  |  |  |  | ● |
| [EV07 Backend](#1-done-since-the-last-audit) | ● |  |  |  |  | ● |
| [EV08 Backend](#1-done-since-the-last-audit) | ● |  |  |  |  | ● |
| [EV09 Frontend](#1-done-since-the-last-audit) |  | ● |  |  |  | ● |
| [EV10 Testing / QA](#1-done-since-the-last-audit) | ● |  |  |  |  | ● |
| [3. Immediate Queue — Exactus Gate & Lint Remediation (`PQ` / `LNT`)](#3-immediate-queue--exactus-gate--lint-remediation-pq--lnt) | | | | | | |
| [PQ01 Testing / QA](#3-immediate-queue--exactus-gate--lint-remediation-pq--lnt) | ● |  |  |  |  | ○ |
| [LNT-001 Backend](#3-immediate-queue--exactus-gate--lint-remediation-pq--lnt) | ● |  |  |  |  | ○ |
| [LNT-002 Backend](#3-immediate-queue--exactus-gate--lint-remediation-pq--lnt) | ● |  |  |  |  | ○ |
| [LNT-003 Testing / QA](#3-immediate-queue--exactus-gate--lint-remediation-pq--lnt) | ● |  |  |  |  | ○ |
| [LNT-004 Testing / QA](#3-immediate-queue--exactus-gate--lint-remediation-pq--lnt) | ● |  |  |  |  | ○ |
| [LNT-005 Testing / QA](#3-immediate-queue--exactus-gate--lint-remediation-pq--lnt) | ● |  |  |  |  | ○ |
| [LNT-006 Frontend](#3-immediate-queue--exactus-gate--lint-remediation-pq--lnt) | ● |  |  |  |  | ○ |
| [LNT-007 Frontend](#3-immediate-queue--exactus-gate--lint-remediation-pq--lnt) | ● |  |  |  |  | ○ |
| [LNT-008 Frontend](#3-immediate-queue--exactus-gate--lint-remediation-pq--lnt) | ● |  |  |  |  | ○ |
| [LNT-009 Frontend](#3-immediate-queue--exactus-gate--lint-remediation-pq--lnt) | ● |  |  |  |  | ○ |
| [LNT-010 Frontend](#3-immediate-queue--exactus-gate--lint-remediation-pq--lnt) | ● |  |  |  |  | ○ |
| [LNT-011 Frontend](#3-immediate-queue--exactus-gate--lint-remediation-pq--lnt) | ● |  |  |  |  | ○ |
| [LNT-012 Frontend](#3-immediate-queue--exactus-gate--lint-remediation-pq--lnt) | ● |  |  |  |  | ○ |
| [LNT-013 Frontend](#3-immediate-queue--exactus-gate--lint-remediation-pq--lnt) | ● |  |  |  |  | ○ |
| [LNT-014 Frontend](#3-immediate-queue--exactus-gate--lint-remediation-pq--lnt) | ● |  |  |  |  | ○ |
| [LNT-015 Frontend](#3-immediate-queue--exactus-gate--lint-remediation-pq--lnt) | ● |  |  |  |  | ○ |
| [LNT-016 Frontend](#3-immediate-queue--exactus-gate--lint-remediation-pq--lnt) | ● |  |  |  |  | ○ |
| [LNT-017 Testing / QA](#3-immediate-queue--exactus-gate--lint-remediation-pq--lnt) | ● |  |  |  |  | ○ |
| [PQ02 Testing / QA](#3-immediate-queue--exactus-gate--lint-remediation-pq--lnt) | ● |  |  |  |  | ○ |
| &nbsp;&nbsp;[4.1 District Core, `tmux` Engine, Hooks, & TUI (`DIS` / `TMX` / `HOK`)](#41-district-core-tmux-engine-hooks--tui-dis--tmx--hok) | | | | | | |
| [TMX-001 Backend](#41-district-core-tmux-engine-hooks--tui-dis--tmx--hok) |  | ● |  |  |  | ○ |
| [TMX-002 Backend](#41-district-core-tmux-engine-hooks--tui-dis--tmx--hok) |  | ● |  |  |  | ○ |
| [HOK-001 Backend](#41-district-core-tmux-engine-hooks--tui-dis--tmx--hok) |  | ● |  |  |  | ○ |
| [HOK-002 Backend](#41-district-core-tmux-engine-hooks--tui-dis--tmx--hok) |  |  | ● |  |  | ○ |
| &nbsp;&nbsp;[4.2 Delegated Authorization, Invitations, Passkeys, & Remote Pairing (`AUT`)](#42-delegated-authorization-invitations-passkeys--remote-pairing-aut) | | | | | | |
| [AUT-001 Backend](#42-delegated-authorization-invitations-passkeys--remote-pairing-aut) | ● |  |  |  |  | ○ |
| [AUT-002 Backend](#42-delegated-authorization-invitations-passkeys--remote-pairing-aut) | ● |  |  |  |  | ○ |
| [AUT-003 Backend](#42-delegated-authorization-invitations-passkeys--remote-pairing-aut) |  | ● |  |  |  | ○ |
| [AUT-004 Backend](#42-delegated-authorization-invitations-passkeys--remote-pairing-aut) |  | ● |  |  |  | ○ |
| &nbsp;&nbsp;[4.3 District Lite & Secure Remote Tunnel (`LIT`)](#43-district-lite--secure-remote-tunnel-lit) | | | | | | |
| [LIT-001 Backend](#43-district-lite--secure-remote-tunnel-lit) |  | ● |  |  |  | ○ |
| [LIT-002 Backend](#43-district-lite--secure-remote-tunnel-lit) |  | ● |  |  |  | ○ |
| &nbsp;&nbsp;[4.4 Browser Console, Activity Workspace, & Shared Frontend SDK (`WEB` / `ACT`)](#44-browser-console-activity-workspace--shared-frontend-sdk-web--act) | | | | | | |
| [WEB-001 Frontend](#44-browser-console-activity-workspace--shared-frontend-sdk-web--act) |  | ● |  |  |  | ○ |
| [WEB-002 Frontend](#44-browser-console-activity-workspace--shared-frontend-sdk-web--act) |  | ● |  |  |  | ○ |
| [WEB-003 Frontend](#44-browser-console-activity-workspace--shared-frontend-sdk-web--act) |  | ● |  |  |  | ○ |
| [WEB-004 Frontend](#44-browser-console-activity-workspace--shared-frontend-sdk-web--act) |  | ● |  |  |  | ○ |
| [ACT-001 Frontend](#44-browser-console-activity-workspace--shared-frontend-sdk-web--act) |  | ● |  |  |  | ○ |
| &nbsp;&nbsp;[4.5 Stationer Unified Backend & Partition Store (`STA`)](#45-stationer-unified-backend--partition-store-sta) | | | | | | |
| [STA-001 Backend](#45-stationer-unified-backend--partition-store-sta) |  | ● |  |  |  | ○ |
| [STA-002 DevOps / Release](#45-stationer-unified-backend--partition-store-sta) |  | ● |  |  |  | ○ |
| &nbsp;&nbsp;[4.6 Maire Declarative Installer, `Updater`, & `maire.shell` Skin (`MAI`)](#46-maire-declarative-installer-updater--maireshell-skin-mai) | | | | | | |
| [MAI-001 Backend](#46-maire-declarative-installer-updater--maireshell-skin-mai) |  | ● |  |  |  | ○ |
| [MAI-002 Backend](#46-maire-declarative-installer-updater--maireshell-skin-mai) |  | ● |  |  |  | ○ |
| &nbsp;&nbsp;[4.7 Conjure Guest Readiness & QEMU/UTM/Docker End-to-End Matrix (`CNJ` / `QEM`)](#47-conjure-guest-readiness--qemuutmdocker-end-to-end-matrix-cnj--qem) | | | | | | |
| [CNJ-001 Backend](#47-conjure-guest-readiness--qemuutmdocker-end-to-end-matrix-cnj--qem) |  | ● |  |  |  | ○ |
| [QEM-001 Testing / QA](#47-conjure-guest-readiness--qemuutmdocker-end-to-end-matrix-cnj--qem) |  | ● |  |  |  | ○ |
| [5. Design-Quality, CSS Token Hierarchy, & Omission Audit (`UI-D` / `UI-O`)](#5-design-quality-css-token-hierarchy--omission-audit-ui-d--ui-o) | | | | | | |
| [UI-D01 Frontend](#5-design-quality-css-token-hierarchy--omission-audit-ui-d--ui-o) |  | ● |  |  |  | ○ |
| [UI-D02 Testing / QA](#5-design-quality-css-token-hierarchy--omission-audit-ui-d--ui-o) |  | ● |  |  |  | ○ |
| [UI-O01 Testing / QA](#5-design-quality-css-token-hierarchy--omission-audit-ui-d--ui-o) |  | ● |  |  |  | ○ |
| [UI-O02 Testing / QA](#5-design-quality-css-token-hierarchy--omission-audit-ui-d--ui-o) |  | ● |  |  |  | ○ |

Regenerate: `python -m exactus.packages.todo_sync`  
Check freshness: `python -m exactus.packages.todo_sync --check`

<!-- ROADMAP_PROGRESS_DASHBOARD_END -->


Start with [task fields and categories](#task-schema-and-category-definitions)
and the [bespoke execution map](#bespoke-execution-map--district-first), then use
the owning checkbox and its detailed acceptance references. The
[generated progress appendix](#generated-progress-appendix) is a derived count,
not an implementation order or release certificate.

Canonical checklist: `TODO.md` (with companion roadmaps in
[`docs/superpowers/plans/2026-10-26-district-platform-roadmap.md`](docs/superpowers/plans/2026-10-26-district-platform-roadmap.md),
[`docs/superpowers/plans/2026-10-26-district-frontend-roadmap.md`](docs/superpowers/plans/2026-10-26-district-frontend-roadmap.md),
[`docs/superpowers/plans/2026-10-24-maire-evocator-partition.md`](docs/superpowers/plans/2026-10-24-maire-evocator-partition.md),
and [`docs/superpowers/plans/PROGRESS.md`](docs/superpowers/plans/PROGRESS.md)).
Run `PYTHONPATH=~/Exactus python3 -m exactus.packages.todo_sync --path TODO.md --no-html`
from the repository root to refresh the managed progress bar and matrix appendix.

## Task schema and category definitions

Every actionable checkbox uses this header, including nested subtasks:

```markdown
- [ ] **TASK-001** **P1** **Frontend** — Implement a specific observable behavior.
  Scope: identify the owning component, affected states and exclusions.
  Depends on: prerequisite task IDs or modules.
  Source: exact file paths, classes, and functions.
  Acceptance: describe the interaction, invariants, and evidence required to check this off.
```

Fields: **stable ID**, **priority**, **category**, then the description.
Use `- [x]` only when acceptance evidence exists. Preserve detailed specifications
and evidence beneath their owning task; historical completion is not current
release readiness.

### Category vocabulary

Assign one category by primary deliverable, not every technology mentioned.
Workstreams are surrounding headings, independent of categories. Split
independent deliverables into subtasks.

| Exact category | Definition and assignment boundary |
| --- | --- |
| Frontend | Browser screens (`index.html`, `console.html`, `activity.html`, `pair-probe.html`, `passkey-*.html`), JS modules (`tools/district/web/js/`), CSS custom-property hierarchy (`tools/district/web/css/`), PySide6 dialogs (`remote_pairing_qt.py`, `tools/maire/render/qt.py`), terminal TUI (`tui.py`), and accessibility behavior. |
| Backend | District session lifecycle (`core.py`, `cli.py`), `tmux`/ConPTY backends, provider hooks (`codex.py`, `claude.py`, `devin.py`, `hook_session.py`), SQLite persistence (`storage.py`, `activity_store.py`), FastAPI/WebSocket routes (`web.py`, `web_api.py`, `activity_api.py`), Bowman trust/URI/tmux DSL (`tools/bowman/`), Charter tunnels (`tools/charter/`), QRpen encoding (`tools/qrpen/`), District Lite (`tools/district_lite/`), Stationer backends (`tools/stationer/`), Maire model/updater (`tools/maire/`), and Conjure guest control (`tools/conjure/`). |
| Documentation | Specifications (`docs/superpowers/specs/`), roadmaps (`docs/superpowers/plans/`), tool handbooks (`docs/tools/*/`), directory `README.md` inventories, and CLI manuals. Documenting code changes does not complete their implementation. |
| Testing / QA | Automated unit/integration/contract/browser/QEMU tests (`tests/`), coverage gates (`exactus --coverage_tests`), static/AST/type checks (`exactus --lints`, `exactus --kwargs_typehints`, `exactus --docs`, `exactus --readme`), and runtime qualification evidence. |
| DevOps / Release | Packaging (`.pyz`, `.deb`, `.pkg`, `.msi`, PyPI wheels), `stationer` build pipelines, partition store (`build/lib/`, `build/bin/`), GitHub Actions workflows (`.github/workflows/`), code signing, and checksum manifests (`SHA256SUMS.txt`). |
| Uncategorized | Ownership is unresolved. Review and classify before implementation; this is not a miscellaneous implementation category. |

### Priority vocabulary

| Exact priority | Meaning |
| --- | --- |
| P0 | Blocks the core workflow, breaks an Exactus gate, or risks data loss, security bypass, or terminal/session corruption. |
| P1 | Required core functionality, architectural consolidation, or acceptance work after P0 blockers. |
| P2 | Secondary enhancement, UX refinement, or follow-up that is not a core blocker. |
| P3 | Optional polish or deferred improvement. |
| Untriaged | No unambiguous priority was recorded. Schedule explicitly; this does not mean P2 or low urgency. |

### Identity and maintenance rules

Existing IDs are permanent. Root tasks use subsystem-prefixed IDs (`EV`, `PQ`, `LNT`,
`DIS`, `TMX`, `HOK`, `AUT`, `LIT`, `WEB`, `ACT`, `STA`, `MAI`, `CNJ`, `QEM`, `REL`,
`SEC`, `UI-D`, `UI-O`); children receive their parent's ID with a numeric suffix.
Do not renumber after reordering. Every checkbox is one tracked obligation. Non-action
examples belong in prose or fenced code, not extra unchecked boxes.

---

## Bespoke execution map — District first

Start with the user's real end-to-end workflow:
**install District → start agent or user shell → see one 6-hex District ID & scannable QR → attach locally in a full `tmux` window with preserved history, Bowman status bar, mouse scroll, and persistent selection → observe/control in browser or phone via LAN/public Arrow → issue scoped invitation → connect from browser or District Lite → approve 6-digit challenge when policy requires → inspect & revoke grant → update/repair/uninstall cleanly via Stationer & Maire**.

### Reading order and authority

| Layer | Purpose | What it does not authorize |
| --- | --- | --- |
| This execution map | Choose one coherent slice, its prerequisites, and required proof. | Checking off referenced tasks or weakening any `AGENTS.md` / Exactus gate. |
| Section 1 (`EV*`) | Verified baseline evidence, completed repairs, and current gate state. | Treating focused test passes as whole-repository or VM-matrix completion. |
| Section 2 | Immediate queue and implementation handbook with exact file/class ownership. | Skipping TDD or inventing duplicate transport/storage paths. |
| Section 3 (`PQ*`, `LNT*`) | Exact remediation specification for all 150 `exactus --lints` findings and `coverage_tests`. | Using `noqa`, `type: ignore`, `@ts-ignore`, or linter exclusions. |
| Section 4 (`DIS`..`SEC`) | Subsystem feature, security, installer, and VM-matrix obligations. | Calling a phase complete while its exit criteria or negative security tests remain open. |
| Section 5 (`UI-D*`, `UI-O*`) | Visual hierarchy, 5-layer CSS custom-property architecture, and omission audit. | Bypassing the CSS token hierarchy or using `innerHTML` / runtime HTML parsing. |

### Dependency-led work packages

| Sequence | Work package and owning IDs | Prerequisites | Smallest useful delivery and stop condition |
| --- | --- | --- | --- |
| 0, gate integrity | Exactus zero-diagnostic baseline: `PQ01`–`PQ06`, `LNT-001`–`LNT-022` | Current checkout with `docs`, `kwargs_typehints`, `readme`, `performance` already green. | Resolve the 2 Python `PY007` findings, 3 `pyrefly` `bad-assignment` test findings, 3 `HTML002` inline script findings, and 142 JS/TS checkJs findings so `exactus --lints` exits 0 with 0 findings. |
| 1 | `tmux` shell fidelity & bidirectional hook streaming: `TMX-001`–`TMX-010`, `HOK-001`–`HOK-010` | Completed `District.configure_tmux` and `HookSessions.ensure_tmux` baseline (`EV07`–`EV10`). | Live `@district_state` updates on the `tmux` status bar during hook transitions (`ProviderState.record`, `CommandLifecycle`), incremental `transcript.ansi` delta sync on re-attach, and `CodexHooks`/`ClaudeHooks` live PTY tee parity with `DevinHooks`. |
| 2 | Delegated authorization enforcement & socket termination: `AUT-001`–`AUT-014` | `invitation.py`, `authorization_policy.py`, `observer_authorization.py`, `remote_grant.py`. | Every non-owner REST and WebSocket request revalidates its digest-backed grant (`district_observer` cookie or Bearer token); unauthorized District IDs return `403`; revoking a grant closes live WebSockets with `4403`. |
| 3 | Shared browser SDK & Lite/Sharing UI surfaces: `WEB-001`–`WEB-018`, `ACT-001`–`ACT-010` | Package 0 (`tsc`/ESLint clean) and Package 2 (scoped backend endpoints). | Extract modular `api/`, `model/`, `state/`, `components/` in `tools/district/web/js/`; ship Lite Observer mode (`console.html?mode=lite`) with zero global data leakage and the stepped Invitation/Authorization management UI (`index.html#/shares`). |
| 4 | District Lite & bounded remote tunnel broker: `LIT-001`–`LIT-010` | Package 2 grant issuance and `dlh1` `HostDescriptor` codec. | `district-lite.pyz` connects via `district <id> --host <dlh1> --connect`, persists receiver grant in `~/.district/remote/`, executes policy-checked broker commands (`pwd`, `ls`, `cat`, `stat`), and fails closed on revocation. |
| 5 | Stationer unified backend & `jostle` retirement: `STA-001`–`STA-012` | `tools/stationer/portable/` and `partition/store.py` (`EV01`–`EV05`). | One `StationerBackend` protocol (`discover`, `prepare`, `transfer`, `run`, `cleanup`) across native/portable, Docker, and QEMU/UTM targets with identical JSON `JobReceipt` outputs; delete legacy `jostle.zip`. |
| 6 | Maire declarative installer, `Updater` & `maire.shell` skin: `MAI-001`–`MAI-016` | `tools/maire/{model,tree,discovery,render,installer.py}` and `stationer.partition`. | Implement `tools/maire/updates/` (`Updater.{check,plan,stage,apply}` with `ChecksumTrust` root verification) and `tools/maire/shell/` (`install` \| `launch` \| `update` thin launcher), retiring `district/pyz_main.py`. |
| 7 | Conjure guest readiness & QEMU/UTM/Docker E2E matrix: `CNJ-001`–`CNJ-008`, `QEM-001`–`QEM-010` | Packages 5 and 6. | Unattended guest readiness via runner API, SSH, or curl/browser bootstrap (`CONJURE_SSH_READY`); run all 7 `--real-machine` tests across Docker Linux, UTM Linux (`Ubuntu 14.04` + modern Ubuntu), and UTM Windows (`Windows 2`) with snapshot restore. |
| 8 | Release matrix, signing, & security hardening: `REL-001`–`REL-008`, `SEC-001`–`SEC-010` | All earlier packages green. | Build and verify artifacts for all 6 tools and 4 plugins under `build/bin/` and `build/lib/`, publish `SHA256SUMS.txt`, and complete rate-limit, CSRF, symlink/path-race, and rotation audits. |

### Slice handoff contract

Before coding any task below, verify and record beneath the owning checkbox:
1. **`Scope`**: exact user-visible behavior, owning module, and excluded adjacent features.
2. **`Depends on`**: prerequisite task IDs and backend/frontend contracts.
3. **`Source`**: exact file paths, classes, method signatures, and SQLite/JSON/CSS identifiers.
4. **`Acceptance`**: unit, contract, browser/TUI, and negative security checks required to mark `[x]`.
5. **`Evidence`**: exact command run, test count, Exactus report run ID, and retained screenshot/receipt path.
6. **`Known limits`**: any environmental or cross-platform scope not covered by the slice.

---

## 1. Done since the last audit

- [x] **EV01** **P0** **Backend** — **Stationer `zstd_portable`, content-addressed partition store, and launcher runtime ported.**
  Scope: `tools/stationer/partition/{zstd_portable,store.py,launcher.py,model.py,fetch.py,target.py,cli.py,checksums.py}` and `tools/stationer/naming.py`.
  Evidence: Commits `6e25494`, `3aa4c32`, `4da722c`, `6a6b3f0`, `194e285`, `ae35eb0`; 393 Stationer tests pass, `SHA256SUMS.txt` contract unified, AST architecture allowlist (`test_architecture.py`) green.
- [x] **EV02** **P0** **Backend** — **Maire declarative model, expression AST, wizard tree, injected discovery, and Qt renderer implemented.**
  Scope: `tools/maire/{model,tree,discovery,render,installer.py}` and `tools/district/portable_installer.py`.
  Evidence: `tests/tools/maire/{test_model,test_expr,test_wizard,test_discovery,test_loader,test_qt,test_installer,test_cli,test_main,test_product}.py` pass; `Page.action` outcome labels verified.
- [x] **EV03** **P0** **Backend** — **Canonical District 6-hex address space, idle reaper, and observer presence leases implemented.**
  Scope: `tools/district/{models.py,idle_policy.py,idle_reaper.py,web.py,url_handler.py,terminal_open.py}`.
  Evidence: `tests/tools/district/test_idle_cleanup.py` passes; `/district/session/v1/<id>`, `/history`, `/history/<cmd>/line/<n>`, and `/metrics` support `?json` and `?shell` (with `curl` bootstrap fallback to `district-lite.pyz` + `SHA256SUMS.txt`).
- [x] **EV04** **P0** **Backend** — **Delegated authorization, opaque invitations, passkeys, and 6-digit PySide6 host approval implemented.**
  Scope: `tools/district/{invitation.py,authorization_policy.py,observer_authorization.py,remote_grant.py,remote_client.py,remote_pairing.py,remote_pairing_api.py,remote_pairing_qt.py,passkeys.py,network_origin.py,public_link.py,receiver_audit.py}` and `tools/district_lite/{__main__.py,remote.py}`.
  Evidence: `tests/tools/district/{test_invitation,test_lite,test_passkeys,test_network_origin,test_remote_pairing,test_remote_pairing_api,test_web_remote_pairing}.py` pass.
- [x] **EV05** **P1** **Backend** — **District Activity SQLite time-series store, process-tree sampler, I/O chunk recorder, and REST/WS API implemented.**
  Scope: `tools/district/{activity_model.py,activity_store.py,activity_sampler.py,activity_io.py,activity_api.py}` and `tools/district/web/{activity.html,css/activity.css,js/activity/}`.
  Evidence: `tests/tools/district/test_activity.py` and `tests/tools/district/js/activity.test.mjs` pass.
- [x] **EV06** **P0** **Backend** — **Hook-to-`tmux` session promotion with durable ANSI scrollback transcript and shell `HISTFILE` seeding.**
  Scope: `District.attach`, `District.spawn`, `District._create_tmux_session`, `District._prepare_history` in `tools/district/core.py` and `Cli.attach` in `tools/district/cli.py`.
  Evidence: `test_service_attach_promotes_hook_session_with_history_and_tmux_frame` in `tests/tools/district/test_core.py` passes; verified live on `district-45a264` (`history_size=2044`) and `district-26b908`.
- [x] **EV07** **P0** **Backend** — **Bowman `tmux` status-bar frame, mouse I/O scrollback, persistent selection (`copy-pipe-no-clear` + `stop-selection`), and persistent right-click menu (`display-menu -O`).**
  Scope: `District.configure_tmux` and `District._tmux_menu_bindings` in `tools/district/core.py` consuming `bowman.tmux.TmuxStatusManager`.
  Evidence: `tests/tools/district/test_core.py` (28 passed) and live verification in `district-26b908` / `district-45a264` (`status-interval 60`, `mouse on`, `set-clipboard on`, `MouseDragEnd1Pane` bound to `copy-pipe-no-clear pbcopy \; send-keys -X stop-selection`, `MouseDown3Pane` bound to `display-menu -O`).
- [x] **EV08** **P0** **Backend** — **Automatic agent shell assignment, Devin hook parity, native PNG QR calibration, and live `tmux` PTY mirroring.**
  Scope: `tools/district/{devin.py,hook_session.py,hook_prompt.py}` and `pyproject.toml` (`[tool.qrpen.calibration.devin.{agent,vscode,desktop,plugin}]`).
  Evidence: `tests/tools/district/{test_hooks.py,test_native_hooks.py}` and `tests/tools/qrpen/test_api.py` (51 passed); verified live in Devin session `26b908` (`DISTRICT_SESSION_ID=26b908` injected via `PreToolUse` `updatedInput` and stdout/stderr mirrored to `#{pane_tty}` without `__DISTRICT_START_`/`__DISTRICT_END_` markers).
- [x] **EV09** **P1** **Frontend** — **`WatchTui` viewport height/width bounding, pinned reverse-video District status bar, and change-only redraws.**
  Scope: `WatchTui.render`, `WatchTui.once`, `WatchTui.run`, `WatchTui._frame_signature` in `tools/district/tui.py`.
  Evidence: `tests/tools/district/test_tui.py` and `tests/tools/district/test_gate_coverage.py` pass.
- [x] **EV10** **P0** **Testing / QA** — **Exactus `docs`, `kwargs_typehints`, `readme`, and `performance` gates verified PASS.**
  Scope: Repository-wide Exactus unified run `c08a94991843436cbe63984ded8f1a2e` (2026-10-26 12:02 UTC).
  Evidence: `EXACTUS_RESULTS/DOCS/result.md` (0 findings / 574 files), `EXACTUS_RESULTS/KWARGS_TYPEHINTS/result.md` (0 findings / 468 files, 100.0% hint coverage), `EXACTUS_RESULTS/README/result.md` (0 findings / 115 files), `EXACTUS_RESULTS/PERFORMANCE/result.md` (0 findings); `1773 passed, 0 failed, 7 skipped` in `EXACTUS_RESULTS/COVERAGE_TESTS/TESTS/result.md`.

---

## 2. Implementation handbook for the next agent

### Start here, in this order

1. **Inspect active gate reports before touching code:**
   Read `EXACTUS_RESULTS/LINTS/result.md`, `EXACTUS_RESULTS/DOCS/result.md`, `EXACTUS_RESULTS/KWARGS_TYPEHINTS/result.md`, `EXACTUS_RESULTS/README/result.md`, and `EXACTUS_RESULTS/COVERAGE_TESTS/result.md`.
2. **Respect all `AGENTS.md` invariants:**
   - Every Python local variable, parameter, and return value must carry an explicit type annotation; every call site must use keyword arguments where supported (`exactus --kwargs_typehints`).
   - Group module-level constants inside `@final class Constants:` with `Final[...]` annotations.
   - Never introduce `noqa`, `type: ignore`, `@ts-ignore`, `eslint-disable`, or `stylelint-disable`.
   - Never use `innerHTML`, `outerHTML`, `insertAdjacentHTML`, or `DOMParser` in owned JavaScript.
   - All owned CSS must obey the 5-layer custom-property hierarchy (`primary`/`dynamic` -> `base` -> `catalog` -> `semantic` -> component rule) with no terminal `calc()`, `min()`, `max()`, `clamp()`, `minmax()`, `color-mix()`, or `repeat()`.
3. **Rebuild and install the local `.pyz` whenever `tools/district` changes:**
   ```bash
   uv run --python 3.13 python -m tools.stationer --project tools/district --manifest tools/district/templates/stationer.toml --output build/local-district --platform macos --format pyz
   /opt/anaconda3/bin/python build/local-district/bin/macos/arm64/native/tools/district/pyz/district-1.0.1-macos-arm64.pyz run install --yes --force --quiet
   ```
   Otherwise `~/.local/bin/district` will continue running an older installed archive.

### Current source ownership and where to put changes

| Area | Source of truth | Test / acceptance entry point |
| --- | --- | --- |
| District CLI dispatch & table/history formatting | `tools/district/cli.py`, `tools/district/district_entry.py` | `tests/tools/district/test_cli_coverage.py`, `test_gate_coverage.py` |
| Session lifecycle, `tmux` backend, Bowman status bar, history materialization | `tools/district/core.py`, `tools/district/models.py` | `tests/tools/district/test_core.py`, `test_foundation.py` |
| Provider hooks & live PTY mirroring (`codex`, `claude-code`, `devin`, `cursor`) | `tools/district/{codex,claude,devin,cursor,hook_session,hook_prompt,provider_state}.py` | `tests/tools/district/{test_hooks,test_native_hooks}.py` |
| Terminal TUI (`district --watch`, fallback viewer) | `tools/district/tui.py` | `tests/tools/district/test_tui.py` |
| SQLite persistence (sessions, commands, events, Bowman URIs, observers) | `tools/district/storage.py`, `tools/district/bowman_store.py` | `tests/tools/district/{test_foundation,test_uri_registry}.py` |
| Activity sampler, time-series SQLite store, I/O chunks, REST/WS API | `tools/district/activity_{model,store,sampler,io,api}.py` | `tests/tools/district/test_activity.py` |
| Delegated authorization, invitations, remote grants, passkeys, 6-digit approval | `tools/district/{invitation,authorization_policy,observer_authorization,remote_grant,remote_client,remote_pairing,remote_pairing_api,remote_pairing_qt,passkeys,network_origin,public_link}.py` | `tests/tools/district/{test_invitation,test_passkeys,test_network_origin,test_remote_pairing,test_remote_pairing_api,test_web_remote_pairing}.py` |
| District Lite standalone receiver & bootstrap | `tools/district_lite/{__main__,remote}.py` | `tests/tools/district/test_lite.py` |
| FastAPI web dashboard, canonical GET routes, WebSocket streams | `tools/district/{web,web_api,pairing,links,exposure,startup}.py` | `tests/tools/district/{test_web_api,test_web_assets,test_web_coverage,test_web_pairing,test_idle_cleanup}.py` |
| Web frontend HTML/CSS/JS (overview, console, activity, pairing, passkeys) | `tools/district/web/{index,console,activity,pair-probe,passkey-auth,passkey-enroll}.html`, `css/*.css`, `js/**/*.js` | `tests/tools/district/js/{app,palette,pure,uris,activity,fonts}.test.mjs` |
| Bowman URI trust boundary, shortener, & typed `tmux` status DSL | `tools/bowman/{uri,link,shortener,tmux,security,trust,validity}.py` | `tests/tools/bowman/{test_link,test_shortener,test_tmux,test_security,test_hardening}.py` |
| QRpen matrix encoder, PNG/SVG/hook exporters, & surface calibration | `tools/qrpen/{api,engine,config,models,cli}.py` | `tests/tools/qrpen/test_api.py` |
| Stationer build pipelines, partition store, & portable C launcher | `tools/stationer/{builder,pyz_builder,portable_backend,api}.py`, `tools/stationer/partition/`, `tools/stationer/portable/` | `tests/tools/stationer/{test_builder,test_portable_backend,test_portable_installer_qemu,test_real_pipelines}.py`, `tests/tools/stationer/partition/` |
| Maire declarative installer model, expression AST, discovery, & PySide6 UI | `tools/maire/{installer,cli,product}.py`, `tools/maire/{model,tree,discovery,render}/` | `tests/tools/maire/{test_model,test_expr,test_wizard,test_discovery,test_loader,test_qt,test_installer}.py` |
| Conjure guest SSH/HTTP readiness & QEMU snapshot management | `tools/conjure/{cli,ssh_installer,http_control,qemu_snapshot,utm_runner}.py` | `tests/tools/conjure/test_ssh_installer.py` |

---

## 3. Immediate Queue — Exactus Gate & Lint Remediation (`PQ` / `LNT`)

- [ ] **PQ01** **P0** **Testing / QA** — **Zero out all 150 `exactus --lints` findings across Python, HTML, and JavaScript/TypeScript.**
  Scope: Bring `EXACTUS_RESULTS/LINTS/result.md` from 150 findings (137 errors, 13 warnings across 17 files) to 0 findings without any suppression comments or config exclusions.
  Depends on: `LNT-001` through `LNT-018`.
  Source: `tools/district/`, `tests/tools/district/`.
  Acceptance: `exactus --lints` exits `0` with `0 findings across 590 of 590 eligible targets`.
  - [ ] **LNT-001** **P0** **Backend** — **Fix `PY007` in `tools/district/core.py:508` (`District.configure_tmux`).**
    Scope: `configure_tmux` is decorated with `@staticmethod` while referencing `District._tmux_menu_bindings()`.
    Source: `tools/district/core.py` (`District.configure_tmux`).
    Acceptance: Change `@staticmethod` to `@classmethod`, add `cls` as first parameter, call `*cls._tmux_menu_bindings()`, and verify `PY007` is resolved in `exactus --lints`.
  - [ ] **LNT-002** **P0** **Backend** — **Fix `PY007` in `tools/district/hook_session.py:129` (`HookSessions.ensure`).**
    Scope: `HookSessions.ensure` is decorated with `@staticmethod` while referencing `HookSessions.ensure_tmux(home=home, entry=resolved)`.
    Source: `tools/district/hook_session.py` (`HookSessions.ensure`).
    Acceptance: Change `@staticmethod` to `@classmethod`, add `cls` as first parameter, call `cls.ensure_tmux(home=home, entry=resolved)`, and verify `PY007` is resolved in `exactus --lints`.
  - [ ] **LNT-003** **P0** **Testing / QA** — **Fix `pyrefly` `bad-assignment` in `tests/tools/district/test_idle_cleanup.py`.**
    Scope: Resolve `LINTS-014` (`bad-assignment`) reported by `pyrefly` in `test_idle_cleanup.py`.
    Source: `tests/tools/district/test_idle_cleanup.py`.
    Acceptance: `uv run --python 3.13 pyrefly check tests/tools/district/test_idle_cleanup.py` exits `0` with `0 errors`.
  - [ ] **LNT-004** **P0** **Testing / QA** — **Fix `pyrefly` `bad-assignment` in `tests/tools/district/test_invitation.py`.**
    Scope: Resolve `LINTS-015` (`bad-assignment`) reported by `pyrefly` in `test_invitation.py`.
    Source: `tests/tools/district/test_invitation.py`.
    Acceptance: `uv run --python 3.13 pyrefly check tests/tools/district/test_invitation.py` exits `0` with `0 errors`.
  - [ ] **LNT-005** **P0** **Testing / QA** — **Fix `pyrefly` `bad-assignment` in `tests/tools/district/test_web_remote_pairing.py`.**
    Scope: Resolve `LINTS-016` (`bad-assignment`) reported by `pyrefly` in `test_web_remote_pairing.py`.
    Source: `tests/tools/district/test_web_remote_pairing.py`.
    Acceptance: `uv run --python 3.13 pyrefly check tests/tools/district/test_web_remote_pairing.py` exits `0` with `0 errors`.
  - [ ] **LNT-006** **P0** **Frontend** — **Extract inline `<script>` from `tools/district/web/pair-probe.html` (`HTML002`).**
    Scope: Resolve `LINTS-011` (`HTML002` at line 38) by moving the LAN probe script to `/assets/js/pair-probe.js`.
    Source: `tools/district/web/pair-probe.html`, `tools/district/web/js/pair-probe.js`, `tools/district/web.py`, `tools/district/web/js/README.md`.
    Acceptance: `pair-probe.html` has zero inline `<script>` blocks, passes probe parameters via `data-lan-probe` / `data-continue-url` attributes, `tests/tools/district/test_web_remote_pairing.py` passes, and `exactus --readme` + `exactus --lints` report 0 findings on `pair-probe.html`.
  - [ ] **LNT-007** **P0** **Frontend** — **Extract inline `<script>` from `passkey-auth.html` and `passkey-enroll.html` (`HTML002`).**
    Scope: Resolve `LINTS-012` (`passkey-auth.html:29`) and `LINTS-013` (`passkey-enroll.html:33`) by moving page bootstrap logic into `tools/district/web/js/passkeys.js`.
    Source: `tools/district/web/passkey-auth.html`, `tools/district/web/passkey-enroll.html`, `tools/district/web/js/passkeys.js`.
    Acceptance: Both HTML files load `<script type="module" src="/assets/js/passkeys.js"></script>` with `data-passkey-mode="authenticate"|"register"` on `<body>` and zero inline `<script>` blocks; `test_passkeys.py` and `test_web_remote_pairing.py` pass.
  - [ ] **LNT-008** **P0** **Frontend** — **Resolve all 21 TypeScript checkJs findings in `tools/district/web/js/passkeys.js`.**
    Scope: Fix `LINTS-130` through `LINTS-150` (`TS2769`, `TS2339`, `TS7006`, `TS2739`, `TS2741`, `TS2345`).
    Source: `tools/district/web/js/passkeys.js`.
    Acceptance: Define JSDoc `@typedef` for `RawCredentialDescriptor`, `RawCreationOptions`, `RawRequestOptions`, `EnrollBeginResponse`, and `AuthBeginResponse`; return `ArrayBuffer` from `PasskeyClient.bytes`; narrow `credential` with `instanceof PublicKeyCredential` and `credential.response` with `instanceof AuthenticatorAttestationResponse` / `instanceof AuthenticatorAssertionResponse`.
  - [ ] **LNT-009** **P0** **Frontend** — **Resolve all 32 `dot-notation` findings in `tools/district/web/js/activity/model.js`.**
    Scope: Fix `LINTS-018` through `LINTS-049` (`dot-notation` on lines 33–68).
    Source: `tools/district/web/js/activity/model.js`.
    Acceptance: Add JSDoc `@typedef` for `RawProcessPayload`, `RawSessionPayload`, and `RawDashboardSnapshot`; replace all `row["pid"]`, `row["parentPid"]`, `row["name"]`, `row["command"]`, `row["cpuPercent"]`, `row["rssBytes"]`, `row["readBytes"]`, `row["writeBytes"]`, `row["ports"]`, `row["processes"]`, `row["id"]`, `row["agent"]`, `row["state"]`, `row["cwd"]`, `row["ageSeconds"]`, `row["networkBytesSupported"]`, `payload["server"]`, `payload["sessions"]`, and `payload["sampleMs"]` bracket lookups with dot notation.
  - [ ] **LNT-010** **P0** **Frontend** — **Resolve all 35 JS/TS findings in `tools/district/web/js/activity/tree.js`.**
    Scope: Fix `LINTS-008`, `LINTS-009` (`JS001`), and `LINTS-090` through `LINTS-122` (`TS7006`, `TS7053`, `TS4111`, `TS2339`, `TS2345`).
    Source: `tools/district/web/js/activity/tree.js`.
    Acceptance: Convert `header` and `metric` to `static` arrow methods; add JSDoc `@param` types for `container`, `rows`, `state`, `row`, `process`; type the metric label lookup map; use bracket notation for `dataset["activityMetric"]`, `dataset["metric"]`, `dataset["processKey"]`, `dataset["depth"]`, `dataset["dist"]`, and `dataset["focusMetric"]`.
  - [ ] **LNT-011** **P0** **Frontend** — **Resolve all 30 JS/TS findings in `tools/district/web/js/activity/activity.js`.**
    Scope: Fix `LINTS-003`–`LINTS-005` (`JS001`), `LINTS-017` (`no-void`), and `LINTS-053`–`LINTS-078` (`TS7008`, `TS2339`, `TS7006`, `TS7034`, `TS7005`, `TS4111`, `TS2345`, `TS2412`, `TS2531`).
    Source: `tools/district/web/js/activity/activity.js`.
    Acceptance: Convert `flatten`, `setConnection`, `renderNavigation` to `static` arrow methods; annotate `this.processes`; type `CustomEvent` detail payloads; replace `void` operator with `.catch(...)`; add null guards and `dataset["connected"]` bracket access.
  - [ ] **LNT-012** **P0** **Frontend** — **Resolve all 7 JS/TS findings in `tools/district/web/js/activity/widgets.js`.**
    Scope: Fix `LINTS-010` (`JS001`) and `LINTS-123`–`LINTS-128` (`TS7006`, `TS4111`, `TS7053`).
    Source: `tools/district/web/js/activity/widgets.js`.
    Acceptance: Convert `badge` to a `static` arrow method, add JSDoc `@param` annotations, and use bracket notation for `dataset["activityMetric"]` and `dataset["sel"]`.
  - [ ] **LNT-013** **P0** **Frontend** — **Resolve all 5 JS/TS findings in `tools/district/web/js/activity/gantt.js` and `css/activity.css`.**
    Scope: Fix `LINTS-006`, `LINTS-007` (`JS005` static inline custom properties) and `LINTS-080`–`LINTS-082` (`TS2339`, `TS4111`).
    Source: `tools/district/web/js/activity/gantt.js`, `tools/district/web/css/activity.css`.
    Acceptance: Move static `--dynamic-mon-bar-left: 0%` and `--dynamic-mon-bar-width: 100%` defaults into `.mon-b` in `activity.css`, add JSDoc `@param` type for `process`, and use `dataset["heat"]`.
  - [ ] **LNT-014** **P0** **Frontend** — **Resolve all 4 JS/TS findings in `tools/district/web/js/activity/shellio.js`.**
    Scope: Fix `LINTS-050` (`no-useless-assignment`) and `LINTS-084`–`LINTS-086` (`TS7006`).
    Source: `tools/district/web/js/activity/shellio.js`.
    Acceptance: Remove unused `let decoded = ""` initializer at line 9 and add `@param` types for `container`, `rows`, and `row`.
  - [ ] **LNT-015** **P0** **Frontend** — **Resolve all 3 TS findings in `tools/district/web/js/activity/timeline.js`.**
    Scope: Fix `LINTS-087`–`LINTS-089` (`TS7006` implicit `any` on `event` parameters at lines 13–15).
    Source: `tools/district/web/js/activity/timeline.js`.
    Acceptance: Add `@param {PointerEvent} event` JSDoc annotations to all timeline pointer handlers.
  - [ ] **LNT-016** **P0** **Frontend** — **Resolve `TS7006` in `activity/api.js:51`, `TS4111` in `activity/heat.js:7`, and `TS4111` in `ansi.js:179`.**
    Scope: Fix `LINTS-079`, `LINTS-083`, and `LINTS-129`.
    Source: `tools/district/web/js/activity/api.js`, `tools/district/web/js/activity/heat.js`, `tools/district/web/js/ansi.js`.
    Acceptance: Add JSDoc `@param` type on `api.js:51` and replace `.dataset.level` / `.dataset.terminalLine` with `.dataset["level"]` / `.dataset["terminalLine"]`.
  - [ ] **LNT-017** **P0** **Testing / QA** — **Resolve `TS4111` in `tests/tools/district/js/app.test.mjs:78` and `TS2345` in `tests/tools/district/js/pure.test.mjs:394`.**
    Scope: Fix `LINTS-051` and `LINTS-052`.
    Source: `tests/tools/district/js/app.test.mjs`, `tests/tools/district/js/pure.test.mjs`.
    Acceptance: Use `dataset["terminalLine"]` in `app.test.mjs:78` and include `output: ""` in the `Transcript` test fixture in `pure.test.mjs:394`.

- [ ] **PQ02** **P0** **Testing / QA** — **Resolve `exactus --coverage_tests` orchestrator completion and `--real-machine` test policy.**
  Scope: `EXACTUS_RESULTS/COVERAGE_TESTS/result.md` reports `0 failed tests` and `0 coverage violations` (`1773 passed`, `7 skipped` requiring `--real-machine`), but the tool worker exits with status 1 (`the tool exited without writing a report`) when skipped tests or shard termination occur.
  Depends on: `PQ01`.
  Source: `tests/tools/conftest.py`, `tests/tools/stationer/test_real_pipelines.py`, `tests/tools/stationer/test_portable_installer_qemu.py`.
  Acceptance: Determine whether `exactus --coverage_tests` requires `--real-machine` enabled or whether a shard subprocess leaves a background child alive causing SIGTERM; ensure `exactus --coverage_tests` writes its final PASS report cleanly.

---

## 4. Platform & Subsystem Feature Queue

### 4.1 District Core, `tmux` Engine, Hooks, & TUI (`DIS` / `TMX` / `HOK`)

- [ ] **TMX-001** **P1** **Backend** — **Propagate live `@district_state` transitions to `tmux` status bars during hook events.**
  Scope: Update `@district_state` (`IDLE`, `THINKING`, `EXECUTING`, `WAITING_FOR_USER`, `DEAD`) on live `district-<id>` `tmux` sessions immediately when `ProviderState.record` or `CommandLifecycle` runs.
  Depends on: `EV07`.
  Source: `tools/district/provider_state.py`, `tools/district/lifecycle.py`, `tools/district/core.py` (`District.configure_tmux`).
  Acceptance: When `ProviderState.record` or `CommandLifecycle._update_entry` transitions a session with `entry.backend == "tmux"` and `entry.session`, `District.configure_tmux` updates `@district_state` and refreshes the `tmux` status bar; verified by unit test in `tests/tools/district/test_native_hooks.py`.
- [ ] **TMX-002** **P1** **Backend** — **Incremental transcript and shell history delta synchronization on re-attach.**
  Scope: Append newly recorded SQLite `command_transcript` entries to `~/.district/history/<id>/transcript.ansi` and `.zsh_history`/`.bash_history` when re-attaching to an already-promoted `tmux` session.
  Depends on: `EV06`.
  Source: `tools/district/core.py` (`District._prepare_history`, `District.attach`).
  Acceptance: Commands recorded while detached are appended to `transcript.ansi` and `.zsh_history` without duplicating earlier entries; verified in `tests/tools/district/test_core.py`.
- [ ] **HOK-001** **P1** **Backend** — **Live `tmux` PTY stdout/stderr tee mirroring for `CodexHooks` and `ClaudeHooks`.**
  Scope: Bring `CodexHooks.run_hook` (`tools/district/codex.py`) and `ClaudeHooks.run_hook` (`tools/district/claude.py`) to full parity with `DevinHooks.run_hook` (`EV08`) by exporting `DISTRICT_SESSION_ID=<entry.id>` and teeing command output to `HookSessions.pane_tty(entry=entry)` when a live `tmux` pane exists.
  Depends on: `EV08`.
  Source: `tools/district/codex.py`, `tools/district/claude.py`, `tools/district/hook_session.py`.
  Acceptance: `PreToolUse` in Codex and Claude Code exports `DISTRICT_SESSION_ID` and mirrors output to `#{pane_tty}` when available; verified in `tests/tools/district/test_hooks.py` and `test_native_hooks.py`.
- [ ] **HOK-002** **P2** **Backend** — **Human-readable fallback names for hook sessions without provider session titles.**
  Scope: Ensure hook entries display stable, human-readable names/summaries in browser and CLI surfaces rather than raw UUIDs or empty labels.
  Depends on: `EV06`.
  Source: `tools/district/hook_session.py`, `tools/district/web.py`.
  Acceptance: Sessions created via hooks expose a deterministic readable label (`<agent> · <workspace-basename> · <short-id>`); verified in `test_native_hooks.py`.

### 4.2 Delegated Authorization, Invitations, Passkeys, & Remote Pairing (`AUT`)

- [ ] **AUT-001** **P0** **Backend** — **Enforce digest-backed `ObserverAuthorization` revalidation across all REST and WebSocket endpoints.**
  Scope: Every request carrying the `district_observer` cookie (`WebConstants.observer_cookie`) or `Authorization: Bearer <token>` must revalidate revocation, expiry, allowed District IDs, and surface/tunnel scopes against `ObserverAuthorizationStore`.
  Depends on: `EV04`.
  Source: `tools/district/web.py`, `tools/district/web_api.py`, `tools/district/observer_authorization.py`.
  Acceptance: Expired or revoked observer credentials immediately receive `HTTP 401`/`403` on `/api/sessions`, `/district/session/v1/<id>/*`, and `/ws`; verified in `tests/tools/district/test_invitation.py`.
- [ ] **AUT-002** **P0** **Backend** — **Terminate live observer WebSockets immediately upon grant or invitation revocation.**
  Scope: Track active observer WebSocket connections by `authorization.id` and close them with WebSocket code `4403` (`grant_revoked`) when the owner revokes the grant or its parent invitation.
  Depends on: `AUT-001`.
  Source: `tools/district/web.py`, `tools/district/web_api.py`.
  Acceptance: Revoking a grant while a WebSocket is connected closes the socket before the next broadcast tick; verified by WebSocket test in `tests/tools/district/test_invitation.py`.
- [ ] **AUT-003** **P1** **Backend** — **Enforce read-only observer input denial across all shell input paths.**
  Scope: Reject `POST /api/sessions/<id>/send`, `POST /api/sessions/<id>/kill`, WebSocket input frames, and remote tunnel write/exec requests unless the observer grant explicitly includes `"shell_input"` / `"control"`.
  Depends on: `AUT-001`.
  Source: `tools/district/web.py`, `tools/district/web_api.py`.
  Acceptance: Read-only observer credentials receive `HTTP 403` (`{"code": "scope_denied"}`) on text send, special key send, resize, and kill endpoints; verified in `tests/tools/district/test_invitation.py`.
- [ ] **AUT-004** **P1** **Backend** — **Rate limiting and lockout for invitation handshakes and 6-digit approval challenges.**
  Scope: Bound brute-force attempts against `/district/invitation/v1/<id>` and 6-digit challenge verification (`RemotePairing`) using Bowman's rate limiter (`bowman.protection`).
  Depends on: `EV04`.
  Source: `tools/district/remote_pairing.py`, `tools/district/web_api.py`.
  Acceptance: Repeated invalid 6-digit challenge attempts or rapid unauthenticated handshakes lock out the challenge and return `HTTP 429` with audit events recorded in `receiver_audit.py`.

### 4.3 District Lite & Secure Remote Tunnel (`LIT`)

- [ ] **LIT-001** **P1** **Backend** — **Package standalone `district-lite.pyz` artifact with `SHA256SUMS.txt` in Stationer release pipeline.**
  Scope: Build `district-lite.pyz` as a zero-dependency Python zipapp alongside the main `district` release artifacts so `/district/session/v1/<id>?shell` curl bootstrap can download and verify it offline/online.
  Depends on: `EV04`.
  Source: `tools/district_lite/`, `tools/stationer/pyz_builder.py`, `tools/district/web.py`.
  Acceptance: `stationer` emits `district-lite.pyz` and `SHA256SUMS.txt`; running `python3 district-lite.pyz <id> --host <dlh1> --connect` in a clean temp `HOME` handshakes, saves the grant, and runs `pwd`, `ls`, `cat`, `stat` within allowed roots.
- [ ] **LIT-002** **P1** **Backend** — **Harden symlink and path-traversal defenses in the remote tunnel read broker.**
  Scope: Ensure `realpath`/`resolve()` checks in `tools/district/web_api.py` reject symlinks or relative segments escaping `grant.policy["folders"]` on POSIX and Windows.
  Depends on: `EV04`.
  Source: `tools/district/web_api.py`, `tests/tools/district/test_invitation.py`, `tests/tools/district/test_lite.py`.
  Acceptance: Symlinks inside an allowed folder pointing outside the allowed root return `HTTP 403` (`Folder is outside the grant.`) for `ls`, `cat`, `stat`, and command execution.

### 4.4 Browser Console, Activity Workspace, & Shared Frontend SDK (`WEB` / `ACT`)

- [ ] **WEB-001** **P1** **Frontend** — **Extract shared modular JavaScript SDK (`api/`, `model/`, `state/`) across overview, console, and activity pages.**
  Scope: Unify duplicate `fetch`, WebSocket reconnect, error mapping, and session decoding across `app.js`, `console.js`, `uris.js`, and `activity/api.js`.
  Depends on: `PQ01`.
  Source: `tools/district/web/js/`.
  Acceptance: All pages import shared route/client/model modules; `node --test tests/tools/district/js/*.test.mjs` and `exactus --lints` pass with 0 findings.
- [ ] **WEB-002** **P1** **Frontend** — **Console output deduplication and scroll-follow preservation.**
  Scope: Ensure periodic snapshots and WebSocket reconnects never duplicate historical command blocks in `console.js`, and preserve user scroll position with a **Latest** indicator when scrolled up.
  Depends on: `WEB-001`.
  Source: `tools/district/web/js/console.js`, `tools/district/web/console.html`.
  Acceptance: Leaving `console.html` open across multiple refresh/reconnect cycles appends each command/output chunk at most once and never jumps scroll while reading history; verified in `tests/tools/district/js/`.
- [ ] **WEB-003** **P1** **Frontend** — **Lite Observer browser surface (`console.html?mode=lite`).**
  Scope: Render the minimal observer surface showing only authorized District tabs (when `> 1`), shell output, allowed `history`/`metrics` links, grant expiry badge, and **Disconnect** button, with zero global dashboard chrome or hidden owner controls.
  Depends on: `AUT-001`, `WEB-001`.
  Source: `tools/district/web/console.html`, `tools/district/web/js/console.js`, `tools/district/web/css/console.css`.
  Acceptance: Network trace and DOM inspection for a Lite Observer session contain only authorized District data and no owner navigation or mutation controls; verified in `tests/tools/district/test_web_pairing.py`.
- [ ] **WEB-004** **P1** **Frontend** — **Stepped Invitation Creation & Active Authorizations Management UI (`index.html#/shares`).**
  Scope: Upgrade `#/shares` (`uris.js`) to support the full delegated authorization model: stepped invitation builder (observer name/kind, District allowlist, lite/full web mode, folder roots, tunnel capabilities, expiry/reuse) and active grants table (instance name, status, scopes, fingerprint observations, audit log, and one-click revoke).
  Depends on: `AUT-001`, `AUT-002`.
  Source: `tools/district/web/index.html`, `tools/district/web/js/uris.js`, `tools/district/web/css/styles.css`.
  Acceptance: Owner can create a scoped invitation, inspect its QR/Arrow/URI/Lite command, view redeemed observer instances (`name_01`), inspect audit events, and revoke access with immediate UI and socket update; verified in `tests/tools/district/js/uris.test.mjs`.
- [ ] **ACT-001** **P1** **Frontend** — **Activity deep-link restoration and privacy/redaction indicator.**
  Scope: Ensure `/activity?session=<id>&from=<ms>&to=<ms>&metric=<m>` restores the exact District, time window, metric tab, and selected process, and surfaces privacy policy redaction state in the Activity header.
  Depends on: `EV05`, `LNT-009`–`LNT-016`.
  Source: `tools/district/web/js/activity/{activity,state,model,timeline}.js`.
  Acceptance: Reloading a deep-linked Activity URL reproduces identical state; verified in `tests/tools/district/js/activity.test.mjs`.

### 4.5 Stationer Unified Backend & Partition Store (`STA`)

- [ ] **STA-001** **P1** **Backend** — **Unify native/portable, Docker, and QEMU/UTM execution behind `StationerBackend` protocol.**
  Scope: Consolidate `tools/stationer/builder.py`, `tools/stationer/portable_backend.py`, and `tools/stationer/remote_builder.py` behind one `StationerBackend` interface (`discover`, `prepare`, `transfer`, `run`, `cleanup`) emitting identical JSON `JobReceipt` documents.
  Depends on: `EV01`.
  Source: `tools/stationer/{api,builder,portable_backend,remote_builder}.py`.
  Acceptance: Native, Docker, and VM builders implement `StationerBackend` and return validated `JobReceipt` instances; verified in `tests/tools/stationer/test_builder.py` and `test_portable_backend.py`.
- [ ] **STA-002** **P1** **DevOps / Release** — **Retire legacy `jostle.zip` and complete `build/bin/` + `build/lib/` manifests for all 10 projects.**
  Scope: Remove untracked `jostle.zip` once all portable C launcher tests reference `tools/stationer/portable/native/launcher.c`, and add `stationer.toml` manifests for all 6 tools (`district`, `bowman`, `charter`, `qrpen`, `maire`, `stationer`, `conjure`) and 4 VS Code plugins.
  Depends on: `STA-001`.
  Source: `tools/*/templates/stationer.toml`, `plugins/*/stationer.toml`, `tools/stationer/layout.py`.
  Acceptance: `stationer` builds and snapshots all declared projects into `build/bin/` and `build/lib/` with verified `SHA256SUMS.txt`.

### 4.6 Maire Declarative Installer, `Updater`, & `maire.shell` Skin (`MAI`)

- [ ] **MAI-001** **P1** **Backend** — **Implement `maire.updates` (`Updater.{check,plan,stage,apply}`) with `ChecksumTrust` verification.**
  Scope: Implement Tasks 28A–30 from `2026-10-24-maire-evocator-partition.md` under `tools/maire/updates/`, providing atomic delta-pack staging, `SHA256SUMS.txt` + `root_sha256` verification, and catalog pointer swap with rollback.
  Depends on: `EV01`, `EV02`.
  Source: `tools/maire/updates/`, `tools/maire/cli.py`.
  Acceptance: `maire update --check` and `maire update --apply` stage delta packs, verify digests, swap the active catalog atomically, and roll back cleanly on simulated corruption; verified in `tests/tools/maire/test_updates.py`.
- [ ] **MAI-002** **P1** **Backend** — **Implement `maire.shell` three-mode skin launcher (`install` | `launch` | `update`) and repoint `district` update CLI.**
  Scope: Implement Task 24A and Task 32B from `2026-10-24-maire-evocator-partition.md` so the thin launcher boots ready partition catalogs directly, runs the Maire wizard when unconfigured, and replaces `tools/district/update.py`'s standalone downloader with `maire.updates`.
  Depends on: `MAI-001`.
  Source: `tools/maire/shell/`, `tools/district/update.py`, `tools/district/pyz_main.py`.
  Acceptance: `maire.shell` launches an installed tool when its receipt and catalog are valid, enters install mode when absent, and `district --check-updates` / `district --update` delegate through `maire.updates`.

### 4.7 Conjure Guest Readiness & QEMU/UTM/Docker End-to-End Matrix (`CNJ` / `QEM`)

- [ ] **CNJ-001** **P1** **Backend** — **Complete Conjure POSIX/PowerShell readiness templates and replay-safe `CONJURE_SSH_READY` callback.**
  Scope: Ensure `tools/conjure/templates/` and `tools/conjure/http_control.py` serve OS/arch-matched readiness scripts over short public/LAN URLs, display the 2-second ANSI readiness banner, and post a signed, replay-safe `CONJURE_SSH_READY` payload to the host runner.
  Depends on: `EV04`.
  Source: `tools/conjure/{ssh_installer,http_control}.py`, `tools/conjure/templates/`.
  Acceptance: Simulated and VM guest callbacks authenticate once, reject replays, and trigger unattended Stationer continuation; verified in `tests/tools/conjure/test_ssh_installer.py`.
- [ ] **QEM-001** **P1** **Testing / QA** — **Execute and record the 7 `--real-machine` Docker and QEMU/UTM pipeline tests.**
  Scope: Run `pytest --real-machine tests/tools/stationer/test_real_pipelines.py tests/tools/stationer/test_portable_installer_qemu.py` against Docker Linux, UTM Linux (`Ubuntu 14.04` + modern Ubuntu), and UTM Windows (`Windows 2`) with pre-test snapshot and post-test restore.
  Depends on: `STA-001`, `MAI-001`, `CNJ-001`.
  Source: `tests/tools/stationer/test_real_pipelines.py`, `tests/tools/stationer/test_portable_installer_qemu.py`.
  Acceptance: All 7 `--real-machine` tests pass with zero skips; VM snapshot IDs, guest OS/arch, and artifact SHA-256 digests are recorded in `build/BUILD.md`.

---

## 5. Design-Quality, CSS Token Hierarchy, & Omission Audit (`UI-D` / `UI-O`)

- [ ] **UI-D01** **P1** **Frontend** — **5-layer CSS custom-property hierarchy compliance across all owned stylesheets.**
  Scope: Verify `tools/district/web/css/{styles,console,activity}.css` strictly follow `static/runtime literals -> derived values -> generic specifications -> contextual aliases -> component rules` with no unresolved `var()` references and no terminal `calc()`, `min()`, `max()`, `clamp()`, `minmax()`, `color-mix()`, or `repeat()`.
  Source: `tools/district/web/css/styles.css`, `tools/district/web/css/console.css`, `tools/district/web/css/activity.css`.
  Acceptance: `tests/tools/district/test_web_assets.py` and `exactus --lints` report 0 CSS token or property-policy violations.
- [ ] **UI-D02** **P1** **Testing / QA** — **Better Design rendered DOM spacing, comprehension, and 390/1440/1728 viewport review.**
  Scope: Run `inspect-spacing`, `check-comprehension`, and `finalize-dashboard-review` across the District overview, console, activity, and pairing pages at `390px`, `1440px`, and `1728px` viewports.
  Depends on: `WEB-001`–`WEB-004`, `ACT-001`.
  Source: `tools/district/web/`, `DISTRICT_SCREENSHOTS/`.
  Acceptance: Zero critical/serious overlap, clipping, or horizontal overflow findings at 390/1440/1728; screenshots archived in `DISTRICT_SCREENSHOTS/` with commit metadata.
- [ ] **UI-O01** **P1** **Testing / QA** — **Zero runtime HTML parsing (`innerHTML` / `outerHTML` / `insertAdjacentHTML` / `DOMParser`) across all owned JS.**
  Scope: Verify all dynamic DOM updates in `tools/district/web/js/` use `<template>` cloning or `document.createElement` / `replaceChildren`.
  Source: `tools/district/web/js/`.
  Acceptance: Static AST check in `test_web_assets.py` and `exactus --lints` confirm zero runtime HTML parsing calls.
- [ ] **UI-O02** **P1** **Testing / QA** — **Keyboard-only navigation, focus management, and WCAG AA status contrast across web and Qt surfaces.**
  Scope: Verify dialog focus traps, `Escape` dismissal, `aria-live="polite"` status announcements, and non-color-only status badges across `index.html`, `console.html`, `activity.html`, `remote_pairing_qt.py`, and `tools/maire/render/qt.py`.
  Source: `tools/district/web/`, `tools/district/remote_pairing_qt.py`, `tools/maire/render/qt.py`.
  Acceptance: Automated accessibility checks in `test_web_assets.py` and `test_qt.py` pass.
