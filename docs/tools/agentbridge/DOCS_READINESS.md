# AgentBridge: Claude Code to Dot readiness

Review date: 31 December 2026. Status: **not ready; no channel exists.**

There is no documented direct channel between a Claude Code session and an
OpenAI dot. Each vendor documents its own MCP mechanism. Joining them needs a
service that AgentBridge does not have, and neither vendor documents a way to
prove which exact session or dot is at the other end. Nothing was sent, enrolled
or activated during this review.

"Dot" means OpenAI Dots in ChatGPT. This review assumes a personal plan (Plus or Pro).

**Owner decision, 31 December 2026: no relay will be built.** OpenAI documents
custom MCP servers for Business and Enterprise/Edu. The pages reviewed do not
mention Plus or Pro, so the only documented way to connect an owner-run service
is not documented for a personal plan.

## What is implemented

| Part | Status | Evidence |
| --- | --- | --- |
| Mailbox, owner decision, revocation, receipts | Implemented | 53 offline tests pass |
| Claude and Codex wire adapters | Implemented | Synthetic streams only |
| Local Codex to local Codex | Demonstrated on 29 December 2026 | Two throwaway sessions on a local Ollama model, no hosted credentials, no network. The first trial failed its marker; the second passed in both directions |
| Hosted Claude or hosted Codex session | Not demonstrated | No evidence found |
| Claude Code to a dot | Not implemented | `Provider` accepts `claude`, `codex` and `fixture` only |
| Native review window | Implemented for synthetic data | 43 Swift tests pass; see [the package](../../../tools/agentbridge/native/README.md) |
| Real Touch ID, real authorization | Not implemented, by design | The package links no authentication, network or process interface |

Installing the skill adds instructions for an agent. It does not create a channel,
an enrollment or a capability.

## Official support

| Question | Claude Code | Dot |
| --- | --- | --- |
| Can an outside service put text into an open session? | Yes, with [channels](https://code.claude.com/docs/en/channels). Research preview | Yes, with [MCP Events](https://developers.openai.com/plugins/build/mcp-events), which names dots as a supported surface |
| Can it reply? | Yes, through a [reply tool](https://code.claude.com/docs/en/channels-reference) | Through a tool on the same MCP server. Not stated for dots specifically |
| Can the owner use their own server? | Only with `--dangerously-load-development-channels`; custom channels are not on the approved list | [Custom MCP servers](https://help.openai.com/en/articles/12584461-developer-mode-and-full-mcp-connectors-in-chatgpt-beta) are documented for Business and Enterprise/Edu on the web. The dots pages mention only supported apps |
| How is it reached? | A local MCP server started with the session | Public HTTPS, or a [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) |
| Who is authenticated? | The session that opted in to the channel. The server must check the sender | The connected ChatGPT account, not one dot or session |
| Is delivery confirmed? | No. Notifications are not acknowledged and can be dropped silently | The webhook response confirms transport only |

The documented ways to [message a dot](https://learn.chatgpt.com/docs/dots/channels)
are the ChatGPT apps, voice, Slack, email and Apple devices. They are for people. The email
route accepts tasks only from the owner's own address, so using it from an agent
would impersonate the owner. Claude Code's
[cross-session messaging](https://code.claude.com/docs/en/cross-session-messaging)
reaches other Claude Code sessions only.

A community project, [dots-bridge](https://github.com/uezo/dots-bridge), describes
a working MCP Events setup. It is unofficial and was not tested here.

### Missing capabilities

1. A vendor-documented channel between Claude Code and a dot.
2. Vendor-issued proof of the exact Claude session and the exact dot.
3. An approved, generally available path for a custom Claude Code channel.
4. A statement from OpenAI that dots can use a custom MCP server on a Plus or Pro account.

Items 1, 2 and 4 are the blockers. No local work in AgentBridge can supply them.

## Security requirements

| Requirement | Today | Needed before a real channel |
| --- | --- | --- |
| Verified identities | The owner types a native ID at enrollment. A receipt does not record who submitted the message | Record the sender on every request. Pair each side with a one-time code that the owner enters in that vendor's own interface. Show this as "paired by you", not as vendor verification |
| Owner consent | `decide()` takes a request ID and the owner capability. A process running as the same user could hold that capability | Bind each decision to one digest of request ID, sender, recipient, scope, message and expiry. Sign it with a Secure Enclave key that requires the current Touch ID enrollment, and verify the signature in the mailbox |
| Touch ID | Not used | Use it only to confirm the owner. It must not run until identities and channel are verified, and it never changes their status |
| Scope | Free text to one enrollment. No scope field | State the scope on the request. Expose one reply tool. Do not declare `claude/channel/permission`, which would let the other side answer tool prompts |
| Effect of text | Messages are treated as untrusted | Text-only transport does not make the effect text-only: both agents have tools. Keep the receiving session's own approvals on |
| Expiry | Only routine grants expire | Require a deadline on every message and check it again immediately before sending |
| Revocation | Blocks later claims and reads. It cannot stop a turn already accepted | Also remove the event subscription, the account connection and the pairing, then prove that a later message is refused |
| Receipts | States are stored, including `delivery-uncertain`. No sender, no decision record, not tamper-evident | Keep an append-only, hash-linked record of request, decision and outcome. Report delivery only after the recipient returns the request ID through its reply tool |
| Stored data | Plaintext, readable by the same user | Decide on retention and encryption before storing real messages |

## What can be tested locally

- Mailbox rules, revocation and receipts: `python -m pytest tests/tools/agentbridge`.
- Review window rules, keyboard, accessibility and appearance: `swift test` in `tools/agentbridge/native`.
- Every synthetic state: open the preview, or render it with `ReviewPreview --render DIRECTORY`.
- Local Codex to local Codex with an offline model. This says nothing about Claude or a dot.

## Validation

Run on 31 December 2026 on macOS 26.3.2, Apple silicon, Swift 6.3.3 and Python 3.13.9.

| Check | Status | Result |
| --- | --- | --- |
| `swift test` in `tools/agentbridge/native` | PASS | 43 tests. Line coverage is 80.9% to 100% per file; the preview app itself is not measured |
| `python -m pytest tests/tools/agentbridge` | PASS | 53 tests |
| Preview app | PASS | Builds, starts and stays open. It links no authentication framework directly |
| 13 states in light and dark | PASS | Rendered off screen and inspected |
| `exactus` 0.9.4: lint, coverage and tests, docs, keyword and type hints, README, performance | PASS | All six gates, twice in a row, on an isolated copy of exactly these AgentBridge files. The second run changed nothing. Exactus does not analyze Swift |
| `exactus` on the whole repository | NOT RUN | It rewrites source files, and the working copy had unrelated uncommitted changes |
| VoiceOver and the live window seen from another process | NOT RUN | Screen access was not granted |
| Better Design review | BLOCKED | The service needs a new sign-in |

## Owner decisions

Settled: "Dot" means OpenAI Dots on a personal plan, and no relay will be built.

Reconsider only if OpenAI documents custom MCP servers for dots on a personal plan, if
a plan that has them is used, or if a direct channel is documented.
These decisions would then be needed:

1. Whether AgentBridge may gain an MCP server that is reachable from outside the
   Mac. Today it deliberately has no network listener.
2. Whether a research-preview Claude Code flag is acceptable.
3. Whether owner pairing is enough, given that neither vendor proves the exact session.
4. Who reviews the security independently.

## When this can be called complete

All of these are needed: a supported mechanism on both sides; both sessions
paired by the owner; one synthetic message in each direction, individually
authorized with real Touch ID; the recipient's reply carrying the request ID; proof
that revoking stops the next message; and an independent security review.

A queued message, a rendered preview or a passing test is not evidence of delivery.

## Documentation differences found

- `tools/agentbridge/README.md` is titled 0.1.0a1, while `pyproject.toml` and the active installation are 0.1.0a2.
- `SKILL.md` reports 31 offline tests and no live provider session. The suite has 53 tests, and the README reports the local Codex trial.
- `tools/agentbridge/README.md` does not list `native/` yet. Existing AgentBridge files were left unchanged during this review.
- No SwiftUI preview of AgentBridge was found on this Mac. The reviewed preview is the AppKit package added with this report.
