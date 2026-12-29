# District frontend roadmap

**Date:** 2026-10-26  
**Status:** implementation roadmap  
**Scope:** browser UI, shared JavaScript APIs, web data contracts, mobile pairing,
lite/full observer surfaces, and authorization management

## Related documents

- [`../specs/2026-10-25-district-mobile-ux-audit.md`](../specs/2026-10-25-district-mobile-ux-audit.md)
- [`../specs/2026-10-25-district-activity-design.md`](../specs/2026-10-25-district-activity-design.md)
- [`../specs/2026-10-25-district-local-fastapi-ecosystem.md`](../specs/2026-10-25-district-local-fastapi-ecosystem.md)
- [`../specs/2026-10-26-district-delegated-authorization-design.md`](../specs/2026-10-26-district-delegated-authorization-design.md)
- [`2026-10-26-district-platform-roadmap.md`](2026-10-26-district-platform-roadmap.md)
- [`../specs/assets/2026-10-25-district-activity/README.md`](../specs/assets/2026-10-25-district-activity/README.md)

## 1. Product outcome

Build one modular frontend system that can render:

- the local owner dashboard;
- a full-screen single District shell;
- District Activity and metrics;
- command/history/line deep links;
- phone pairing and passkey flows;
- a minimal observer surface with no dashboards;
- a scoped multi-District observer surface;
- invitation and authorization management;
- installer-adjacent readiness/progress where District exposes it.

Every surface consumes the same backend domain contracts. A page may request a
narrower representation, but it must not invent a second meaning for state.

## 2. Non-negotiable frontend principles

1. Authorization is enforced by the backend. CSS hiding is never a security
   boundary.
2. Lite clients do not download full-dashboard data and hide it.
3. Every dynamic UI element is created from a static template or explicit DOM
   API. Owned code does not use `innerHTML`, `outerHTML`, `insertAdjacentHTML`,
   `DOMParser`, or runtime HTML parsing.
4. The JavaScript API is modular, documented, and usable independently of the
   current pages.
5. Data has one canonical model and versioned wire representation.
6. ANSI rendering operates on trusted tokenized output, not arbitrary HTML.
7. Status is never communicated by color alone.
8. All interactive controls work with keyboard and assistive technology.
9. Visible copy uses *shell* and *District* consistently.
10. CSS follows the repository's required static/runtime/derived/specification/
    contextual-alias hierarchy.
11. Existing shared District/`frontend/monitor` styles and components are
    reused rather than copied into lookalikes.
12. Mobile is a first-class control/observation surface, not a squeezed desktop
    dashboard.

## 3. Information architecture

### Owner surfaces

```text
Overview
├── District list
├── Host summary
├── Current observers
├── Recent commands/events
└── Public access state

District shell
├── Live ANSI output
├── History
├── Metrics summary
├── Observer presence
├── Key controls
└── Lifecycle actions

Activity
├── Process/resources
├── Timeline
├── Commands/events
├── Metric range
└── Deep links

Sharing
├── Invitations
├── Pending approvals
├── Active authorizations
├── Audit events
└── Revoke/change access

Settings
├── Privacy/history
├── Idle cleanup
├── Authorization policy
├── Public/DDNS exposure
├── Passkeys/devices
└── Update/install state
```

### Observer surfaces

```text
Lite observer
├── Authorized District switcher (only when >1)
├── Shell output
├── History
├── Metrics
├── Grant status/expiry
└── Disconnect

Full observer
├── Explicitly authorized overview
├── Authorized Districts only
├── Allowed activity surfaces
└── No owner authorization management
```

### Pairing surfaces

```text
Resolve public invitation
├── Direct host authorization
├── Six-digit pending approval
├── Passkey return
├── Denied/expired/revoked
└── Authorized destination
```

## 4. Shared JavaScript architecture

Target layout (names may adapt to the existing repository, responsibilities may
not):

```text
tools/district/web/js/
├── api/
│   ├── client.js
│   ├── errors.js
│   ├── routes.js
│   ├── stream.js
│   └── version.js
├── model/
│   ├── district.js
│   ├── shell.js
│   ├── command.js
│   ├── history.js
│   ├── activity.js
│   ├── observer.js
│   ├── invitation.js
│   ├── authorization.js
│   ├── pairing.js
│   └── policy.js
├── state/
│   ├── store.js
│   ├── selectors.js
│   ├── effects.js
│   └── subscriptions.js
├── components/
│   ├── shell-view.js
│   ├── district-tabs.js
│   ├── history-list.js
│   ├── metrics-view.js
│   ├── observer-badge.js
│   ├── authorization-list.js
│   ├── authorization-detail.js
│   ├── approval-dialog.js
│   └── error-state.js
├── pages/
│   ├── overview.js
│   ├── console.js
│   ├── activity.js
│   ├── observer-lite.js
│   ├── sharing.js
│   └── pairing.js
├── ansi/
│   ├── parser.js
│   ├── model.js
│   └── renderer.js
└── index.js
```

Modules MUST expose explicit imports/exports. Page entry points compose modules;
they do not own duplicate fetch/parsing/rendering implementations.

## 5. Canonical data model

### District summary

```js
{
  id: "45a264",
  type: "agent",
  agent: "codex",
  agentSession: "...",
  surface: "desktop",
  state: "THINKING",
  cwd: "~/kairos-toolbox",
  current: "uv run ...",
  startedAt: "...",
  lastActivityAt: "...",
  observerCount: 2,
  capabilities: { input: false, history: true, metrics: true }
}
```

### Shell frame

```js
{
  district: "45a264",
  sequence: 128,
  timestamp: "...",
  source: "pty|hook|history",
  commandId: "...",
  ansi: "...",
  truncated: false
}
```

### Authorization summary

```js
{
  id: "...",
  observer: "chatgpt_morning_01",
  kind: "agent",
  districts: ["45a264"],
  status: "active|expired|revoked",
  expiresAt: "...",
  lastUsedAt: "...",
  web: { mode: "lite", surfaces: ["shell", "history", "metrics"] },
  tunnel: { access: "observe", folders: ["/sandbox"] },
  fingerprint: { identifier: "...", hints: {} }
}
```

Every decoder validates required fields and returns a typed domain value or a
stable protocol error. Pages never reach into unvalidated response objects.

## 6. API client

### Responsibilities

- build canonical routes;
- request JSON with correct `Accept` and CSRF/origin semantics;
- parse stable errors;
- abort obsolete requests;
- handle `401`/`403`/`404`/`409` distinctly;
- expose retry only when safe;
- connect/reconnect WebSockets with sequence resumption;
- report authorization expiry/revocation as state, not generic network failure;
- never log cookies, bearer tokens, invitation IDs, approval codes, or shell
  content by default.

### Proposed public modules

```js
DistrictApi.listDistricts()
DistrictApi.getDistrict(id)
DistrictApi.getHistory(id, query)
DistrictApi.getHistoryLine(id, commandId, line)
DistrictApi.getMetrics(id, range)
DistrictApi.getObservers(id)
DistrictApi.killDistrict(id, confirmation)

SharingApi.listInvitations()
SharingApi.createInvitation(request)
SharingApi.revokeInvitation(id)
SharingApi.listAuthorizations()
SharingApi.revokeAuthorization(id)
SharingApi.listAuthorizationEvents(id)

PairingApi.resolveInvitation(id)
PairingApi.pollApproval(requestId)
PairingApi.beginPasskey()
PairingApi.finishPasskey(assertion)
```

The browser SDK should be usable by `frontend/monitor` without importing page
controllers.

## 7. State model

Use a small explicit store rather than page-global mutable variables.

State partitions:

- `connection`: offline/connecting/live/retrying/unauthorized;
- `identity`: owner or observer grant summary;
- `districts`: normalized summaries keyed by ID;
- `selection`: selected District, command, line, metric range;
- `shell`: ordered frames and viewport follow state;
- `history`: command records and pagination/cursor;
- `activity`: samples, processes, range, aggregation;
- `sharing`: invitations, grants, pending approvals, audit events;
- `ui`: dialogs, non-security preferences, reduced motion.

Security decisions do not live only in client state. The store reflects server
capabilities so controls can be omitted/disabled accurately, while the backend
continues to enforce them.

## 8. Shell console roadmap

### Milestone 8.1 — output fidelity

- Replay history before subscribing to live frames.
- Maintain monotonic sequence ordering.
- Treat the browser console like a terminal alternate screen: stable chrome and
  status regions update in place rather than appending replacement frames.
- Load each historical command/output frame exactly once. Periodic status
  refreshes and reconnect snapshots must deduplicate by stable sequence and
  command/frame identity.
- Append only genuinely new shell frames to browser scrollback.
- Preserve the user's scroll position while they read older output; show a
  **New output** affordance instead of forcing follow mode.
- Re-enter follow mode only through an explicit user action or when the reader
  was already at the bottom before the new frame arrived.
- Render ANSI color/style safely.
- Preserve command boundaries and source attribution.
- Show truncation explicitly.
- Keep copy/select behavior usable.
- Avoid scroll jumps when the user is reading history.

### Milestone 8.2 — follow and navigation

- Follow-live control with clear paused state.
- Deep-link to command and line.
- Find within loaded history.
- Authorized multi-District tabs.
- Ended shell state retains history/metrics.

### Milestone 8.3 — controls

- Show input only when grant capabilities allow it.
- Special keys use named buttons with accessible labels.
- Ctrl/Cmd+K opens kill confirmation for authorized owner/controller only.
- Confirmation names District, process effect, and observer count.
- Read-only observer never sends input messages.

### Acceptance

- Same history content and ANSI meaning as terminal attach.
- Leaving the page open through repeated refresh intervals never duplicates a
  historical line or command.
- Reconnecting after a network interruption merges snapshot and live frames
  without gaps or duplicates.
- No unauthorized input event emitted by UI or keyboard shortcut.
- Mobile layout keeps shell readable without horizontal page overflow.

## 9. Activity and metrics roadmap

### Data

- Shared time range model for instant, span, live tail, and deep link.
- Process samples include stable identity and missing-data semantics.
- Commands/events align on the same timeline clock.
- Backend redaction/privacy state is visible in response metadata.

### UI

- Clear primary question: what is this District doing now?
- Current state first, then resources, then process/command detail.
- Metric charts provide textual summaries and keyboard-accessible ranges.
- No invented trends or implications.
- Deep links reproduce selected District, time range, command, and line.

### Acceptance

- Reloading a metrics URL reproduces the same selection.
- Missing sensors degrade explicitly.
- Observer sees only authorized District data.

## 10. Lite observer roadmap

### Purpose

Give a remote person or agent the smallest useful browser surface without
exposing host/global dashboards.

### UI

- Header: observer name, connection state, expiry.
- District switcher only when more than one ID is allowed.
- Main: shell output.
- Secondary tabs only for allowed `history` and `metrics` surfaces.
- No global nav, host processes, unrelated events, invitation management, or
  hidden owner controls.
- Clear revoked/expired state with a route to request a new invitation.

### Backend contract

- Dedicated scoped payload or server filtering before serialization.
- WebSocket accepts grant and streams authorized IDs only.
- Trying another ID returns `403`, never a redirect that leaks existence.

### Acceptance

- Network trace contains no unauthorized District IDs or dashboard data.
- A direct URL to an unauthorized District is denied.

## 11. Full observer roadmap

Full mode is explicit. It may show overview/activity for allowed Districts but
never owner-only sharing/settings operations.

- Navigation derives from granted surfaces.
- Aggregate cards use only allowed Districts.
- “All Districts” means all in the grant, not all on the host.
- Owner-only actions do not render and remain backend-protected.
- Switching between lite and full requires a new/updated grant, not a query
  parameter.

## 12. Mobile pairing roadmap

### Direct authorization

- Resolve invitation.
- Show short connection progress.
- On success, open authorized lite/full destination.

### Six-digit step-up

- Title explains that the host requires approval.
- Show the six-digit code in selectable, high-contrast text.
- Explain: “Tell this code to the person at the District host.”
- Poll with bounded backoff and visible expiry.
- Allow retry only by creating a new request after expiry/denial.
- Never imply that entering the code on the phone approves itself.

### Native host dialog

- Show observer, District IDs, scopes, expiry, and reuse.
- Labeled six-digit input with paste support.
- **Approve observer** and **Deny** actions.
- Record the decision on the authorization audit.
- Future SMS/notification recognition uses the same local typed API and still
  requires owner-configured consent rules.

### Passkeys

- Offer after a successful trusted pairing, not before context exists.
- Explain hostname binding and what changes when a temporary public URL changes.
- Provide a manual pairing path when passkeys are unavailable.

## 13. Sharing and authorization management roadmap

### Invitation creation

Use a progressive form:

1. observer name and kind;
2. District IDs;
3. web mode/surfaces;
4. folder roots and tunnel capabilities;
5. expiry and single/reusable;
6. review and create;
7. QR, public URL, custom URI, curl/lite command.

Do not expose risky capabilities as an undifferentiated checkbox wall. Group
read, write/control, network/device, and elevation. Show host policy may require
approval during handshake; do not put a factor selector on the invitation.

### Authorization list

Row content:

- observer instance and kind;
- active/expired/revoked status in text;
- District count/names;
- lite/full mode;
- highest-risk scope;
- last use and expiry;
- fingerprint summary.

Filters: status, observer kind, District, invitation. Search matches observer
name and authorization ID. Default sort: pending approvals, active expiring
soon, other active, expired/revoked.

### Detail

- exact District allowlist;
- web surfaces;
- folder roots;
- operation permissions;
- fingerprint facts labeled as observations;
- issue/last-use/expiry timestamps;
- invitation reference and use number;
- chronological audit events;
- revoke action.

### Revocation

- One clear action.
- Confirmation names observer and next-request consequence.
- On success, update row immediately and terminate matching live sockets.
- Explain that existing downloaded output/history is not erased.

## 14. Error taxonomy and copy

Frontend errors map stable codes to useful states:

| Condition | User-facing outcome |
| --- | --- |
| Invitation not found | “This invitation is not available.” |
| Invitation expired | “This invitation expired. Ask the host for a new one.” |
| Invitation already used | “This single-use invitation was already used.” |
| Approval pending | “Waiting for approval at the District host.” |
| Approval denied | “The host denied this request.” |
| Grant expired | “Your access expired.” |
| Grant revoked | “The host revoked this access.” |
| Scope denied | “This access does not include history for this District.” |
| Host offline | “The District host is offline or unreachable.” |
| Public route lost | “The public route ended. Your authorization is preserved.” |
| Protocol mismatch | “Update District to connect to this host.” |

Do not use “Something went wrong” when the server supplied a safe stable cause.
Do not reveal whether unrelated District IDs exist.

## 15. Component roadmap

### Foundation

- Button, icon button, input, select, checkbox/switch, tabs, dialog, menu,
  tooltip, badge, table/list, empty/error/loading states.
- Use the established design system and icon family.
- Detached fixed overlays for menus that must float over shell output.

### District components

- `DistrictIdentity`
- `DistrictStateBadge`
- `DistrictTabs`
- `ShellViewport`
- `AnsiLine`
- `CommandBoundary`
- `HistoryNavigator`
- `MetricRangePicker`
- `ObserverPresence`
- `GrantExpiry`
- `ScopeSummary`
- `InvitationSharePanel`
- `ApprovalCode`
- `AuthorizationRow`
- `AuthorizationAudit`
- `KillDistrictDialog`

Every component documents inputs, states, keyboard behavior, empty/error state,
and whether it is owner-only or observer-safe.

## 16. CSS architecture roadmap

The owned CSS graph must implement the mandated hierarchy:

```text
static literals + runtime literals
              -> reusable derived values
              -> generic design specifications
              -> concrete contextual aliases
              -> component declarations
```

Work items:

1. Inventory every custom property in District and `frontend/monitor`.
2. Identify the actual runtime-written interface.
3. Classify definitions and reject unresolved references.
4. Consolidate true shared primitives/derived values.
5. Move complete grid, size, color, typography, and motion expressions into
   generic specifications.
6. Give each concrete component contextual aliases.
7. Remove terminal `calc`, `min`, `max`, `clamp`, `minmax`, `color-mix`, and
   `repeat` expressions from component declarations.
8. Add recursive property-aware validation.
9. Verify 390, 1440, and 1728 layouts from rendered DOM.

Avoid a mass mechanical rename that creates generated/collision token names.
Keep cleanup scoped and reviewable.

## 17. Accessibility roadmap

- Semantic landmarks and headings.
- One page title; active navigation is not a duplicate title.
- Labeled inputs, including six-digit code and invitation fields.
- Visible focus everywhere.
- Keyboard-equivalent shell controls.
- No color-only status.
- Contrast at least WCAG AA.
- Reduced motion preserves content and completion.
- Live regions for connection/approval changes without announcing every output
  line.
- Tables/lists remain understandable at mobile widths.
- Charts provide text/table alternatives.
- Dialog focus trap, initial focus, Escape behavior, and return focus.
- One-time-code inputs allow paste and platform autofill.

## 18. Security implementation roadmap

- Treat all response strings and shell output as text unless parsed by the ANSI
  tokenizer.
- No HTML injection helpers.
- Same-origin and CSRF protections for cookie mutations.
- WebSocket origin and grant validation at connect and throughout lifecycle.
- Clear sensitive state on revoke/logout.
- Never persist invitation IDs, codes, tokens, or output in localStorage.
- Avoid credentials in URL query parameters after handshake.
- Redact secrets from frontend logs and error reports.
- Content Security Policy compatible with static scripts/templates.
- Frame-ancestor policy prevents clickjacking of approvals/management.
- Public errors do not leak host topology or unrelated District existence.

## 19. Test roadmap

### Unit

- model decoders and validation;
- route construction/parsing;
- selectors and capability checks;
- ANSI tokenization/rendering;
- state transitions and reconnect;
- error mapping;
- invitation form serialization;
- authorization list/filter/sort.

### Contract

- Python fixtures consumed by JS tests;
- protocol version mismatch;
- all enum/state variants;
- lite/full payload differences;
- multi-District allowlists;
- direct and step-up handshake responses.

### Browser

- owner overview;
- single-District shell;
- ended shell/history;
- activity range/deep link;
- phone direct pairing;
- phone six-digit pairing;
- lite observer;
- full scoped observer;
- multiple District switcher;
- expired/revoked states;
- authorization list/detail/revoke;
- kill confirmation;
- keyboard-only and screen-reader-oriented checks.

### Security negative

- unauthorized ID in URL;
- hidden owner control invoked directly;
- cross-origin fetch/mutation;
- WebSocket connects then grant revoked;
- stale cookie;
- invitation/code/token pasted into normal fields;
- malicious ANSI/HTML-like output;
- oversized output and reconnect replay.

### Visual

- baseline and changed screenshots at identical widths/data/states;
- 390, 1440, 1728 rendered DOM spacing inspection;
- focus, hover, selected, error, loading, empty, offline, revoked;
- no collision/overflow in screenshot-marked viewports;
- dashboard public HTTPS preview and valid Better Design review receipt before
  calling a dashboard complete.

## 20. Frontend phases

### F0 — inventory and feature map

- Build/update Better Design feature map.
- Map routes, templates, scripts, CSS, backend endpoints, and shared monitor
  code.
- Capture owner/observer mobile/desktop baselines.

**Exit:** every existing surface and data dependency is mapped.

### F1 — shared protocol/model

- Canonical decoders, routes, errors, client, stream, fixtures.
- No visual redesign yet.

**Exit:** existing pages can consume shared modules without behavior loss.

### F2 — shell/history fidelity

- ANSI, replay/live merge, deep links, follow state, read-only enforcement.

**Exit:** terminal/web parity fixtures and browser tests pass.

### F3 — activity/metrics

- Shared range model and authorized sensor views.

**Exit:** canonical URLs reproduce selection and no unauthorized data appears.

### F4 — lite observer

- Minimal page and dedicated scoped payload/stream.

**Exit:** network trace proves no dashboard/global data.

### F5 — pairing/passkeys

- Public invitation resolution, direct/code flows, return credentials.

**Exit:** phone flows pass local and public end-to-end tests.

### F6 — sharing/authorization management

- Invitation wizard, grant list/detail/events/revoke.

**Exit:** revocation terminates access on next request/live socket.

### F7 — full scoped observer and multi-District

- Authorized aggregates/navigation, uniform allowlist enforcement.

**Exit:** all REST/WebSocket paths pass multi-District isolation tests.

### F8 — owner overview consolidation

- Rebuild overview from shared components/data, preserving supplied content and
  behavior.

**Exit:** dashboard structure, accessibility, visual, spacing, comprehension,
  and public preview review gates pass.

### F9 — hardening and deletion

- Remove duplicate legacy APIs/controllers/styles only after parity evidence.
- Bundle/performance/offline/reconnect/CSP tests.

**Exit:** no dead compatibility path remains and full suites pass.

## 21. Frontend definition of done

The frontend is complete only when:

1. one shared model powers all pages;
2. no owned dynamic UI relies on HTML string parsing;
3. lite/full and owner/observer boundaries are server-enforced;
4. history and ANSI match the shell;
5. canonical GET/URI deep links reproduce visible state;
6. direct and six-digit phone flows work;
7. every observer authorization is visible and revocable;
8. multi-District access never leaks other Districts;
9. all keyboard/accessibility states work;
10. CSS hierarchy validation is clean;
11. JS syntax/lint/unit/contract/browser/security suites pass;
12. visual evidence is captured at required widths;
13. Better Design review gates are complete for changed UI;
14. documentation and UI copy match live behavior.

Until these conditions pass, individual milestones may be complete, but the
District frontend remains in progress.

---

## 22. Fresh Audit Findings & Remediation Plan (2026-10-26)

### 22.1 What Is Implemented Today

- **Console (`tools/district/web/console.html`, `js/console.js`, `css/console.css`):**
  - Loads durable command/output transcript (`/district/session/v1/<id>/history?json` and `/api/sessions/<id>/transcript`) for non-tmux and tmux shells, renders ANSI SGR sequences, and supports observer-aware `Ctrl+K` kill confirmation.
- **Activity Workspace (`tools/district/web/activity.html`, `js/activity/*.js`, `css/activity.css`):**
  - Ported from `frontend/monitor` and wired to `/api/activity` and `/district/session/v1/<id>/metrics` (`activity_model.py`, `activity_store.py`, `activity_sampler.py`, `activity_api.py`, `activity_io.py`).
- **Pairing & Passkeys (`pair-probe.html`, `passkey-enroll.html`, `passkey-auth.html`, `js/passkeys.js`):**
  - LAN probe handoff, 6-digit remote pairing approval, and WebAuthn passkey registration/authentication endpoints wired.

### 22.2 Open `exactus --lints` Frontend Findings (145 findings to fix)

1. **`HTML002` — Inline `<script>` blocks (3 findings):**
   - [ ] `tools/district/web/pair-probe.html:38`: Extract inline probe script to `/assets/js/pair-probe.js`.
   - [ ] `tools/district/web/passkey-auth.html:29`: Extract inline script to `/assets/js/passkeys.js` (or `/assets/js/passkey-auth.js`).
   - [ ] `tools/district/web/passkey-enroll.html:33`: Extract inline script to `/assets/js/passkeys.js` (or `/assets/js/passkey-enroll.js`).
2. **`dot-notation` in `tools/district/web/js/activity/model.js` (32 findings):**
   - [ ] Define `@typedef` for raw API process/session/snapshot payloads and replace `raw["pid"]`, `raw["command"]`, `raw["cpuPercent"]`, etc. with dot notation (`raw.pid`, `raw.command`, `raw.cpuPercent`).
3. **Class methods not using `this` (`JS001`, 6 findings):**
   - [ ] `tools/district/web/js/activity/activity.js`: Convert `flatten` (line 68), `setConnection` (line 82), and `renderNavigation` (line 93) to `static name = (...) => ...`.
   - [ ] `tools/district/web/js/activity/tree.js`: Convert `header` (line 18) and `metric` (line 65) to `static` arrow methods.
   - [ ] `tools/district/web/js/activity/widgets.js`: Convert `badge` (line 30) to a `static` arrow method.
4. **Static inline custom-property styles (`JS005`, 2 findings):**
   - [ ] `tools/district/web/js/activity/gantt.js:9-10`: Remove `bar.style.setProperty("--dynamic-mon-bar-left", "0%")` and `bar.style.setProperty("--dynamic-mon-bar-width", "100%")`; move default `0%` / `100%` values into `.mon-b` CSS rules in `tools/district/web/css/activity.css`.
5. **TypeScript / JSDoc strictness across `js/activity/*.js`, `js/passkeys.js`, `js/ansi.js`, and `tests/tools/district/js/*.test.mjs` (102 findings):**
   - [ ] `TS4111` (15 findings): Use bracket access (`element.dataset["metric"]`, `element.dataset["terminalLine"]`, `element.dataset["heat"]`, `element.dataset["level"]`, etc.) wherever `DOMStringMap` index signatures are accessed.
   - [ ] `TS2339` / `TS7006` / `TS7053` / `TS2531` / `TS2412` in `activity/*.js` (81 findings): Add complete JSDoc `@typedef` and `@param` annotations for `ActivityProcessNode`, `CustomEvent<{...}>`, and metric maps.
   - [ ] `TS2769` / `TS2339` / `TS2739` / `TS2741` / `TS2345` in `tools/district/web/js/passkeys.js` (21 findings): Add `@typedef` for server registration/authentication option payloads and narrow `PublicKeyCredential` / `AuthenticatorAttestationResponse` / `AuthenticatorAssertionResponse`.
   - [ ] `tests/tools/district/js/app.test.mjs:78` (`TS4111`) and `tests/tools/district/js/pure.test.mjs:394` (`TS2345`): Fix `dataset["terminalLine"]` access and add `output` field to the transcript test fixture.

### 22.3 Remaining Frontend Milestones (F4, F6, F7, F8, F9)

- [ ] **F4 (Lite Observer):** Dedicated minimal observer view for single/scoped District grants with zero global dashboard leakage.
- [ ] **F6 (Sharing & Authorization UI):** Progressive invitation creation sheet, active grant list with fingerprint/scope/expiry, audit log drawer, and one-click coupled revocation.
- [ ] **F7 (Full Scoped Observer):** Filter overview and activity aggregates strictly to granted District IDs on both server and client.
- [ ] **F8 & F9 (Overview Consolidation & Better Design Review):** Run `inspect-spacing`, `check-comprehension`, and `finalize-dashboard-review` at 390, 1440, and 1728 viewports.

---

## 23. Hyper-Detailed File-by-File Frontend Implementation Specification

### Task F-Lint-1: Extract Inline HTML Scripts (`HTML002` — 3 files)

1. **`tools/district/web/pair-probe.html` + `tools/district/web/js/pair-probe.js`:**
   - In `pair-probe.html`:
     Replace `<script>...</script>` (lines 38–68) with:
     ```html
     <script type="module" src="/assets/js/pair-probe.js"></script>
     ```
     Attach runtime endpoints on `<main class="pair-probe" id="pair-probe" data-lan-probe="__LAN_PROBE__" data-continue-url="__CONTINUE_URL__">`.
   - In `tools/district/web/js/pair-probe.js`:
     Read `document.getElementById("pair-probe")?.dataset["lanProbe"]` and `dataset["continueUrl"]`, run bounded `fetch(lanProbe, { mode: "cors", credentials: "include", signal: AbortSignal.timeout(1800) })`, and navigate via `window.location.replace(...)`.
2. **`tools/district/web/passkey-auth.html` & `tools/district/web/passkey-enroll.html`:**
   - Remove inline `<script type="module">` blocks from both HTML files.
   - Add `data-passkey-mode="authenticate"` (on `passkey-auth.html`) and `data-passkey-mode="register"` (on `passkey-enroll.html`) to `<body>`, load `<script type="module" src="/assets/js/passkeys.js"></script>`, and bind `#action` click in `PasskeyClient.mount()` inside `passkeys.js`.

### Task F-Lint-2: Type `tools/district/web/js/passkeys.js` (21 TS findings)

- Define explicit JSDoc types at top of `tools/district/web/js/passkeys.js`:
  ```js
  /** @typedef {{id: string, type?: PublicKeyCredentialType, transports?: AuthenticatorTransport[]}} RawCredentialDescriptor */
  /** @typedef {{challenge: string, rp?: PublicKeyCredentialRpEntity, user?: {id: string, name: string, displayName: string}, pubKeyCredParams?: PublicKeyCredentialParameters[], timeout?: number, excludeCredentials?: RawCredentialDescriptor[], authenticatorSelection?: AuthenticatorSelectionCriteria, attestation?: AttestationConveyancePreference}} RawCreationOptions */
  /** @typedef {{challenge: string, timeout?: number, rpId?: string, allowCredentials?: RawCredentialDescriptor[], userVerification?: UserVerificationRequirement}} RawRequestOptions */
  /** @typedef {{options?: RawCreationOptions, request_id?: string}} EnrollBeginResponse */
  /** @typedef {{options?: RawRequestOptions, request_id?: string}} AuthBeginResponse */
  ```
- In `PasskeyClient.bytes(base64url)`: return `Uint8Array<ArrayBuffer>` (`new Uint8Array(Array.from(binary, char => char.charCodeAt(0))).buffer`) so `BufferSource` assignments satisfy `TS2769`.
- In `PasskeyClient.creationOptions(raw)` and `PasskeyClient.requestOptions(raw)`: construct full `PublicKeyCredentialCreationOptions` and `PublicKeyCredentialRequestOptions` objects (resolving `TS2739` and `TS2741`).
- In `PasskeyClient.serializeCreation(credential)` and `PasskeyClient.serializeAssertion(credential)`: narrow `credential.response` via `if (!(credential.response instanceof AuthenticatorAttestationResponse))` and `if (!(credential.response instanceof AuthenticatorAssertionResponse))` (resolving `TS2339` on `attestationObject`, `getTransports`, `authenticatorData`, `signature`, `userHandle`).

### Task F-Lint-3: Type & Clean `tools/district/web/js/activity/*.js` (119 findings)

1. **`tools/district/web/js/activity/model.js` (32 `dot-notation` findings):**
   - Add `@typedef` for `RawProcessPayload`, `RawSessionPayload`, and `RawDashboardSnapshot`.
   - Replace every `row["pid"]`, `row["parentPid"]`, `row["name"]`, `row["command"]`, `row["cpuPercent"]`, `row["rssBytes"]`, `row["readBytes"]`, `row["writeBytes"]`, `row["ports"]`, `row["processes"]`, `row["id"]`, `row["agent"]`, `row["state"]`, `row["cwd"]`, `row["ageSeconds"]`, `row["networkBytesSupported"]`, `payload["server"]`, `payload["sessions"]`, `payload["sampleMs"]` with dot-notation property accesses on the typed JSDoc objects.
2. **`tools/district/web/js/activity/tree.js` (35 findings):**
   - Change `header()` (line 18) and `metric(process, metric)` (line 65) to `static header = () => ...` and `static metric = (process, metric) => ...` (`JS001`).
   - Add `@param {HTMLElement} container`, `@param {ActivityRow[]} rows`, `@param {ActivityStateValue} state`, `@param {ActivityRow} row`, `@param {ActivityProcess} process` JSDoc annotations (`TS7006`, `TS2339`).
   - Replace `el.dataset.activityMetric`, `el.dataset.metric`, `el.dataset.processKey`, `el.dataset.depth`, `el.dataset.dist`, `el.dataset.focusMetric` with bracket notation `el.dataset["activityMetric"]`, etc. (`TS4111`).
3. **`tools/district/web/js/activity/activity.js` (30 findings):**
   - Change `flatten`, `setConnection`, and `renderNavigation` to `static` arrow methods (`JS001`).
   - Annotate `/** @type {ActivityRow[]} */ this.processes = [];` in constructor (`TS7008`).
   - Narrow `CustomEvent` listeners with `/** @type {CustomEvent<ActivityStateValue>} */ (event).detail` (`TS2339`).
   - Replace `void this.loadShellIo(...)` with `this.loadShellIo(...).catch(...)` (`no-void`).
   - Access `link.dataset["connected"]` with bracket syntax (`TS4111`).
4. **`tools/district/web/js/activity/widgets.js` (7 findings), `gantt.js` (5 findings), `shellio.js` (4 findings), `timeline.js` (3 findings), `api.js` (1 finding), `heat.js` (1 finding), `ansi.js` (1 finding):**
   - Convert `ActivityWidgets.badge` to `static badge = ...` (`JS001`).
   - Remove static `style.setProperty("--dynamic-mon-bar-left", "0%")` and `"100%"` in `gantt.js` (`JS005`) and define those defaults in `tools/district/web/css/activity.css`.
   - Remove dead `let decoded = ""` initializer in `shellio.js:9` (`no-useless-assignment`).
   - Add `@param` types to all remaining callbacks and use bracket notation for `dataset["..."]`.
