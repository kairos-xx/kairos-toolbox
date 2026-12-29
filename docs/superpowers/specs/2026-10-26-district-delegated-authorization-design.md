# District delegated authorization and remote observer design

**Status:** normative target specification with an incremental implementation
in progress  
**Date:** 2026-10-26  
**Applies to:** District CLI, District Lite, browser console, public URLs,
custom `district://` URIs, local/LAN/public transports, and future relays  
**Security model:** OAuth-style delegated authorization with host-selected,
optional step-up authentication

## 1. Purpose

District needs one coherent way to share one or more District shells with a
person, agent, browser, sandbox, VM, container, or remote machine. The same
model must support:

- a browser opening a short public URL;
- full District opening a `district://` URI;
- District Lite connecting from `curl`, a release archive, or a minimal host;
- an agent receiving read-only access to a designated sandbox;
- a named observer returning later without presenting the invitation again;
- optional six-digit owner approval when host policy requires it;
- immediate owner-side audit and revocation;
- single-use and reusable invitations;
- one or many District IDs;
- a minimal web console or selected full dashboard surfaces;
- tunnel permissions that remain narrower than the host user's permissions.

This document separates four concepts that must not be conflated:

1. **Invitation:** opaque lookup key for observer, tunnel, District, expiry,
   reuse, and presentation metadata.
2. **Handshake:** the first connection where the host resolves the invitation,
   observes connection facts, evaluates current global policy, and decides how
   authorization may proceed.
3. **Authentication/consent:** any proof the host policy requires during that
   handshake, including no additional proof, same-network proof, passkey, or a
   six-digit owner-confirmed challenge.
4. **Authorization grant:** revocable server-side record represented to a
   receiver by a cookie or bearer credential.

An invitation is not an authorization grant and does not state whether a
second factor is needed.

## 2. Governing invariants

The implementation MUST satisfy all of these invariants.

1. The invitation ID is opaque, high entropy, and contains no observer name,
   authentication decision, or raw network secret.
2. The invitation resolves to metadata stored on the host.
3. The host evaluates authorization policy during the first handshake using
   its current configuration. Old invitation material cannot weaken a newer
   host policy.
4. A six-digit factor is optional. It runs only when effective host policy
   requires step-up approval.
5. Every non-owner observer receives a server-side authorization record.
6. Every request made with an observer cookie or bearer token revalidates that
   record for revocation, expiry, target District, and scope.
7. Cookies and bearer tokens are stored only as cryptographic digests.
8. Closing a browser, shell, or receiver does not revoke a reusable grant.
9. Revocation takes effect on the next request or connection attempt.
10. A reusable invitation creates a distinct observer instance per successful
    redemption (`name_01`, `name_02`, and so on).
11. A single-use invitation cannot be redeemed twice, but its issued grant can
    be reused until the grant expires or is revoked.
12. Observer identity and fingerprints are audit facts, not authentication
    proofs by themselves.
13. The default remote scope is least privilege: no sudo/elevation, devices,
    arbitrary network, arbitrary executable, SSH, FTP, SCP, or SFTP.
14. Web presentation scopes and tunnel execution scopes are independent.
15. Full dashboard access is explicit; a lite, single-District web surface is
    the default.
16. All policy and protocol contracts are platform-neutral. Platform adapters
    may differ, but they cannot weaken semantics.

## 3. Conceptual OAuth mapping

District is not required to implement an external OAuth provider or OAuth wire
protocol. It adopts the security boundaries and vocabulary because they make
the system understandable and auditable.

| District concept | OAuth-style role |
| --- | --- |
| Host running District | resource server and authorization server |
| Owner of the host | resource owner |
| Observer/agent/browser | client |
| Invitation | authorization request reference |
| Invitation policy | requested scopes and target resources |
| First handshake | authorization request evaluation |
| Six-digit dialog | optional step-up proof and owner consent |
| Browser cookie | browser access-token credential |
| Remote bearer token | native/lite access-token credential |
| Server grant row | authoritative access-token record |
| Reusable receiver state | client-side credential persistence |
| Revoke action | token revocation |

District MUST NOT call an invitation an access token in code, API output, or
UI. An invitation can be rejected, challenged, redeemed, expired, or revoked
before it creates any grant.

## 4. Invitation data model

### 4.1 Public representation

Public URLs and URIs carry only the opaque invitation ID and routing material
needed to reach the host.

```text
https://public.example/district/invitation/v1/<INVITATION_ID>
district://invitation/v1/<INVITATION_ID>?host=<DLH1_DESCRIPTOR>
```

The short URL MUST preserve the invitation path after redirect. The QR code
encodes the public HTTPS URL, not the custom URI, so a stock phone camera can
open it. Once paired, the browser stores the resulting grant credential in a
secure cookie.

### 4.2 Host-side invitation record

```json
{
  "id": "opaque-high-entropy-id",
  "command": "view",
  "districts": ["45a264"],
  "observer": {
    "name": "chatgpt_morning",
    "kind": "agent"
  },
  "tunnel": {
    "access": "observe",
    "folders": ["/absolute/sandbox"],
    "writeFiles": false,
    "shellInput": false,
    "executeCommands": false,
    "networkAccess": false,
    "elevation": false,
    "deviceAccess": false
  },
  "web": {
    "mode": "lite",
    "districts": ["45a264"],
    "surfaces": ["shell", "history", "metrics"]
  },
  "expiresAt": "2026-10-26T12:00:00+00:00",
  "singleUse": true,
  "revoked": false,
  "useCount": 0
}
```

The public invitation representation MUST NOT include `observer`, permissions,
factor requirements, or private host topology. A management API may return the
record to the authenticated owner.

### 4.3 Single-use and reusable invitations

- `singleUse: true` is the default.
- First successful grant issuance spends a single-use invitation.
- A failed or pending handshake does not spend it.
- `singleUse: false` permits multiple successful redemptions until expiry or
  revocation.
- Each successful reusable redemption receives a stable audit instance name:
  `chatgpt_morning_01`, `chatgpt_morning_02`, etc.
- Reusing a client grant is not another invitation redemption.

## 5. Global authorization policy

The host owns authentication requirements. Invitations never choose them.

Default file:

```text
~/.district/authorization.json
```

Minimum initial schema:

```json
{
  "require_second_factor_for": [
    "full_disk",
    "write_files",
    "shell_input",
    "execute_commands",
    "network_access",
    "elevation",
    "device_access"
  ]
}
```

Supported risk labels:

- `full_disk`: `/` or a Windows drive root is in the requested folder set;
- `write_files`: remote file mutation is requested;
- `shell_input`: input into a live shell is requested;
- `execute_commands`: starting a new operation is requested;
- `network_access`: arbitrary outbound networking is requested;
- `elevation`: sudo, administrator, root, or equivalent is requested;
- `device_access`: device nodes or host hardware are requested.

The evaluator MAY later include connection facts, observer kind, time, host
presence, previously trusted device, passkey availability, or organization
policy. Such extensions MUST remain deterministic and auditable.

The handshake response SHOULD report the decision that was made:

```json
{
  "authorization": {
    "secondFactor": "none"
  }
}
```

or:

```json
{
  "pending": true,
  "requestId": "opaque-request-id",
  "code": "123456",
  "authorization": {
    "secondFactor": "code"
  }
}
```

This response describes the handshake decision. It does not mutate the
invitation metadata.

## 6. First-handshake state machine

```text
PRESENT INVITATION
        |
        v
resolve invitation ---- invalid/expired/revoked ---> DENIED
        |
        v
collect bounded connection facts
        |
        v
evaluate current host policy
        |
        +---- no step-up required ------------------+
        |                                           |
        +---- six-digit approval required ---> PENDING
                                                   |
                                  owner denies/timeout ---> DENIED
                                                   |
                                  owner approves ---------+
                                                         |
                                                         v
                                              issue observer grant
                                                         |
                                                         v
                                                     AUTHORIZED
```

### 6.1 Six-digit step-up

When required:

1. The receiver gets a random six-digit code and opaque request ID.
2. The host opens the native PySide approval dialog.
3. The owner enters the receiver's code.
4. The host validates code syntax, request binding, target District, expiry,
   and one-time use.
5. The receiver polls with the request ID.
6. Approval consumes the pending challenge and continues grant issuance.

The code MAY also arrive through a future opt-in SMS or notification adapter.
Every adapter uses the same typed local approval API. No public HTTP endpoint
may submit owner approval. The UI input MUST allow paste and use the platform's
one-time-code semantics where available.

The approval dialog MUST show, before approval:

- observer name and kind;
- target District IDs;
- requested folder roots;
- web surfaces;
- write, execute, network, device, and elevation capabilities;
- expiry and single/reusable status;
- the consequence of approval.

The primary action says **Approve observer**, not **Continue**. The secondary
action says **Deny**. Denial is final for that pending request and does not
silently re-open a new dialog.

## 7. Observer authorization grant

Every non-owner observer, including browser sessions, receives a server-side
grant.

```json
{
  "id": "owner-visible-authorization-id",
  "credentialDigest": "sha256(...)",
  "districts": ["45a264"],
  "observer": "chatgpt_morning_01",
  "kind": "agent",
  "invitationId": "opaque-invitation-id",
  "issuedAt": "2026-10-26T11:00:00+00:00",
  "expiresAt": "2026-10-26T12:00:00+00:00",
  "scopes": {
    "tunnel": {},
    "web": {}
  },
  "fingerprint": {},
  "revoked": false
}
```

The clear credential is returned once and stored by the receiver:

- browser: `HttpOnly`, `Secure` when HTTPS, `SameSite=Lax` cookie;
- full/lite receiver: mode-0600 local state file or equivalent OS-private
  storage;
- future system credential store: optional adapter, same grant semantics.

The server MUST hash the credential before persistence. Listing grants never
returns clear credentials.

### 7.1 Request validation

Every observer request validates:

1. credential digest exists;
2. grant is not revoked;
3. grant has not expired;
4. invitation is still acceptable under revocation semantics;
5. target District belongs to the grant;
6. requested surface or operation belongs to the grant;
7. filesystem target remains inside an allowed canonical root;
8. origin/CSRF rules pass for browser cookies.

Self-contained signed cookies are insufficient because they cannot provide
immediate per-observer revocation. A signed legacy viewer cookie may be
accepted during migration, but every newly paired observer must receive and
use a server-revalidated grant cookie.

## 8. Audit and fingerprinting

Each successful or denied handshake records an audit event. Each issued grant
links to the handshake and invitation use.

Collect only passive, bounded, non-privileged facts:

- direct peer address;
- transport (`http` or `https`);
- user agent;
- accepted language;
- browser client hints already sent by the client;
- proxy-chain headers, explicitly marked untrusted;
- receiver platform/architecture reported by District Lite/full District;
- stable local receiver installation identifier, when available;
- timestamp, invitation, District IDs, policy decision, and outcome.

Do not collect canvas, audio, font, battery, hardware sensor, or other covert
browser fingerprints. Never store authorization headers, bearer tokens,
cookies, six-digit codes, or their plaintext derivatives.

Audit events MUST distinguish:

- invitation presented;
- policy evaluated;
- step-up requested;
- approved, denied, timed out, or malformed;
- grant issued;
- grant used;
- scope refused;
- grant revoked or expired.

## 9. Web authorization surfaces

Web access is separately scoped from tunnel access.

### 9.1 Lite web mode

Lite is the default. It is designed for phones, external observers, and
single-purpose agents.

Default surfaces:

- one or more explicitly listed District shells;
- read-only ANSI-preserving history;
- metrics for those Districts;
- connection status and grant expiry;
- no host overview dashboard;
- no unrelated District list;
- no global process, command, event, or filesystem discovery;
- no authorization-management controls.

The lite page MUST never fetch full-dashboard payloads and hide them with CSS.
The backend must filter data before serialization.

### 9.2 Full web mode

Full mode is an explicit scope. It may add:

- the overview dashboard;
- District Activity views;
- authorized multi-District navigation;
- selected aggregate metrics.

Even full mode is limited to the grant's District allowlist unless the owner
explicitly grants an all-current-and-future-District scope. That broad scope
must be visually and structurally distinct from a list of current IDs.

### 9.3 Multiple Districts

An authorization can name several District IDs. All REST, WebSocket, history,
metrics, transcript, observer, and terminal routes must apply the same
allowlist. The browser must not infer authorization from whichever tab opened
first.

Recommended scope:

```json
{
  "web": {
    "mode": "lite",
    "districts": ["45a264", "eab60d"],
    "surfaces": ["shell", "history", "metrics"]
  }
}
```

## 10. Tunnel execution model

The first portable tunnel is a request broker, not an unrestricted SSH
session. It accepts structured operations and enforces policy before touching
the host.

Baseline read operations:

- `pwd`;
- `ls [relative-or-allowed-absolute-path]`;
- `cat <path>`;
- `stat <path>`.

The broker MUST NOT invoke a system shell for these operations. It must use
platform-neutral filesystem APIs, canonicalize targets, prevent root escape,
bound output, and return structured status/stdout/stderr.

Write, process, network, device, and elevation capabilities require dedicated
brokers or a proven OS sandbox. A boolean in a grant is not by itself adequate
containment. Until enforcement exists, unsupported broad capabilities fail
closed.

## 11. CLI and receiver contracts

### 11.1 Create invitation

```bash
district --invite 45a264 \
  --name chatgpt_morning \
  --kind agent \
  --for 1h \
  --access observe \
  --folder /absolute/sandbox \
  --web-mode lite \
  --share-district eab60d
```

Relevant options:

```text
--multiple
--short
--web-mode lite|full
--share-district ID           repeatable
--folder PATH                 repeatable
--write-files
--shell-input
--execute-commands
--network
--devices
--elevation
--json
```

There is deliberately no `--second-factor` invitation option.

### 11.2 First native/lite connection

```bash
district 45a264 --host <DLH1_DESCRIPTOR> --connect
```

This resolves the invitation from the descriptor, performs the handshake,
persists the resulting grant, and exits without opening a shell.

```bash
district 45a264 --host <DLH1_DESCRIPTOR>
```

This performs the same handshake and opens the allowed remote prompt.

### 11.3 Returning connection

```bash
district 45a264 ls
district 45a264 cat README.md
district 45a264
```

The receiver reuses its saved grant. It does not need the invitation again.
Expiry or revocation produces a clear authorization error and never silently
falls back to local execution against the wrong District.

## 12. HTTP API

### 12.1 Handshake

```http
POST /api/invitations/{invitation_id}/redeem
Content-Type: application/json

{}
```

Direct authorization returns `200` with grant metadata. Step-up returns `200`
with `pending`, request ID, code, and the host policy decision. Polling:

```http
POST /api/invitations/{invitation_id}/redeem
Content-Type: application/json

{"requestId":"..."}
```

Pending remains `202`; approval returns `200`; invalid, expired, spent, or
revoked invitations return a stable 4xx error.

### 12.2 Tunnel operation

```http
POST /api/tunnel/v1/{district_id}/command
Authorization: Bearer <grant>
Content-Type: application/json

{"arguments":["ls"],"cwd":"/allowed/root"}
```

### 12.3 Authorization management

Owner-only endpoints:

```http
GET  /api/authorizations
POST /api/authorizations/{authorization_id}/revoke
GET  /api/authorizations/{authorization_id}/events
```

The list response contains observer, kind, District IDs, scopes, fingerprint
summary, issued/last-used/expiry timestamps, status, and invitation reference.
It never contains the credential.

Future updates MAY use:

```http
PATCH /api/authorizations/{authorization_id}
```

Scope expansion must require a fresh handshake and policy evaluation. Scope
reduction may apply immediately.

## 13. Authorization management UX

The owner view is a security-management surface, not a decorative dashboard.
Its scan order is:

1. title and plain-language current state;
2. active observer count and urgent pending approvals;
3. authorization records;
4. selected record details and audit events;
5. revoke action.

Each row shows:

- observer name and type;
- active, expired, or revoked status in text and color;
- authorized Districts;
- lite/full web mode;
- highest-risk tunnel capabilities;
- expiry and last use;
- fingerprint summary.

Revocation is one owner action plus a consequence-specific confirmation:

> Revoke `chatgpt_morning_01`? Its browser and District clients will lose
> access on their next request. Existing command results are not deleted.

Buttons must say **Revoke access** and **Keep access**. Icon-only controls need
accessible names. Keyboard focus remains visible. Status cannot be conveyed by
color alone.

The six-digit dialog asks for one thing at the moment the reason is visible.
It must not bundle unrelated OS permissions. Access requests for files,
network, devices, or elevation appear as separate, explicit scope rows.

## 14. Cross-platform requirements

Host and observer combinations include macOS, Windows, Linux, containers, and
VMs on supported architectures.

- Use URL-safe, versioned descriptors and UTF-8 JSON.
- Do not encode POSIX-only command strings as the protocol.
- Normalize Windows drive roots and POSIX roots without treating one as the
  other.
- Store secrets with user-only permissions or the closest OS equivalent.
- Use PySide for the shared native approval dialog when available.
- Headless hosts expose a local approval API/CLI without opening a public
  approval endpoint.
- District Lite remains standard-library-only and distributed as a signed or
  checksummed release artifact.
- Public transport is HTTPS. Plain HTTP is limited to explicit local/LAN use.
- A stable DDNS hostname is preferred for long-lived browser credentials and
  passkeys; temporary tunnel hostnames are valid for short-lived grants.

## 15. Threat model and required defenses

### Stolen invitation

Risk: an unintended receiver presents the invitation before the intended one.

Defenses: high entropy, short expiry, single-use default, optional host policy
step-up, owner-visible observer metadata, audit, and immediate revocation.

### Stolen browser cookie or bearer token

Risk: replay until expiry.

Defenses: HTTPS, secure storage, digest-only server persistence, narrow scopes,
short lifetimes, server-side revocation, origin/CSRF checks for cookies, and
passive fingerprint change alerts. Fingerprint mismatch should trigger policy,
not silently become an absolute identity proof.

### Path traversal and symlink escape

Risk: an allowed operation reaches files outside the root.

Defenses: canonical target resolution at operation time, allowed-root ancestry
checks after resolution, bounded arguments, and platform-specific symlink and
reparse-point tests.

### Confused District identity

Risk: a receiver command operates locally or on the wrong remote District.

Defenses: grant-bound District IDs, explicit remote state, no silent local
fallback, target ID in every request, and target ID in audit output.

### Dashboard data leakage

Risk: the frontend hides unauthorized data that the API already returned.

Defenses: server-side filtering for REST and WebSocket payloads, separate lite
payloads, scope checks on every endpoint, and tests with multiple live Districts.

### Revoked invitation but live grant

The product must choose and document one semantic:

- **coupled revocation (recommended default):** revoking the invitation also
  revokes grants derived from it;
- **decoupled grants:** invitation revocation prevents new grants only.

The initial implementation should use coupled revocation because it matches
owner expectations and minimizes orphaned access.

## 16. Persistence and database requirements

Required logical tables:

- `uri_capabilities` or equivalent invitation registry;
- `remote_grants` for native/lite bearer grants;
- `observer_authorizations` for web and unified observer grants;
- `receiver_audit` for bounded fingerprint facts;
- `authorization_events` for decisions and lifecycle events;
- `remote_pairing` for short-lived pending challenges.

Database migrations must be idempotent. Sensitive values are never logged.
Expired pending challenges and grants are pruned. Audit retention follows the
privacy policy but must not outlive the configured maximum without disclosure.

## 17. Migration plan

1. Keep existing signed owner cookies valid.
2. When an existing viewer returns, exchange the valid legacy viewer cookie
   for a server-side observer authorization and new cookie.
3. All new invitation and pairing flows issue managed grants immediately.
4. Once the migration window ends, reject legacy viewer cookies that lack a
   managed grant.
5. Preserve existing invitation IDs and policy rows; add web scopes with a
   conservative lite default.
6. Do not reinterpret an old invitation as full dashboard access.

## 18. Required tests

### Unit tests

- invitation contains target/observer/tunnel/web metadata and no factor field;
- policy chooses `none` for low-risk scopes;
- policy chooses `code` for every configured risk;
- malformed/unknown global policy fails closed;
- reusable invitation instance numbering is monotonic;
- single-use invitation is spent only after successful grant issuance;
- credentials are stored as digests;
- revoked/expired grants fail validation;
- full-disk detection covers `/`, `C:\\`, and `C:/`;
- folder canonicalization blocks traversal and symlink/reparse escape;
- observer fingerprint excludes credentials and approval codes.

### API tests

- direct handshake returns a grant without a challenge when policy permits;
- step-up handshake remains pending until matching owner approval;
- wrong, expired, replayed, and cross-session codes fail;
- revocation invalidates the next browser and bearer request;
- owner can list grants but never retrieve credentials;
- observer cannot list or revoke authorizations;
- tunnel operations enforce command and folder scopes;
- invitation revocation applies coupled grant revocation.

### Browser tests

- public invitation without step-up creates a managed cookie and opens lite
  console;
- policy-required step-up cannot be bypassed from the same LAN;
- code input supports paste and keyboard submission;
- lite mode never requests dashboard/global payloads;
- multi-District lite mode shows only allowed IDs;
- history preserves ANSI formatting;
- expired/revoked access shows a clear reauthorization state;
- authorization management supports keyboard and screen readers;
- revoke confirmation names the observer and consequence.

### Cross-platform tests

- macOS, Linux, and Windows host/receiver matrix;
- x86_64 and arm64 where runners exist;
- full District and District Lite interoperability;
- browser cookie and bearer grant parity;
- IPv4, IPv6, DNS, DDNS, and explicit ports;
- QEMU/UTM guests without guest additions after the guest-side bootstrap;
- Docker/container host with an explicitly mounted allowed root.

### Security tests

- CSRF and cross-origin browser requests;
- bearer leakage in logs/errors;
- brute-force rate limits for six-digit challenges;
- concurrent redemption race for single-use invitations;
- concurrent reusable numbering;
- token database theft does not reveal clear credentials;
- malicious DLH1 descriptor decompression and size limits;
- stale global policy cannot be cached across a new handshake.

## 19. Acceptance criteria

This feature is complete only when all are true:

1. One invitation can connect browser, full District, and District Lite.
2. Invitation metadata contains observer, tunnel, District, expiry, reuse, and
   web scope information, but no second-factor decision.
3. The first handshake evaluates current host policy.
4. Both direct and six-digit flows are tested.
5. Every observer has a manageable server-side grant.
6. Owner listing and immediate revocation work.
7. Browser cookies are revalidated server-side.
8. Lite mode does not receive dashboard/global data.
9. Multi-District scope is enforced consistently by HTTP and WebSocket paths.
10. Tunnel filesystem and operation restrictions are enforced without relying
    on UI hiding.
11. Public QR, short URL, custom URI, and curl bootstrap resolve to the same
    invitation handshake.
12. Cross-platform release artifacts and end-to-end tests pass.
13. Ruff, BasedPyright, repository AST checks, Python tests, JavaScript tests,
    browser accessibility tests, and security tests are clean.
14. Rendered UI evidence is reviewed at mobile and desktop widths before the
    authorization screens are called complete.

## 20. Current implementation boundary

The repository already contains incremental pieces of this design, including
invitation metadata, remote grants, six-digit pairing, receiver audit,
District Lite connection state, and initial observer authorization storage.
Those pieces are not evidence that the complete specification is finished.
In particular, complete route-by-route web scope enforcement, WebSocket
filtering, unified authorization events, migration of legacy viewer cookies,
and the rendered management UI require focused implementation and validation.

This distinction is intentional: the document is the target contract; source,
tests, and rendered evidence determine actual readiness.
