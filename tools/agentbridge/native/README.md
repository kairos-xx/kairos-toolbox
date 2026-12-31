# AgentBridge native review

macOS review of one message before it could be sent. **It works with synthetic
data only.** It is not an authorization system: it opens no Touch ID prompt,
reads no mailbox, contacts no agent and sends nothing.

The [readiness report](../../../docs/tools/agentbridge/DOCS_READINESS.md) explains
why no Claude Code to Dot channel exists and what a real one would need.

## What the owner sees

Connection status, sender, recipient, scope, expiry and the exact message, then
**Decline** and **Authorize with Touch ID**.

- Authorize is on only when the channel, both identities, the scope, the expiry, the message and Touch ID all pass. Otherwise the reason is shown next to it.
- Decline is on while a request is pending, because refusing needs no channel.
- A verified channel is always labelled synthetic. Only fixtures can create one, because its initializer is not public.
- Hidden and text-reversing characters in the message or in names appear as codes such as `⟦U+202E⟧`.
- After authorizing, the window says that delivery isn't confirmed.

## Keyboard

| Key | Action |
| --- | --- |
| Tab, Shift-Tab | Move between the message, Decline and Authorize. This works even when "Keyboard navigation" is off in System Settings |
| Esc | Decline |
| Command-Return | Authorize, when it is on. Return alone does nothing |

## Use

Requires macOS 14 or later and a Swift 6 toolchain. There are no package dependencies.

```sh
swift test                      # all tests
swift run ReviewPreview         # interactive preview
swift run ReviewPreview --render ./renders   # one PNG per state, light and dark
./scripts/build-preview.sh      # local app in .dist, not installed
```

A host creates `ReviewViewController(request:)` and receives a `ReviewDecision`
in `onDecision`. The decision is an intent for the exact request that was on
screen. A real host would have to authenticate the owner, check the request again
and record the result. None of that exists here.

## Limits

- The interface is in English only.
- VoiceOver itself was not run. Tests read the accessibility tree that AppKit provides.
- Zero-width joiners used by some languages also appear as codes.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`Package.swift`](Package.swift) — Provide Package swift content.

### Subdirectories

- [`Sources/`](Sources/README.md) — Swift targets of the review package.
- [`Tests/`](Tests/README.md) — Swift tests of the review package.
- [`scripts/`](scripts/README.md) — Explicit local build helpers. Nothing is installed or launched.

<!-- exactus:inventory:end -->
