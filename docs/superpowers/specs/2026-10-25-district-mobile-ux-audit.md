# District mobile and local-app UX audit

Date: 2026-10-25  
Status: Current-state audit; redesign required  
Viewport evidence: desktop 1440 wide and mobile 390 × 844  
Surfaces reviewed: overview, sessions, session detail, console, console picker,
unpaired state, pairing entry

## Summary

District has a credible technical control plane and a usable terminal
foundation, but the primary web UI still behaves like a diagnostic dashboard
shrunk onto a phone. The mobile experience does not yet explain the local app
ecosystem, device trust, or Bowman sharing model. Primary workflows are split
across routes and JavaScript modules that the navigation does not expose.

This is a redesign, not a styling pass. The frontend should be selected from
three visual directions before source changes begin.

## What already works

- Dark, tool-appropriate visual foundation with a restrained blue accent.
- Sessions carry useful attribution, resource, process, and reconnectability
  data.
- The full-screen console and its session picker already behave more like a
  mobile product than the dashboard.
- Pairing has strong technical primitives: one-use tokens, LAN proof, handoff,
  same-origin checks, and a paired-session cookie. The redesign unifies the
  QR, copied URL, localhost URL, and native URI as presentations of one Bowman
  link.
- URI create/redeem/revoke APIs and frontend modules exist.
- The current token vocabulary can evolve without replacing District's brand.

## Critical findings

### 1. The overview has no primary question

Eight equal metric cards precede the active work. Every number asks for the
same attention, so the screen does not answer “What needs me now?” or “Where
can I resume?” On mobile those cards consume most of the first viewport.

**Required change:** one P0 area for active/failed work, a compact host status
strip, and secondary diagnostics behind disclosure.

### 2. Mobile is a compressed desktop layout

The Sessions view repeats the overview metrics before its list. Search and
three selectors consume a large block, only a few sessions fit, and fixed
bottom navigation overlaps lower content.

**Required change:** prioritize the session list, move filters into a bottom
sheet, preserve content safe-area, and make one row action obvious.

### 3. Session detail starts with the host, not the selected session

The mobile detail screen hides or de-emphasizes its title, repeats global
metrics, and pushes execution controls below the fold. The user's selected
object lacks a clear identity block.

**Required change:** session identity, state, current task, workspace, and
Attach/Share actions must lead. Host facts are secondary.

### 4. Pairing is technically secure but visually untrusted

An unpaired browser receives a nearly unstyled white page with a heading and a
CLI instruction. It does not explain which computer is asking, why pairing is
needed, how long access lasts, what the device will receive, or how to revoke
it.

**Required change:** a branded state machine for scanning, host verification,
requested baseline scope, approval, success, expiry, and recovery.

### 5. URI capabilities are not part of the product model

The primary navigation exposes Overview, Sessions, Activity, Commands, and
Console. `uris.js`, `palette.js`, and `host.js` exist, but the app does not make
Shares or Devices first-class. A user cannot build a mental model of grants,
recipients, countdowns, or revocation.

**Required change:** promote Shares and Devices to primary nouns. Commands and
activity become contextual or secondary.

### 6. Console controls lack context

The console is the strongest mobile surface, especially its bottom-sheet
session picker, but icon-only controls and sparse empty state make the host,
session, permission level, and connection consequences unclear.

**Required change:** label critical controls, show host/session/grant context,
and distinguish view-only, attached, and input-enabled modes.

## Proposed information architecture

```text
District
├── Home
│   ├── Host status
│   ├── Needs attention
│   └── Resume session
├── Sessions
│   ├── Session list
│   ├── Session detail
│   ├── Console mode
│   └── Share resource
├── Shares
│   ├── Active grants
│   ├── Create grant
│   └── Grant detail / revoke
└── Devices
    ├── Pair device
    ├── Trusted devices
    └── Device detail / revoke
```

Activity is a history view reachable from Home and relevant objects. Commands
are a palette and contextual actions, not a navigation destination. Console is
a focused mode reached from a session.

## Screen priorities

### Home

1. P0: active or failed work that requires attention.
2. P1: resume last/current session.
3. P2: compact host status and recent events.
4. Secondary: full diagnostics.

### Sessions

1. P0: find and select a session.
2. P1: attach or inspect current work.
3. P2: share file, service, or shell rights.
4. Secondary: resource/process diagnostics and filters.

### Shares

1. P0: active grants with countdown and revoke.
2. P1: create a new bounded share.
3. P2: recipient use and recent expiry.
4. Secondary: failed/expired history.

### Devices

1. P0: which devices currently have trust.
2. P1: pair or revoke.
3. P2: baseline scopes, sessions, and last use.
4. Secondary: trust/audit history.

Pairing entry may be scanned, copied, or opened natively. These are not
different flows in the interface: they share one Bowman request identity,
expiry, requested scope, approval screen, and result.

## Interaction rules

- Use bottom sheets for mobile filters, session selection, share creation, and
  low-risk contextual actions.
- Use full screens for pair review, grant review, destructive confirmation,
  and native-auth handoff.
- Show exact outcomes in button labels: “Share for 10 minutes”, “Revoke
  access”, “Attach with input”, not “Continue” or icon-only actions.
- Keep a visible escape and never trap the user in a disconnected console.
- Let people withdraw access from the same screen that created it.
- Pairing success must link directly to Sessions; grant success must link to
  the live Grant detail.
- Never use color alone for session, connection, expiry, or danger state.
- The software keyboard, safe-area, and bottom navigation must not cover the
  input, list tail, countdown, or confirmation controls.

## Copy model

Prefer user language:

| Internal term | Product copy |
|---|---|
| URI ticket | Share link |
| capability | Access, with a precise right such as “View shell” |
| redeem | Open link |
| subject/audience | Shared by / Shared with |
| TTL | Available for |
| exposure backend | Remote connection |
| destructive command | Action that changes or removes something |

Technical details remain available in an advanced disclosure and audit log.

## Visual foundation to retain

- District's near-black base and existing blue accent.
- Inter/system sans for product UI and SFMono/system monospace for terminal,
  ids, ports, and commands.
- Flat grouped surfaces, light row dividers, restrained borders, minimal
  shadow.
- Existing terminal color behavior.

The redesign should not import an unrelated catalog aesthetic. It should
improve hierarchy, density, navigation, and trust communication within the
current product identity.

## Acceptance checks for the chosen direction

- A new user can identify the screen's purpose and primary action in 15
  seconds.
- At 390 × 844, the first viewport shows meaningful session or grant content,
  not a metric wall.
- No primary content is hidden behind bottom navigation or the keyboard.
- Pairing identifies the host, requested access, expiry, and revocation before
  approval.
- Grant creation exposes resource, recipient, rights, lifetime, and exact
  consequence before native authentication.
- A shell share visibly distinguishes View, Attach, and Send.
- Every active grant has a countdown and Revoke action.
- Desktop preserves operator density without turning every datum into a card.
- Keyboard and screen-reader flows work for every action.
- Screens pass rendered review at 390, 1440, and 1728 against the same build.
