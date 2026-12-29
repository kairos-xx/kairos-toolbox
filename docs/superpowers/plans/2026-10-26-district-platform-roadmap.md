# District platform roadmap

**Date:** 2026-10-26  
**Status:** consolidated roadmap from the current District, Stationer, Maire,
Conjure, QRpen, Bowman, Charter, and frontend work  
**Companion security specification:**
[`2026-10-26-district-delegated-authorization-design.md`](../specs/2026-10-26-district-delegated-authorization-design.md)

## Outcome

Deliver one coherent, cross-platform District product that:

- wraps agent and user shells without changing their expected terminal model;
- exposes live ANSI output, history, metrics, and lifecycle consistently;
- identifies every District with the same short ID everywhere;
- opens canonical `district://` URIs and equivalent HTTPS paths;
- pairs phones locally or remotely from a public QR URL;
- shares narrowly scoped access with browsers, agents, sandboxes, VMs, and
  containers through auditable invitations and revocable grants;
- provides full and lite receivers for macOS, Windows, and Linux;
- installs, updates, and uninstalls through one Stationer/Maire system;
- bootstraps inaccessible guests through the simplest available HTTP/curl or
  SSH readiness path;
- ships reproducible release artifacts with end-to-end QEMU/UTM coverage.

The roadmap is ordered by dependency. A later phase may be prototyped early,
but it cannot be called complete before its prerequisites pass.

## Product vocabulary

- **District:** short six-character address such as `45a264`; never expose an
  internal `district-` prefix to users.
- **Shell:** terminal or agent execution surface. Product copy uses *shell*,
  not *terminal*, except when naming an operating-system terminal application.
- **Observer:** person, browser, agent, sandbox, or machine allowed to inspect
  or operate a District.
- **Invitation:** opaque host-side metadata reference used at first handshake.
- **Grant:** persistent, expiring, revocable authorization issued after policy
  evaluation.
- **Arrow:** public URL corresponding to a host-capable District URI.
- **District Lite:** minimal platform-neutral receiver/bootstrap, not a second
  product identity.
- **Stationer:** single backend API for native, VM, and Docker execution and
  packaging.
- **Maire:** PySide installer/uninstaller experience and installation model.
- **Conjure:** guest readiness/bootstrap transport and job runner.
- **QRpen:** shared QR encoding and rendering engine.

## Phase 0 — Evidence and checkout control

### Goal

Make every validation statement traceable to the active checkout and prevent
the large existing worktree from hiding regressions.

### Deliverables

- Record active repository, branch/worktree, Python version, Node version, and
  target platform in validation output.
- Inventory modified and untracked files by subsystem.
- Separate owned changes from unrelated user work.
- Establish focused commands for District, frontend, Maire, Stationer,
  Conjure, Bowman, QRpen, and release tests.
- Preserve screenshots in `DISTRICT_SCREENSHOTS/` with viewport and commit
  metadata.

### Exit criteria

- No destructive cleanup of unrelated files.
- Each later phase has a focused validation command and a full-suite gate.
- “Focused tests pass” and “full repository ready” are reported separately.

## Phase 1 — Canonical District identity and CLI coherence

### Goal

One District address resolves to the same session in CLI list output, tmux,
hooks, QR, URI, browser, and persisted state.

### Deliverables

- Canonical public address is exactly the short ID (`e53cf5`), never
  `district-e53cf5`.
- `district --list` and compatible `district -list` behavior is deliberate and
  documented; malformed aliases produce helpful errors rather than surprising
  side effects.
- Attach output, QR label, hook prompt, browser tab, and URI all use the same
  ID.
- `district ID` reconnects through District APIs instead of requiring direct
  `tmux attach` or `tmux kill-session` knowledge.
- `district --kill ID` and UI kill actions use one lifecycle command.
- Agent identity prompt exposes District ID, canonical URI, attach command,
  list command, and usage semantics to Codex/Claude hooks.
- Hook entries have stable human-readable names instead of “Unnamed hook.”
- CLI installation makes `district`, `codex`, and supported aliases available
  in interactive and non-interactive shells without fragile PATH assumptions.

### Tests

- ID round-trip across create/list/attach/detach/end.
- Old internal prefix migration.
- Multiple simultaneous shells.
- Hook-generated identity answers “what is your District ID?” correctly.
- macOS zsh, Linux bash/zsh, Windows PowerShell/cmd launchers.

### Exit criteria

- No UI or command presents a different address for the same live shell.
- No documented workflow calls tmux directly.

## Phase 2 — Shell recording, history, and lifecycle

### Goal

Attaching from terminal or web shows useful existing history with original ANSI
semantics and predictable lifecycle behavior.

### Deliverables

- Default history is enabled for shells unless privacy policy explicitly
  disables persisted output.
- Terminal attach prefills the visible scrollback/history.
- Web console can replay already-recorded commands and ANSI output.
- Back-history preserves color, style, cursor-safe line structure, and command
  boundaries.
- Read-only observer policy is enforced at every input path, including WebSocket,
  browser command input, special keys, and shell APIs.
- Automatic close defaults to enabled after 12 hours with:
  - no new child processes;
  - no output/activity change;
  - no non-agent observer lease;
  - no explicit keepalive policy.
- Global, project, CLI, and per-session idle settings have defined precedence.
- Ctrl/Cmd+K opens a kill confirmation in the bottom tmux-style bar, naming
  the District and active observer count.

### Tests

- ANSI snapshots from real commands.
- Attach/detach/reattach history on macOS/Linux/Windows.
- Hook-backed agent command history.
- Read-only denial for text, paste, keys, resize/control, and API calls.
- Fake-clock idle cleanup and observer leases.
- Kill confirmation yes/no/keyboard/accessibility states.

### Exit criteria

- Terminal and web show equivalent history for the same District.
- Read-only means no state-changing input reaches the shell.

## Phase 3 — Canonical GET address space

### Goal

Everything addressable in the frontend is also addressable through stable URI
and HTTP GET contracts.

### Deliverables

Canonical forms:

```text
district://session/v1/45a264
/district/session/v1/45a264
/district/session/v1/45a264/history
/district/session/v1/45a264/history/COMMAND_ID/line/12
/district/session/v1/45a264/metrics?from=...&to=...
```

- `?json` or JSON `Accept` returns data instead of redirect/navigation.
- `?shell` asks the installed receiver to open an OS shell.
- Line links focus the exact command/output line.
- Metric instants and spans use the same endpoint consumed by JavaScript.
- System URI handler passes host/connect arguments without dropping agent
  environment such as `DISTRICT_AGENT_SESSION`.
- Any machine with District installed can receive a URI for a reachable host;
  it is not restricted to the host owner.

### Tests

- URI/HTTPS/JSON equivalence.
- Percent encoding, invalid IDs, missing commands/lines, and expired sessions.
- System handler on macOS, Windows, and Linux desktop environments.
- Curl responses never return an unusable browser-only redirect.

### Exit criteria

- Frontend uses the same documented APIs external clients use.

## Phase 4 — QR, Arrow, and public phone pairing

### Goal

The QR works with a stock phone camera and produces durable paired access.

### Deliverables

- QRpen produces square, quiet-zone-correct, camera-readable codes at desktop
  and mobile display sizes.
- Hook output shows:
  - QR;
  - canonical host-capable `district://` URI;
  - full public HTTPS Arrow;
  - shortened public HTTPS URL.
- QR encodes the public HTTPS URL, not the custom URI.
- Same-network detection uses bounded network evidence and a signed LAN handoff.
- Outside the local network, pairing can use host-selected six-digit approval.
- Same-computer opening avoids showing a misleading unusable-link page.
- Successful phone pairing persists as an HttpOnly cookie and can continue on
  the public/DDNS hostname after leaving Wi-Fi.
- Passkeys are optional for returning browser authentication on a stable host.
- QR/link generation never emits dead 127.0.0.1 links to another device.

### Tests

- Decode generated QR matrices with independent decoders.
- Real camera evidence at expected sizes and contrast.
- Same-LAN, same-host, remote-network, used, expired, and revoked flows.
- Shortener unavailable fallback preserves the long URL.
- Temporary public host and stable DDNS host.

### Exit criteria

- Independent phone camera opens usable data; no “No usable data found.”
- Paired phone can return without rescanning until policy expires/revokes it.

## Phase 5 — Shared frontend data model and modular JavaScript

### Goal

Replace page-specific, duplicated behavior with a stable browser SDK and shared
domain model.

### Deliverables

- Typed/documented JS modules for:
  - District/session identity;
  - history and ANSI chunks;
  - activity samples and metrics;
  - observers and leases;
  - URI construction/parsing;
  - pairing state;
  - invitations and grants;
  - errors and reconnect state.
- One transport layer for fetch, JSON, WebSocket, cancellation, retries, and
  authentication expiry.
- No `innerHTML` or runtime HTML parsing for owned dynamic UI; use templates or
  explicit DOM creation APIs.
- Reuse the existing District design language and the CSS/DOM primitives
  already shared with `frontend/monitor`.
- Preserve text selection only for editable/copyable content.
- Full dashboard, activity workspace, console, and lite observer surface use
  the same data contracts without loading unauthorized data.
- Backend sensors provide the data the frontend promises: CPU, memory,
  processes, commands, shell state, output chunks, observers, lifecycle, and
  host capability facts.

### Validation

- Node syntax/lint/unit tests.
- Browser interaction, accessibility, reconnect, and error tests.
- Shared fixture parity between Python and JS.
- Rendered viewport evidence at 390, 1440, and 1728.
- Better Design spacing/comprehension/review gates.

### Exit criteria

- No frontend invents or independently interprets server state.
- Lite mode never receives full-dashboard/global data.

## Phase 6 — Invitations and delegated authorization

### Goal

Share District resources with named observers through host-evaluated policy and
manageable grants.

### Deliverables

- Implement the complete companion authorization specification.
- Invitation metadata identifies observer, kind, District IDs, tunnel policy,
  web policy, expiry, and reuse.
- Invitation contains no second-factor choice.
- First handshake evaluates global authorization policy.
- Optional six-digit step-up is enforced for configured risks.
- Every web/native/lite observer gets a server-side grant.
- Browser cookies and bearer tokens are digest-backed and revalidated.
- Owner can list, inspect, and revoke authorizations.
- All observer sessions are auditable.
- Lite/full web modes and multi-District allowlists are enforced across REST
  and WebSocket payloads.
- Invitation revocation uses coupled grant revocation initially.

### Exit criteria

- Revoking one observer blocks its next request without affecting unrelated
  observers.
- Global policy changes affect the next handshake and cannot be overridden by
  invitation data.

## Phase 7 — District Lite and secure remote tunnel

### Goal

Let a minimal client receive/create a District and access authorized remote
resources without installing the full dashboard stack.

### Deliverables

- Platform-neutral `district-lite.pyz` release plus checksums.
- Optional ID:
  - no ID creates a local lite District;
  - ID attaches to that District;
  - `--host` carries a bounded compressed route/metadata descriptor;
  - `--connect` handshakes and persists a grant without opening a prompt.
- DNS, IPv4, IPv6, port, scheme, protocol version, and bounded metadata support.
- Persistent receiver state makes later `district ID ls` work without the
  invitation.
- Structured read broker (`pwd`, `ls`, `cat`, `stat`) with canonical roots.
- No silent local fallback when a remote grant is absent/invalid.
- Future tunnel transport interface can add direct TLS, relay, reverse tunnel,
  or Charter/DDNS without changing invitation/grant semantics.
- Full District and Lite use the same wire contracts.

### Security boundary

- No arbitrary process execution until an OS sandbox proves restrictions.
- No SSH/FTP/SCP/SFTP outside explicit future scopes.
- No sudo/elevation/device/network access by default.
- Output and argument sizes are bounded.

### Exit criteria

- A clean supported host downloads one artifact, handshakes, lists an allowed
  folder, exits, reconnects, and is immediately blocked after revocation.

## Phase 8 — Unified Stationer backend

### Goal

Replace separate “jostle” behavior with one Stationer API for host-native,
Docker, and VM execution.

### Deliverables

- One backend protocol:
  - discover capability;
  - prepare target;
  - transfer artifact;
  - execute init script;
  - run job;
  - stream progress/output;
  - execute end script;
  - collect receipt/artifacts;
  - cancel/cleanup.
- Backends:
  - native/portable host;
  - Docker/container;
  - QEMU/UTM VM;
  - future remote District tunnel.
- Init/end scripts are template files, never giant embedded string literals.
- PowerShell and POSIX templates share the same variable/receipt contract.
- Direct runner provisioning does not require an interactive shell.
- Source checkout setup installs every declared build/runtime dependency
  automatically.
- “Jostle” is removed as a separate product name; its portable behavior lives
  behind Stationer.

### Exit criteria

- The same job request produces comparable receipts on native, Docker, Linux
  VM, and Windows VM backends.

## Phase 9 — Maire cross-platform installer and uninstaller

### Goal

Ship one signed artifact whose thin native launcher bootstraps the PySide
installer and whose installed `district` command uses the same embedded
payload.

### Deliverables

- Thin native preinstaller detects/obtains Python and PySide when missing.
- Full PySide installer is data-driven from Maire's product graph.
- Installer pages cover:
  - welcome/product identity;
  - install mode and destination;
  - components/features;
  - shell integration and URI registration;
  - web/public access choices;
  - privacy/history defaults;
  - review;
  - progress/logs;
  - success and next command.
- Uninstall removes selected components, URI handlers, launchers, services, and
  owned files while preserving user data unless explicitly selected.
- Repair/update/uninstall consume the same receipt model.
- Windows `pyproject.toml`, entry points, icons, metadata, and packaging
  dependencies are complete.
- macOS/Linux/Windows architecture matrix is explicit.
- Installer and installed CLI share one artifact identity; no second product.

### Tests

- Model and expression tests for every option edge.
- Headless installer API tests.
- PySide widget/navigation/accessibility tests.
- Install, repair, update, uninstall, and reinstall in disposable VMs.
- Paths with spaces/non-ASCII, user/admin modes, offline/failed download,
  checksum failure, interrupted install, and rollback.

### Exit criteria

- Clean machine installs and uninstalls District without a source checkout,
  Docker, or a pre-existing Python/PySide installation.

## Phase 10 — Conjure guest readiness and unattended continuation

### Goal

Make a VM/container/host ready through the easiest viable guest-side action,
then continue unattended through Stationer.

### Delivery order

1. Existing runner API, no shell required.
2. Existing SSH.
3. Guest opens a public short HTTPS URL and downloads an installer.
4. Guest copies one short curl/PowerShell command.
5. USB/ISO/autorun helpers only where the guest OS permits them reliably.

### Deliverables

- Template-based POSIX and PowerShell readiness scripts.
- Public temporary URL plus short link and checksum.
- Scripts repair package-manager state aggressively only in disposable images
  where policy says it is safe.
- Install SSH when selected, generate/configure keys, detect reachable guest
  address, and post `CONJURE_SSH_READY` to the existing host control API.
- Readiness screen shows a clear ANSI message for two seconds, then exits the
  guest terminal when safe while remote provisioning continues.
- Callback authenticates the job and is replay-safe.
- HTTP server uses the already-implemented job handler and runner contracts;
  no duplicate ad-hoc server.
- Browser-download flow provides the correct District installer release for
  guest OS and architecture.

### Explicit non-goals

- Image recognition for terminal automation.
- Assuming one universal keyboard shortcut opens a terminal on every desktop.
- Requiring guest additions for basic readiness.
- Boot-order/recovery-mode manipulation as the default path.

### Exit criteria

- Starting from a disposable guest with Python/SSH removed, the documented
  action reaches authenticated readiness and Stationer completes unattended.

## Phase 11 — QEMU/UTM and container end-to-end matrix

### Goal

Prove installation and remote access on real supported OS boundaries.

### Initial fixture

```text
~/Library/Containers/com.utmapp.UTM/Data/Documents/Ubuntu 14.04.utm
```

This old Ubuntu fixture is useful for dependency-repair and compatibility
failure tests, but must not define the modern support floor by itself.

### Deliverables

- UTM/QEMU catalog adapter through the implemented API.
- Snapshot before each destructive test and restore afterward.
- Linux scenarios:
  - no SSH;
  - broken apt dependencies;
  - no Python;
  - browser/curl bootstrap;
  - SSH-ready callback;
  - District install/use/uninstall.
- Windows scenarios:
  - no Python/PySide;
  - PowerShell bootstrap;
  - URI registration;
  - installer/uninstaller;
  - reboot/persistence where needed.
- macOS VM scenarios where licensing/environment permits.
- Docker matrix for supported Linux bases.
- Host/observer cross-product tests for District Lite and web grants.

### Exit criteria

- Results include exact VM image, snapshot, OS, architecture, artifact digest,
  commands, receipts, and failures.

## Phase 12 — Packaging, releases, and update channel

### Goal

Make all tested artifacts publicly obtainable and self-verifying.

### Deliverables

- GitHub release matrix for:
  - macOS arm64/x86_64 as supported;
  - Linux x86_64/arm64;
  - Windows x86_64/arm64 as supported;
  - platform-neutral District Lite;
  - checksum/signature manifest.
- Stable asset names used by curl/browser bootstrap.
- Code signing/notarization/AuthentiCode strategy.
- SBOM and dependency/license inventory.
- Reproducible build receipts.
- Update check/install and rollback path.
- Public URL service returns the matching OS/architecture installer or a clear
  unsupported response.

### Exit criteria

- A release tag builds, signs, publishes, downloads, verifies, installs,
  self-tests, uninstalls, and reports artifacts for every supported target.

## Phase 13 — Security hardening and operational readiness

### Goal

Move from functional sharing to defensible remote access.

### Deliverables

- Threat model reviewed against implemented code.
- Rate limits and lockouts for invitations and six-digit challenges.
- Coupled invitation/grant revocation.
- Credential rotation and host-key reset semantics.
- CSRF, origin, WebSocket origin, replay, downgrade, and confused-deputy tests.
- Symlink/reparse-point and path race defenses.
- Audit/privacy retention controls.
- Owner notifications for new observer, high-risk scope, fingerprint change,
  repeated denial, and revocation.
- Recovery when Charter/DDNS/shortener is unavailable.
- Minimal telemetry with explicit opt-in and no credentials/private output.
- Security response and disclosure documentation.

### Exit criteria

- Independent security review findings are fixed or explicitly accepted with
  owner-visible limitations.

## Cross-phase validation gates

Every phase that changes Python:

```bash
uv run --python 3.13 ruff check <owned paths>
uv run --python 3.13 basedpyright <owned paths>
uv run --python 3.13 pytest -q <focused tests>
```

Before declaring a subsystem ready:

- repository custom AST/strict checks pass;
- full relevant Python suite passes;
- all relevant Node/browser tests pass;
- docs and live CLI help agree;
- package/install tests run from built artifacts, not only source imports;
- security-negative cases pass;
- rendered UI evidence exists where UI changed;
- exact remaining failures are recorded without converting focused success into
  a blanket readiness claim.

## Recommended execution slices

### Slice A — stabilize what users already touch

Phases 1–4: identity, history, read-only enforcement, canonical links, and QR.
This removes current incoherence before adding more remote power.

### Slice B — make the frontend a trustworthy client

Phase 5 plus the backend sensors it consumes. Do not ship a visually complete
dashboard backed by incomplete or differently interpreted data.

### Slice C — authorization foundation

Phases 6–7: invitation/grant state machine, management, District Lite, and the
bounded broker. This is the minimum safe remote-agent path.

### Slice D — distribution

Phases 8–12: Stationer consolidation, Maire installer, Conjure guest readiness,
QEMU/UTM matrix, and releases.

### Slice E — public hardening

Phase 13 after end-to-end behavior exists, followed by a fresh full matrix.

## Definition of platform completion

District platform work is complete only when a new user can:

1. install District on a clean supported OS;
2. start an agent or user shell and see one consistent District ID;
3. attach locally with preserved history;
4. scan a working public QR from a phone;
5. create a named, expiring, narrowly scoped invitation;
6. connect from browser or District Lite;
7. satisfy host-selected approval when required;
8. observe only authorized Districts and surfaces;
9. reuse the issued grant without the invitation;
10. see and revoke the observer from the host;
11. watch the next observer request fail after revocation;
12. update, repair, and uninstall cleanly;
13. reproduce the same outcome in the supported VM/container release matrix.

Anything less is a completed slice, not completed platform readiness.

---

## Audit & Implementation Status (2026-10-26 Fresh Audit)

### Phase Status Summary

| Phase | Subsystem | Status | Completed Evidence & Remaining Gaps |
| --- | --- | --- | --- |
| **Phase 0** | Evidence & checkout control | **In Progress** | Exactus unified pipeline active (`1773 passed`, `0 failed`, `4/6` gates green). Worktree inventory tracked across `TODO.md` and `PROGRESS.md`. |
| **Phase 1** | Canonical District identity & CLI coherence | **Done** | Short 6-hex IDs (`45a264`, `26b908`) used across CLI `--list`, `tmux`, QR, URIs, and hooks. `district -list` alias supported. Hook sessions show `district <id>` and promote automatically to `tmux`. |
| **Phase 2** | Shell recording, history, & lifecycle | **Done** | `_prepare_history` materializes `transcript.ansi` + `.zsh_history`/`.bash_history` with `history-limit 50000`. Bowman `tmux` status frame wired (`configure_tmux`), `mouse on` scrolls I/O history, `copy-pipe-no-clear` + `stop-selection` preserves selection on scroll, `display-menu -O` keeps right-click menu open. `IdlePolicy` + `IdleReaper` + observer leases implemented (`test_idle_cleanup.py`). |
| **Phase 3** | Canonical GET address space | **Done** | `/district/session/v1/<id>`, `/history`, `/history/<cmd>/line/<n>`, `/metrics` with `?json` and `?shell` curl bootstrap implemented and tested (`test_idle_cleanup.py`, `test_web_api.py`). |
| **Phase 4** | QR, Arrow, & public phone pairing | **Substantially Done** | QRpen PNG rendering calibrated for `codex`, `claude-code`, and `devin` GUI surfaces (`presentation = "image"`). Same-origin/LAN detection (`network_origin.py`), 6-digit host approval (`remote_pairing.py`, `remote_pairing_qt.py`), and optional WebAuthn passkeys (`passkeys.py`) implemented. Needs final lint cleanup on `passkeys.js` and inline HTML scripts. |
| **Phase 5** | Shared frontend data model & modular JS | **In Progress** | Activity view (`tools/district/web/activity.html`, `js/activity/*.js`, `css/activity.css`) and console transcript replay wired. Needs JSDoc/TS type cleanup (142 findings in `exactus --lints`) and extraction of inline `<script>` tags (`HTML002`). |
| **Phase 6** | Invitations & delegated authorization | **Substantially Done** | `invitation.py`, `authorization_policy.py`, `observer_authorization.py`, `remote_grant.py`, `receiver_audit.py` implemented and tested (`test_invitation.py`). Needs full Sharing/Authorization management UI wiring in frontend (Milestone F6). |
| **Phase 7** | District Lite & secure remote tunnel | **Substantially Done** | `tools/district_lite/` (`__main__.py`, `remote.py`) and host `remote_client.py` + read/command policy broker implemented and tested (`test_lite.py`). |
| **Phase 8** | Unified Stationer backend | **In Progress** | `tools/stationer/portable/` and `portable_backend.py` implemented (`test_portable_backend.py`). Remaining: retire legacy `jostle.zip` artifact and unify all VM/Docker/native job receipts. |
| **Phase 9** | Maire cross-platform installer/uninstaller | **In Progress** | `tools/maire/{model,tree,discovery,render,installer.py}` and `tools/district/portable_installer.py` implemented (`test_installer.py`, `test_wizard.py`, `test_qt.py`). Remaining: `maire.updates` and `maire.shell` skin tasks (Tasks 24A, 28A–32 in `2026-10-24-maire-evocator-partition.md`). |
| **Phase 10** | Conjure guest readiness | **In Progress** | `tools/conjure/ssh_installer.py`, `http_control.py`, and readiness templates implemented (`test_ssh_installer.py`). Remaining: unattended Stationer continuation across full guest matrix. |
| **Phase 11** | QEMU/UTM & container E2E matrix | **Pending Real-Machine Run** | 7 `--real-machine` tests in `test_real_pipelines.py` and `test_portable_installer_qemu.py` ready to run against Docker and UTM guests. |
| **Phase 12** | Packaging, releases, & update channel | **In Progress** | `stationer` builds macOS `arm64`/`amd64` `.pyz` artifacts and `build/lib/` snapshots; remaining 8 projects and signed GitHub release matrix pending. |
| **Phase 13** | Security hardening & operational readiness | **Pending** | Scheduled after Slices A–D and all Exactus lints/coverage gates are green. |

### Immediate Action Items from Fresh Audit

1. **Resolve 2 Python `PY007` findings:**
   - Change `District.configure_tmux` (`tools/district/core.py`) and `HookSessions.ensure` (`tools/district/hook_session.py`) from `@staticmethod` to `@classmethod`.
2. **Resolve 3 `pyrefly` `bad-assignment` findings in tests:**
   - `tests/tools/district/test_idle_cleanup.py`, `tests/tools/district/test_invitation.py`, `tests/tools/district/test_web_remote_pairing.py`.
3. **Resolve 3 `HTML002` findings & 142 JS/TS findings:**
   - Tracked in detail in `2026-10-26-district-frontend-roadmap.md` §22.

---

## Hyper-Detailed Technical Implementation Specification (Remaining Work)

### Track 1 — Zero Out `exactus --lints` & `coverage_tests` Gates

#### Task 1.1: Python Static-to-Classmethod & Pyrefly Type Narrowing
- **Files:**
  - Modify: `tools/district/core.py` (`District.configure_tmux`)
  - Modify: `tools/district/hook_session.py` (`HookSessions.ensure`)
  - Modify: `tests/tools/district/test_idle_cleanup.py`
  - Modify: `tests/tools/district/test_invitation.py`
  - Modify: `tests/tools/district/test_web_remote_pairing.py`
- **Technical Specification:**
  1. In `tools/district/core.py`:
     Change `@staticmethod def configure_tmux(*, entry: SessionEntry) -> None:` to `@classmethod def configure_tmux(cls, *, entry: SessionEntry) -> None:` and replace `*District._tmux_menu_bindings()` with `*cls._tmux_menu_bindings()`.
  2. In `tools/district/hook_session.py`:
     Change `@staticmethod def ensure(...) -> SessionEntry | None:` to `@classmethod def ensure(cls, ...) -> SessionEntry | None:` and replace `HookSessions.ensure_tmux(home=home, entry=resolved)` with `cls.ensure_tmux(home=home, entry=resolved)`.
  3. In `tests/tools/district/test_idle_cleanup.py`, `test_invitation.py`, and `test_web_remote_pairing.py`:
     Run `uv run --python 3.13 pyrefly check tests/tools/district/test_idle_cleanup.py tests/tools/district/test_invitation.py tests/tools/district/test_web_remote_pairing.py` to locate the 3 `bad-assignment` sites and replace loose `dict[str, object]` / `JsonValue` re-bindings with explicit `cast(typ=..., val=...)` or distinct typed locals.
- **Verification:**
  `uv run --python 3.13 pyrefly check tools/district tests/tools/district && exactus --lints`

#### Task 1.2: HTML External Script Extraction (`HTML002`)
- **Files:**
  - Modify: `tools/district/web/pair-probe.html`
  - Modify: `tools/district/web/passkey-auth.html`
  - Modify: `tools/district/web/passkey-enroll.html`
  - Create: `tools/district/web/js/pair-probe.js`
  - Modify: `tools/district/web/js/passkeys.js`
  - Modify: `tools/district/web/js/README.md` (run `exactus --readme`)
- **Technical Specification:**
  1. Extract the LAN probe `<script>` in `pair-probe.html` into `tools/district/web/js/pair-probe.js`. Pass server-injected configuration (`probeUrl`, `continueUrl`, `handoffToken`) via `data-*` attributes on `<main id="pair-probe" data-probe-url="..." data-continue-url="...">` rather than inline JS template interpolation.
  2. In `passkey-auth.html` and `passkey-enroll.html`, replace inline `<script type="module">` blocks with `<script type="module" src="/assets/js/passkeys.js"></script>` and auto-initialize based on `document.body.dataset["passkeyMode"]` (`"auth"` vs `"enroll"`).

#### Task 1.3: Activity & Passkeys JS/TS Strictness (`TS*`, `JS001`, `JS005`, `dot-notation`)
- **Files:**
  - Modify: `tools/district/web/js/activity/{model,tree,activity,widgets,gantt,shellio,timeline,api,heat}.js`
  - Modify: `tools/district/web/js/passkeys.js`
  - Modify: `tools/district/web/js/ansi.js`
  - Modify: `tools/district/web/css/activity.css`
  - Modify: `tests/tools/district/js/{app,pure}.test.mjs`
- **Technical Specification:**
  1. **`model.js` (`dot-notation`, 32 findings):** Define JSDoc `@typedef` for `RawProcessSample`, `RawSessionRow`, and `RawSnapshotPayload`. Type incoming parameters as those typedefs and replace all `row["field"]` bracket lookups with `row.field`.
  2. **`DOMStringMap` index signatures (`TS4111`, 15 findings):** Under `noPropertyAccessFromIndexSignature`, `element.dataset.foo` is rejected by TypeScript. Replace all `.dataset.<prop>` accesses in `tree.js`, `activity.js`, `widgets.js`, `gantt.js`, `heat.js`, `ansi.js`, and `app.test.mjs` with `element.dataset["<prop>"]`.
  3. **Static arrow methods (`JS001`, 6 findings):** Convert `ActivityApp.flatten`, `ActivityApp.setConnection`, `ActivityApp.renderNavigation` (`activity.js`), `ActivityTree.header`, `ActivityTree.metric` (`tree.js`), and `ActivityWidgets.badge` (`widgets.js`) to `static name = (...) => { ... };`.
  4. **Static inline custom properties (`JS005`, 2 findings):** In `gantt.js:9-10`, remove `bar.style.setProperty("--dynamic-mon-bar-left", "0%")` and `bar.style.setProperty("--dynamic-mon-bar-width", "100%")`; set default `--dynamic-mon-bar-left: 0%; --dynamic-mon-bar-width: 100%;` on `.mon-b` in `activity.css` and only call `style.setProperty` when setting dynamic computed percentages.
  5. **WebAuthn typing (`passkeys.js`, 21 findings):** Add `@typedef` for `ServerRegistrationPayload` (`{options: PublicKeyCredentialCreationOptionsJSON, request_id?: string}`) and `ServerAuthenticationPayload` (`{options: PublicKeyCredentialRequestOptionsJSON, request_id?: string}`), narrow `credential` with `if (!(credential instanceof PublicKeyCredential))`, and narrow `credential.response` with `instanceof AuthenticatorAttestationResponse` / `instanceof AuthenticatorAssertionResponse`.

---

### Track 2 — Live `tmux` Session Synchronization & Bidirectional Hook Stream

#### Task 2.1: Live `@district_state` & Command Status Bar Synchronization
- **Files:**
  - Modify: `tools/district/provider_state.py`
  - Modify: `tools/district/lifecycle.py`
  - Modify: `tools/district/codex.py`
  - Modify: `tools/district/claude.py`
  - Test: `tests/tools/district/test_native_hooks.py`
- **Technical Specification:**
  1. When `ProviderState.record(home=home, agent=..., agent_session=..., hook_event=...)` transitions a session's `agent_state` (`IDLE`, `THINKING`, `EXECUTING`, `WAITING_FOR_USER`, `DEAD`), for every matched `entry` with `entry.backend == "tmux"` and `entry.session`:
     Invoke `District.configure_tmux(entry=replace(entry, agent_state=state))` inside `suppress(OSError, RuntimeError)` so the bottom `tmux` status bar updates `@district_state` immediately in real time without waiting for a re-attach.
  2. Extend `CodexHooks.run_hook` (`tools/district/codex.py`) and `ClaudeHooks.run_hook` (`tools/district/claude.py`) with the same `HookSessions.pane_tty(entry=entry)` `tee` mirroring and `DISTRICT_SESSION_ID` export added to `DevinHooks.run_hook`, ensuring all three providers (`codex`, `claude-code`, `devin`) automatically promote to `tmux` and stream live command output into `district-<id>`.

#### Task 2.2: Incremental Transcript Delta Sync on Re-Attach
- **Files:**
  - Modify: `tools/district/core.py` (`District._prepare_history`, `District.attach`)
  - Test: `tests/tools/district/test_core.py`
- **Technical Specification:**
  1. Store the last materialized `command_id` in `~/.district/history/<session_id>/last_command_id`.
  2. When `District.attach(session_id=...)` is called on an already-promoted `tmux` session, append any new SQLite `command_transcript` rows since `last_command_id` to `transcript.ansi` and `.zsh_history` so commands recorded while detached are never lost from persistent history files.

---

### Track 3 — Delegated Authorization, Observer Isolation & Sharing UI (Phases 6 & 7, F4, F6, F7)

#### Task 3.1: Scoped WebSocket & REST Filtering for Lite and Full Observers
- **Files:**
  - Modify: `tools/district/web.py`
  - Modify: `tools/district/web_api.py`
  - Modify: `tools/district/observer_authorization.py`
  - Test: `tests/tools/district/test_invitation.py`
- **Technical Specification:**
  1. **Request Context Resolution:**
     Add `WebDashboard.observer_context(request: Request) -> ObserverAuthorization | None` reading and revalidating the `district_observer` cookie (`WebConstants.observer_cookie`) or `Authorization: Bearer <token>` header on every REST and WebSocket request.
  2. **Strict Payload Filtering:**
     - When `observer_context` is present (non-owner):
       - `/api/sessions` and WebSocket `/ws` frames filter `sessions` to `entry.id in authorization.allowed_districts`.
       - Requests to `/district/session/v1/<id>/*` or `/api/sessions/<id>/*` where `<id> not in authorization.allowed_districts` return `HTTP 403` (`{"code": "district_forbidden", "detail": "This access does not include that District."}`).
       - Input endpoints (`POST /api/sessions/<id>/send`, `POST /api/sessions/<id>/kill`, WebSocket input frames) return `HTTP 403` (`{"code": "scope_denied"}`) unless `"shell_input"` / `"control"` is in `authorization.scopes`.
  3. **Live Socket Termination on Revocation:**
     - Maintain `dict[str, set[WebSocket]]` keyed by `authorization.id` in `WebDashboard`.
     - When `POST /api/authorizations/<id>/revoke` or `POST /api/uris/revoke` is called, immediately close all active WebSockets bound to that `authorization.id` with WebSocket close code `4403` (`"grant_revoked"`).

#### Task 3.2: Lite Observer & Sharing Management Frontend Surfaces
- **Files:**
  - Modify: `tools/district/web/console.html` & `tools/district/web/js/console.js`
  - Modify: `tools/district/web/index.html` & `tools/district/web/js/uris.js`
  - Modify: `tools/district/web/css/{styles,console}.css`
  - Test: `tests/tools/district/js/uris.test.mjs`, `tests/tools/district/test_web_pairing.py`
- **Technical Specification:**
  1. **Lite Observer Mode (`console.html?mode=lite`):**
     - Render header with observer name, connection indicator, and grant expiry countdown.
     - Render District tab switcher only when `allowed_districts.length > 1`.
     - Hide global overview link (`/`), share creation button (`#console-uri`),new-shell button (`#add`), and command input dock (`#dock`) when `capabilities.input === false`.
  2. **Sharing & Authorization Management (`index.html#/shares`, `js/uris.js`):**
     - **Stepped Invitation Sheet:** (1) Observer name & kind (`person` | `agent` | `sandbox` | `machine`), (2) District allowlist selector, (3) Web mode (`lite` | `full`) & surfaces (`shell`, `history`, `metrics`), (4) Tunnel access (`observe` | `control`) & folder roots, (5) Expiry (`15m`, `1h`, `12h`, `24h`, `7d`) & single-use toggle, (6) Issued QR + public Arrow URL + `district://` URI + `district <id> --host <dlh1> --connect` copyable command.
     - **Active Authorizations Table & Detail Drawer:** List observer instance (`name_01`), kind badge, status (`active` | `expired` | `revoked`), allowed Districts, scopes, fingerprint summary, last used timestamp, audit event log, and one-click **Revoke access** button.

---

### Track 4 — Unified Stationer Backend, Maire Updater/Skin, & Conjure Guest Matrix (Phases 8–12)

#### Task 4.1: Stationer Job Protocol & Legacy `jostle` Retirement
- **Files:**
  - Modify: `tools/stationer/portable/builder.py`
  - Modify: `tools/stationer/portable_backend.py`
  - Modify: `tools/stationer/builder.py`
  - Delete: `jostle.zip` (after verifying all portable launcher templates and tests use `tools/stationer/portable/`)
  - Test: `tests/tools/stationer/test_portable_backend.py`
- **Technical Specification:**
  1. Unify `NativePortableBackend`, `DockerBackend`, and `QemuUtmBackend` under a single `StationerBackend` protocol in `tools/stationer/api.py`:
     - `discover() -> BackendCapabilities`
     - `prepare(request: JobRequest) -> PreparedTarget`
     - `transfer(target: PreparedTarget, pack_store: Path) -> TransferReceipt`
     - `run(target: PreparedTarget, job: JobSpec) -> JobReceipt`
     - `cleanup(target: PreparedTarget) -> None`
  2. Ensure POSIX (`linux_build.sh.tmpl`, `macos_build.sh.tmpl`) and Windows (`windows_build.ps1.tmpl`) templates emit identical JSON `JobReceipt` schemas.

#### Task 4.2: Maire `Updater` (`tools/maire/updates/`) and Thin `maire.shell` Skin
- **Files:**
  - Create: `tools/maire/updates/{__init__,model,trust,checker,planner,applier,scheduler}.py`
  - Create: `tools/maire/shell/{__init__,launcher}.py`
  - Modify: `tools/maire/cli.py`
  - Modify: `tools/district/update.py` (delegate to `maire.updates`)
  - Test: `tests/tools/maire/test_updates.py`, `tests/tools/maire/test_shell.py`
- **Technical Specification:**
  1. Implement `Updater` in `tools/maire/updates/`:
     - `check(*, project: str, current_version: str, channel: str = "stable") -> ReleaseInfo | None`
     - `plan(*, receipt: InstallReceipt, target: ReleaseInfo) -> UpdatePlan`
     - `stage(*, plan: UpdatePlan, cache_dir: Path) -> StagedUpdate` (verifies `SHA256SUMS.txt` and `ChecksumTrust` root digest before staging packs)
     - `apply(*, staged: StagedUpdate) -> InstallReceipt` (atomic catalog pointer swap with rollback to previous catalog digest on failure).
  2. Implement `maire.shell` skin mode (`install` | `launch` | `update`) so the thin launcher binary boots the installed catalog in < 50ms when ready, or invokes the Maire wizard when unconfigured.

#### Task 4.3: Conjure Guest Readiness & QEMU/UTM Real-Machine Matrix
- **Files:**
  - Modify: `tools/conjure/ssh_installer.py`
  - Modify: `tools/conjure/http_control.py`
  - Modify: `tests/tools/stationer/test_real_pipelines.py`
  - Modify: `tests/tools/stationer/test_portable_installer_qemu.py`
- **Technical Specification:**
  1. Verify `CONJURE_SSH_READY` authenticated callback in `tools/conjure/http_control.py` with replay-safe nonce validation and 2-second ANSI readiness banner before guest terminal exit.
  2. Execute the 7 `--real-machine` tests (`pytest --real-machine tests/tools/stationer/test_real_pipelines.py tests/tools/stationer/test_portable_installer_qemu.py`) against Docker Linux (`x86_64`/`arm64`), UTM Linux (`Ubuntu 14.04` compatibility + modern Debian/Ubuntu), and UTM Windows (`Windows 2`), recording VM snapshot digests and build receipts in `build/BUILD.md`.
