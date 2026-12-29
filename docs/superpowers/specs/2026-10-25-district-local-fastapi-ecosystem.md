# District local FastAPI application ecosystem

| Field | Value |
|---|---|
| Status | Proposed; architecture direction decided by owner |
| Owner | Kairos Toolbox |
| Last updated | 2026-10-25 |
| Authors | Project owner and Codex |
| Reviewers | Security, District, Bowman, Charter, Maire, Stationer |
| Related docs | `2026-10-24-maire-design.md`, `2026-10-24-maire-evocator-partition.md`, `docs/tools/district/DOCS.md` |
| Scope | District as an on-demand local FastAPI app, its mobile control surface, pairing, Bowman capability URIs, and install/build lifecycle |

## Decision

District is a **local serverless FastAPI application** whose entry points are
managed under one Bowman address umbrella.

“Serverless” describes the local lifecycle, not a cloud FaaS product: the
runtime is dormant until a `district://` invocation, installed launcher,
local app shortcut, or paired device needs it. One per-user coordinator starts
or reuses the FastAPI process, loads only the requested capability adapter,
and tears temporary grants and exposures down when they expire. The control
panel, device pairing, local file delivery, service proxy, shell attachment,
and URI redemption all use this one runtime.

Bowman owns identity, signed intent, attenuation, expiry, replay prevention,
trusted request context, and the transport-neutral link that can be expressed
as a custom URI, local URL, LAN/Charter URL, or QR code. District owns local
resources and execution.
Charter is the only public-exposure boundary. Maire owns installation,
updates, repair, native elevation, and uninstall. Stationer owns frozen and
native builds, partitioned caches, and grouped guest payloads.

## Outcome

A user can install District as a self-contained local app, open a native-feeling
control panel, pair a phone, and create a time-limited Bowman URI for any
registered local capability. Examples include:

- let a temporary chat read one selected Markdown file;
- let a peer visit one HTTP service already listening inside a District
  session;
- let a peer view, attach to, or send input to one shell for ten minutes;
- invoke a registered District action once;
- revoke any grant immediately from the local app.

“Allow everything” means **every operation can be represented by a registered,
typed capability**. It does not mean an unbounded bearer link can read every
file, reach every port, or run arbitrary shell commands.

## Goals

1. One local FastAPI runtime and one trust model across desktop, mobile, URI,
   and automation surfaces.
2. Bowman links that can describe files, services, shells, District commands,
   and future plugin-provided capability kinds, then render as a custom URI,
   localhost URL, reachable web URL, or QR code without changing authority.
3. Explicit recipient, resource, rights, lifetime, use count, and revocation
   for every share.
4. A useful mobile app: sessions, shares, devices, and console actions fit a
   phone without reproducing the desktop dashboard.
5. Pairing that creates device trust without silently granting access to all
   resources.
6. Native OS authentication immediately before sensitive or privileged
   operations.
7. Fast, self-contained installation and clean uninstall on macOS, Windows,
   Debian-family Linux, and Alpine.
8. One grouped source/cache payload per Docker, VM, or remote guest, with
   partition pieces collected for the next build.

## Non-goals

- A permanently public dashboard.
- A cloud account as a prerequisite for local use.
- Treating device pairing as blanket authorization.
- Encoding long-lived bearer secrets in browser history.
- Replacing Bowman, Charter, Maire, Stationer, or Conjure with District code.
- A free-form URI that directly evaluates Python, shell, SQL, or template
  text.

## Current foundation

The design extends working seams rather than replacing them:

| Existing capability | Current owner | Keep or change |
|---|---|---|
| FastAPI app, static dashboard, REST routes, WebSocket | `tools/district/web.py` | Keep; split composition from lifecycle and mount capability routers |
| Same-origin and paired-session guard | `tools/district/web.py` | Keep; add grant-session guard for external capability access |
| Pairing, LAN proof, handoff, session cookie | `tools/district/pairing.py` | Keep; add persistent device records and selective revocation |
| Signed, expiring Bowman operation URIs | `tools/district/bowman_api.py` | Generalize from a fixed IPC map to registered capability manifests |
| One-use dashboard URI tickets | `tools/district/uri_registry.py` | Migrate into the capability grant store |
| Host/session resource and listening-port facts | `tools/district/resources.py`, `web.py` | Reuse for service discovery |
| Public exposure | `tools/district/exposure.py`, Charter | Keep as the only remote ingress owner |
| URI OS handler | `tools/district/url_handler.py` | Make it a bootstrap/redeem launcher, not the executor |
| Install, URI-handler registration, web startup | District installer today | Move mechanisms to Maire receipts and reversible actions |

The current `web/js/uris.js`, `palette.js`, and `host.js` modules are not wired
into the primary dashboard navigation. The new information architecture must
integrate them instead of leaving capabilities as hidden modules.

## System architecture

```mermaid
flowchart LR
    OS[OS URI handler or app launcher] --> COORD[District coordinator]
    PHONE[Paired phone] --> INGRESS[Loopback, LAN, or Charter ingress]
    CHAT[Temporary chat or peer] --> INGRESS
    INGRESS --> API[On-demand FastAPI runtime]
    COORD --> API
    API --> PAIR[Pairing and device trust]
    API --> GRANTS[Capability grant service]
    API --> UI[Local control app]
    GRANTS --> BOWMAN[Bowman verifier and trusted context]
    GRANTS --> ADAPTERS[Capability adapter registry]
    ADAPTERS --> FILE[Artifact reader]
    ADAPTERS --> SERVICE[Bounded service proxy]
    ADAPTERS --> SHELL[Shell stream and input]
    ADAPTERS --> ACTION[District command adapter]
    SERVICE --> CHARTER[Charter exposure]
    SHELL --> IPC[District IPC and session backends]
    ACTION --> IPC
    FILE --> FS[Selected local resource]
    MAIRE[Maire install and uninstall] --> COORD
    STATIONER[Stationer grouped builds] --> MAIRE
```

### Process model

1. `district://...`, the application shortcut, or `district --app` contacts a
   per-user coordinator over the existing authenticated IPC boundary.
2. If the FastAPI runtime is healthy, the coordinator reuses it. Otherwise it
   starts one on a random loopback port and records PID, process start token,
   port, and local URL atomically.
3. The runtime mounts the local application and the registered capability
   adapters. It does not open a LAN or public listener unless a user creates a
   grant that needs one.
4. An idle runtime may stop after a configurable grace period only when no
   console client, active grant, pending pairing, or exposure remains.
5. Temporary adapters, Charter tunnels, sockets, cookies, and streams are
   closed at expiry, explicit revocation, recipient disconnect, or runtime
   shutdown.

Only one coordinator owns a user profile. Start/reuse is serialized with the
shared partition launcher lock. Process identity includes a start token so a
reused PID cannot be mistaken for District.

## Bowman capability model

### Capability envelope

The signed Bowman request carries or cryptographically binds the following:

| Field | Purpose |
|---|---|
| `version` | Schema and verification behavior |
| `request_id` | Stable audit and replay identity |
| `issuer` | Host or delegating principal |
| `audience` | One host, device, chat, peer, or named recipient |
| `subject` | Authenticated issuer identity |
| `capability` | Registered type such as `artifact.read` |
| `resource` | Opaque, adapter-owned resource identifier |
| `rights` | Fixed allowed methods or actions |
| `issued_at`, `not_before`, `expires_at` | Validity window |
| `max_uses` | One-use or bounded-use contract |
| `session_ttl` | Maximum redeemed browser/WebSocket session lifetime |
| `constraints` | Adapter-specific bounds such as path, port, or byte range |
| `parent_id` | Delegation lineage when a capability was attenuated |
| `nonce` | Replay protection |

The raw local path, IPC authentication key, shell secret, Charter credential,
or long-lived bearer credential is never serialized into the URI.

### Initial capability kinds

| Capability | Resource | Rights | Default lifetime | Native authentication |
|---|---|---|---:|---|
| `artifact.read` | One selected immutable snapshot or live file handle | metadata, read, optional download | 10 minutes | When leaving the host or the file is outside an approved root |
| `service.visit` | One discovered listener owned by one session/process | HTTP methods and path prefix | 30 minutes | When exposed beyond a paired device |
| `shell.view` | One session transcript/stream | read only | 10 minutes | No, unless policy marks the session sensitive |
| `shell.attach` | One reconnectable session | stream and resize | 10 minutes | Yes for a new recipient |
| `shell.send` | One session | bounded text and named safe keys | 5 minutes | Yes |
| `district.command` | One catalogued command with fixed inputs | execute once | 2 minutes | According to command danger level |
| `dashboard.read` | Host/session summaries | read | 30 minutes | No after device pairing |
| `dashboard.control` | Approved control-panel actions | fixed action set | 10 minutes | Yes when rights include mutation |
| `capability.delegate` | One existing grant | attenuate only | Parent lifetime | Yes |

Plugins register capability types through manifests. A manifest declares its
name, input schema, rights vocabulary, resource resolver, materializer,
cleanup behavior, sensitivity, and authentication policy. Registration is an
allowlist loaded from installed, verified packages. A delegated grant can only
reduce resources, rights, expiry, session lifetime, and use count.

### Grant record

`CapabilityGrant` is the durable control-plane record. Secret bearer material
is not stored.

```text
id, request_id, parent_id
issuer_device_id, recipient_kind, recipient_label
capability, resource_id, rights, constraints
created_at, not_before, expires_at, revoked_at
max_uses, use_count, active_session_count
exposure_id, adapter_state, last_used_at
```

Grant state is `pending_auth`, `active`, `redeemed`, `expired`, `revoked`, or
`failed`. State transitions are transactional. Revocation is monotonic.

## Bowman address umbrella

A Bowman link is the canonical signed request. Its authority is independent of
how a person or device opens it. Bowman therefore grows a transport-neutral
`SignedLinkManager` (proposed owner: `tools/bowman/link.py`) above the current
`SignedURIManager`; the current manager remains a compatible custom-URI
codec.

One link may be presented as:

| Presentation | Example role |
|---|---|
| Native custom URI | `district://request/v2/<envelope>` starts or focuses the installed local app |
| Local FastAPI URL | `http://127.0.0.1:<port>/b/<handoff>` opens the same request in a browser on the host |
| Reachable LAN URL | `http://<host-lan-address>:<port>/b/<handoff>` lets a nearby phone redeem it |
| Chartered HTTPS URL | `https://<managed-origin>/b/<handoff>` lets an approved remote recipient redeem it |
| QR code | A visual encoding of the best reachable Bowman URL for the intended device |

The QR contains no second pairing protocol and grants no additional rights.
It is simply another expression of the same Bowman link, with the same request
id, signature, audience, resource, rights, expiry, use limit, revocation, and
audit record. Scanning and copying must converge on the same FastAPI
redemption endpoint.

Bowman also owns endpoint registration for local URLs: host identity, loopback
origin, optional LAN/Charter origin, route prefix, process start token, and
validity. District supplies the live FastAPI endpoint; Bowman binds a signed
link to an allowed registered endpoint. A caller cannot replace the authority,
port, or route and retain a valid request.

`localhost` is meaningful only on the machine opening the link. When a QR is
intended for a phone, Bowman renders the same link against a registered LAN or
Charter origin; it never emits `localhost` for a different device. The
transport changes, but capability authority does not.

## URI and HTTP protocol

### URI roles

There are two canonical native URI shapes:

- `district://open/...` is a local application intent. It starts/reuses the
  runtime and opens the local app at a safe route.
- `district://request/v2/<signed-envelope>` is a Bowman capability handoff.
  The OS handler sends it to the local runtime for inspection and redemption.

The equivalent web presentation is `/b/<one-use-handoff>` on a Bowman-registered
FastAPI origin. The handoff is an opaque reference to the same signed request,
not a weaker URL token or a copy of a local filesystem path.

The custom URI is a bootstrap channel, not the content transport. Large files,
terminal frames, and proxied service traffic travel over HTTP or WebSocket
after redemption.

### Redemption sequence

```mermaid
sequenceDiagram
    participant U as User or peer
    participant H as OS URI handler
    participant C as District coordinator
    participant F as Local FastAPI runtime
    participant B as Bowman
    participant A as Capability adapter

    U->>H: Open district://request/v2/...
    H->>C: Forward signed envelope
    C->>F: Start or reuse runtime
    F->>B: Verify signature, audience, time, nonce, lineage
    B-->>F: Trusted request context
    F->>U: Show exact resource, rights, recipient, expiry
    U->>F: Approve; native authentication if policy requires
    F->>A: Materialize bounded resource
    A-->>F: Ephemeral endpoint/session
    F-->>U: One-use HTTPS handoff
    U->>F: Redeem handoff
    F-->>U: HttpOnly capability session; clean URL
    Note over F,A: Expiry or revoke closes session, proxy, and exposure
```

The one-use handoff is exchanged immediately for an `HttpOnly`, `Secure` when
applicable, `SameSite=Strict` cookie or a WebSocket-bound session token. The
browser is redirected to a clean URL so bearer material does not remain in
history, screenshots, referrers, or copied links.

### FastAPI routes

The prefix is versioned and separate from the compatibility `/api/uris`
surface.

| Method and route | Guard | Purpose |
|---|---|---|
| `GET /api/v2/runtime` | paired local session | Runtime health, identity, and idle state |
| `GET /api/v2/capabilities` | paired local session | Registered capability manifests |
| `POST /api/v2/grants` | paired + policy auth | Validate and create a grant |
| `GET /api/v2/grants` | paired local session | List grants without bearer secrets |
| `GET /api/v2/grants/{id}` | paired or scoped grant | Read one grant and countdown |
| `POST /api/v2/grants/{id}/revoke` | issuer/owner | Revoke and synchronously clean up |
| `GET /b/{handoff}` | Bowman link | Inspect or exchange a native, local, LAN, Charter, or QR presentation |
| `POST /api/v2/redeem` | signed envelope or handoff | Validate and exchange once |
| `GET /api/v2/artifacts/{id}` | `artifact.read` | Stream bounded content with size policy |
| `ANY /api/v2/services/{id}/{path}` | `service.visit` | Reverse proxy within method/path bounds |
| `WS /api/v2/shells/{id}` | shell capability | View/attach/send according to rights |
| `GET /api/v2/devices` | paired owner | List paired devices and last use |
| `POST /api/v2/devices/{id}/revoke` | paired + native auth | Revoke one device and its grants |

All state-changing browser requests require same-origin validation and a CSRF
token bound to the capability session. External origins are denied by default;
CORS is not used as an authorization mechanism.

## Resource adapters

### Local artifact

The user chooses the file through District or a native file picker. District
opens and identifies it before minting the grant. The adapter records a stable
resource id, canonical path hash, file identity, size, media type, and whether
the share is a snapshot or live view.

For Markdown, the recipient gets raw content by default and an optional
sanitized preview. Preview rendering forbids script execution, remote embeds,
and ambient file resolution. Symlink traversal and path replacement after
approval are detected from file identity. Size and byte-range limits apply.

### Running service

District already collects listening ports for session processes. Discovery
joins listener, PID/process identity, District session, command, workspace,
protocol guess, and loopback address. The user selects one discovered service;
manual ports require an explicit advanced path and validation.

The proxy connects only to the approved loopback address and port. It rejects
rebinding to another address, strips hop-by-hop headers, limits body sizes and
connection duration, and constrains methods and path prefixes. Public reach is
created through Charter only for the lifetime of the grant.

### Shell

Shell rights are intentionally separate:

- `view`: transcript and live output only;
- `attach`: interactive stream and terminal resize;
- `send`: text plus an allowlist of named keys;
- process kill and arbitrary District commands require separate capabilities.

The adapter binds to one stable session id and validates that it is still the
same process/session before each mutation. On expiry it closes peer streams;
it does not kill the underlying shell.

## Pairing and device trust

Pairing establishes a device identity and a renewable browser session. It does
not grant every capability.

1. Host asks Bowman to render one one-use, five-minute pairing link. The CLI,
   desktop app, copied URL, and QR code are presentations of that same link.
2. Phone proves LAN proximity or follows an already trusted Charter handoff.
3. District shows host name, device name, requested baseline scope, session
   lifetime, and revocation behavior.
4. The host user approves. Native authentication is requested if policy or
   requested scope requires it.
5. District records a device id, public-key fingerprint when supported,
   created time, last-used time, session expiry, and explicit baseline scopes.
6. The Devices screen lists and revokes one device without rotating every
   credential. “Revoke all” rotates the profile pairing key.

Future device-to-device proof should use a device-held key, with the current
cookie/HMAC model retained as a migration path. Pairing tokens remain one-use
and short-lived.

## Native OS authentication and elevation

Authentication proves the local person approved the operation. Elevation is
requested only when the operation needs system privileges.

| Platform | User-presence/authentication | System elevation |
|---|---|---|
| macOS | LocalAuthentication through a narrow signed helper where available | Authorization Services or the existing Bowman-managed system prompt |
| Windows | Windows Hello/WebAuthn-capable native helper | UAC through Bowman `PrivilegeBroker` |
| Linux | polkit authentication agent | `pkexec` through Bowman `PrivilegeBroker` |

No password is collected by District. The OS owns the credential surface.
Authentication grants are purpose-bound, expire quickly, and are never reused
for a different resource or broader right.

Native authentication is required for system install/uninstall, device
revocation, grant delegation, remote shell mutation, and policy-labelled
sensitive resources. Read-only operations on a currently paired local device
should not prompt repeatedly.

## Local application experience

### Information architecture

Desktop and mobile share nouns and state, not identical layouts.

| Primary area | Purpose |
|---|---|
| Home | Host health, active work, urgent failures, resume last session |
| Sessions | Find a session, inspect it, attach, or create a bounded share |
| Shares | Create and manage grants, countdowns, recipients, use, revoke |
| Devices | Pair, inspect trust, expire, and revoke devices |

Console is a focused session mode reached from a session, not a fifth
dashboard competing with the four primary areas. Activity and Commands are
secondary views or contextual actions.

### Mobile behavior

- One primary action per screen.
- A compact status strip replaces eight equal metric cards.
- Session rows show state, identity, current task, and one contextual action.
- Filters live in a bottom sheet and never displace the list.
- Session detail begins with the selected session, not global host metrics.
- Share creation is a stepped bottom sheet: resource, recipient, rights,
  lifetime, review.
- Every active grant shows a countdown and a visible Revoke action.
- Destructive or remote-control actions show exact consequences before native
  authentication.
- Bottom navigation reserves safe-area and content padding; it never obscures
  rows or forms.

### Key flows

#### Share a Markdown file with a temporary chat

Sessions → selected session → Share → File → choose `.md` → Temporary chat →
Read only → 10 minutes → review exact path and recipient → authenticate if the
policy requires → copy Bowman URI → grant detail with countdown and revoke.

#### Share the service running in a shell

Sessions → selected session → Services → choose discovered listener → inspect
process and port → choose allowed path/methods → choose recipient and lifetime
→ create URI → Charter exposure only if the recipient is remote → revoke or
automatic teardown.

#### Temporarily attach a chat to a shell

Sessions → selected session → Share shell → choose View, Attach, or Send →
choose recipient → choose 5/10/30 minutes or end-of-session → review → native
authenticate for Attach/Send → create URI → watch peer connection and countdown
→ revoke without terminating the shell.

## Security invariants

1. Default bind is loopback. LAN and public listeners are explicit and
   resource-scoped.
2. Every externally reachable resource has a live grant with an absolute
   expiry.
3. A capability names one adapter, one resource, one recipient/audience, and a
   bounded rights set.
4. Delegation only attenuates.
5. Validation happens before materialization or exposure.
6. Revocation is synchronous from the control plane's perspective: new work is
   refused before cleanup begins.
7. Replayed nonces, expired envelopes, audience mismatch, unknown capability
   kinds, and widened constraints fail closed.
8. Browser bearer material is exchanged once and removed from the visible URL.
9. Logs contain grant ids and decisions, never raw bearer URIs, file contents,
   shell input, pairing keys, or Charter credentials.
10. The file adapter resists traversal, symlink swaps, and replacement races.
11. The service adapter prevents SSRF beyond the selected listener.
12. Shell mutation requires explicit rights and user-presence policy.
13. Runtime shutdown revokes in-memory sessions and closes every exposure.
14. Uninstall stops the coordinator, revokes grants, removes OS handlers and
    services, and then replays the Maire receipt.

## Failure and recovery

| Failure | Required behavior |
|---|---|
| Runtime crashes | Coordinator detects process identity mismatch, closes recorded exposures, and restarts only on demand |
| Device disconnects | Interactive stream closes; grant remains or revokes according to its policy |
| Charter fails | Local grant remains inspectable; remote endpoint is unavailable and no fallback opens a raw port |
| File changes | Snapshot is unchanged; live share revalidates identity and policy before reading |
| Service exits/rebinds | Proxy returns gone and never follows the port to another process |
| Clock changes | Absolute expiry plus monotonic in-process deadline; conservative refusal on ambiguity |
| Uninstall interrupted | Maire journal resumes inversion from the last durable effect |
| Upgrade during grant | Running runtime keeps its resolved version; coordinator switches only for new starts |

## Installation, update, and uninstall

District is delivered as a frozen, self-contained application through Maire.
The install receipt owns:

- frozen payload and versioned app directory;
- launcher and command alias;
- `district://` OS protocol handler;
- application shortcut and optional background coordinator registration;
- shell/provider hooks selected by the user;
- pairing and local state paths that are retained or removed according to an
  explicit uninstall choice;
- native helper and privilege registration;
- shared Maire reference.

User-scope install is the default. System scope invokes Bowman's native
privilege broker. Uninstall is a first-class wizard and CLI operation. It
stops District, revokes active grants, removes handlers/services/hooks in
reverse receipt order, releases shared Maire, and reports retained user data.

The app must remain useful offline. Network is required only for an explicitly
remote share, a verified update, or provisioning a missing runtime dependency.

## Partitioned grouped builds

Stationer builds all six tools and four plugins from one grouped payload per
guest. Conjure owns every Docker, VM, UTM, QEMU, and remote execution.

The grouped payload contains a partition catalog and only the packs needed by
the selected build graph. Each guest materializes only its project subtree.
After the build, reusable pieces are collected back into the partition store:

- Python distributions;
- pip wheel/download cache;
- Inno Setup;
- package-manager archives for Debian and Alpine;
- frozen dependency layers whose fingerprint includes target, ABI, Python,
  lock data, and build-tool version.

No project opens the same VM merely to upload another almost-identical source
tree. A warm unchanged build uploads zero packs and performs zero Python, pip,
or Inno downloads. Installers and frozen artifacts are collected into the
declared `build/bin` and `build/lib` cells with checksums and provenance.

## Proposed source ownership

```text
tools/district/
  application.py             FastAPI composition and UI routes
  runtime.py                 on-demand process lifecycle and idle policy
  coordinator.py             singleton start/reuse/stop over authenticated IPC
  links.py                   District integration for Bowman link presentations
  capabilities/
    model.py                 manifests, envelopes, grants, state
    registry.py              installed capability allowlist
    service.py               create/redeem/revoke orchestration
    store.py                 durable non-secret grant metadata
    auth.py                  native-auth policy and trusted context
    resources.py             file/resource selection
    discovery.py             listeners joined to sessions and processes
    artifact.py              bounded file/Markdown adapter
    service_proxy.py         bounded HTTP/WebSocket proxy
    shell.py                 view/attach/send adapter
    command.py               compatibility District command adapter
  web/
    index.html               application shell
    console.html             focused console mode
    js/shares.js             share creation and grant management
    js/devices.js            pairing and device management
```

`web.py` may be decomposed behind compatibility exports; consumers must not
be forced into a flag day. `uri_registry.py` remains as a v1 compatibility
adapter until existing links and tests have migrated.

## Implementation workstreams

### A. Runtime and compatibility

- Extract FastAPI composition without changing current routes.
- Add coordinator start/reuse/idle-stop protocol and process identity tests.
- Make `url_handler.py` forward to the runtime.
- Preserve `/`, `/console`, `/health`, `/pair`, `/ws`, and `/api/uris` during
  migration.

### B. Capability foundation

- Add immutable typed manifest, envelope, constraint, grant, and state models.
- Add an allowlisted registry and built-in command adapter.
- Add transactional grant store and injected clock/nonce dependencies.
- Add v2 creation, inspection, redemption, revocation, and cleanup routes.
- Teach Bowman to return trusted capability context without dispatching before
  policy and user-presence checks.
- Add Bowman's transport-neutral signed link and registered-endpoint model;
  render the same request as custom URI, local URL, LAN/Charter URL, or QR.
- Migrate pairing QR creation onto the Bowman link model while accepting the
  current v1 tokens during a bounded compatibility period.

### C. Resource adapters

- Artifact snapshot/live reader with Markdown-safe preview.
- Listener discovery joined to District session/process identity.
- Method/path-bounded service proxy and Charter lifetime binding.
- Shell view/attach/send adapters with independent rights.

### D. Pairing and authentication

- Durable device inventory and single-device revocation.
- Device detail, baseline scopes, last use, and expiry.
- Bowman native-auth/elevation seam for macOS, Windows, and Linux.
- Policy tests proving no credential handling occurs in District.

### E. Frontend

- Establish Home, Sessions, Shares, and Devices as the primary IA.
- Build mobile-first session list/detail and contextual console transition.
- Build share composer, review, grant detail/countdown, and revoke flow.
- Build guided pairing and device management.
- Integrate URI modules into the app instead of leaving them orphaned.

### F. Packaging and builds

- Add Maire receipt actions for app shortcut, coordinator, URI handler, native
  helper, and exact uninstall.
- Add a District application manifest to every native package.
- Finish Stationer grouped payload, partition preload/collect, and warm-build
  verification for all ten projects.

## Test plan

### Unit and property tests

- every capability schema rejects missing, unknown, or widened rights;
- delegation never increases resource set, rights, lifetime, sessions, or uses;
- expiry, use counts, revocation, nonce replay, and audience mismatch fail
  deterministically under injected clocks;
- file identity survives allowed reads and refuses symlink/replacement races;
- proxy cannot connect outside the selected process listener;
- shell adapters enforce view/attach/send separation;
- native-auth policy selects the expected reason and platform mechanism;
- cleanup is idempotent after partial materialization.

### Integration tests

- native URI and localhost URL start the same dormant runtime and open the same
  clean local route;
- a copied link and its QR rendering resolve to the same Bowman request id and
  cannot be redeemed twice;
- a phone QR uses a registered LAN/Charter origin, never its own localhost;
- a Markdown grant can be redeemed once, read until timeout, and then returns
  gone;
- a service grant reaches only the selected listener and path;
- a shell view grant cannot send, while a send grant expires during an open
  socket and is closed;
- paired device without a grant cannot reach artifact, service, or shell
  routes;
- revoking a device closes its capability sessions without affecting another
  device;
- Charter teardown occurs on revoke, expiry, crash recovery, and uninstall;
- current v1 URI and pairing tests keep passing during migration.

### Browser and accessibility tests

- keyboard-only pairing, share creation, revoke, and console switching;
- accessible names for every icon action and live-region announcements for
  expiry/disconnect;
- no content obscured at 390 by bottom navigation or software keyboard;
- reduced-motion behavior for countdown/status changes;
- contrast and focus visibility meet WCAG AA;
- rendered verification at 390, 1440, and 1728 after a visual direction is
  selected.

### Packaging and build tests

- install then uninstall restores a sandboxed machine snapshot;
- every native format registers and removes `district://`;
- system scope invokes the injected Bowman privilege seam;
- cold and warm builds are timed; warm build has zero unchanged pack upload and
  zero repeated dependency download;
- all ten projects have expected `build/bin` installer/frozen/pyz cells and
  verifying `build/lib` snapshots.

## Acceptance criteria

1. With District stopped, opening a valid native Bowman URI or local Bowman URL
   starts or reuses the local FastAPI runtime and completes the same intended
   flow.
2. A user can share one Markdown file, one discovered service, or one shell
   right with a named recipient and visible timeout.
3. A recipient cannot access any sibling file, port, session, right, or host.
4. Expiry and Revoke close access and any Charter exposure within one cleanup
   cycle.
5. Pairing never implies shell/file/service rights not explicitly granted.
6. Sensitive actions use native OS authentication; District never handles the
   user's OS password.
7. The mobile app exposes Home, Sessions, Shares, and Devices without overlap
   or hidden primary workflows.
8. Installation is self-contained; uninstall removes all recorded integration
   points and clearly handles retained user data.
9. All tools and plugins build from grouped guest payloads and collect reusable
   partition pieces for future warm runs.
10. Ruff, BasedPyright, repository structural gates, unit/integration/browser
    tests, and the native build matrix are clean before release.
11. QR, copied URL, localhost URL, LAN/Charter URL, and native URI are
    auditable presentations of one Bowman request rather than separate trust
    mechanisms.

## Trade-offs

- **On-demand process lifecycle:** lower idle footprint and a clearer app
  boundary; costs coordinator and recovery complexity; affects District
  maintainers; fits the local serverless goal.
- **Capability registry instead of arbitrary execution:** supports broad
  extension safely; costs manifest/adapter work for each new resource; affects
  plugin authors; fits “URIs can do everything” without creating an ambient
  remote-control backdoor.
- **Pairing separate from grants:** makes trust understandable and revocable;
  adds one review step for sensitive shares; affects frequent collaborators;
  fits least privilege.
- **One FastAPI app:** avoids split state and duplicated auth; increases the
  importance of route and adapter isolation; affects backend maintainers; fits
  the existing implementation and local-app model.
- **Charter-only public ingress:** centralizes exposure cleanup and policy;
  requires Charter for off-LAN use; affects remote users; fits the existing
  tool ownership boundary.

## Explicitly deferred

- Cross-host federation and cloud account sync.
- Long-lived organization policy distribution.
- Multi-recipient group grants beyond multiple separately auditable grants.
- General TCP/UDP forwarding; v1 service sharing is bounded HTTP/WebSocket.
- Building the selected visual direction; Product Design selection precedes
  frontend implementation.
