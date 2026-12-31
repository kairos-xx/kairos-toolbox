# AgentBridge — 0.1.0a1

A small project-independent Python 3.13+ local message bridge.
It does not depend on District, Falcon, Control, startup hooks, a GUI,
a public listener, HTTP service, or shell executor.

## What works

- Explicit owner enrollment of an existing provider session ID, with distinct
  sender and adapter capabilities (the registry retains hashes, not plaintext
  capabilities). Enrollment metadata has no capability fields.
- A bounded, typed mailbox available in memory or across local processes: `awaiting-owner-approval`, `queued`,
  `running`, `awaiting-provider-owner-action`, `finished`, `failed`, `rejected`, `delivery-uncertain`.
- Exact per-message review and decision by the owner; sender cannot decide and
  adapter cannot send unreviewed content. A request identity is idempotent only
  for the same text and session, never another message.
- One active claim per enrollment; exact-once **attempt admission**, not a
  guarantee of provider delivery. The registry rechecks approval and active
  binding before writing; it does not retry an uncertain native write. Native
  event reading is checked against the live scoped grant before exposing bytes.
- Claude Code newline-delimited user prompt encoding and response projection;
  fixed resume argument specification matching the installed CLI.
- Codex app-server `thread/resume` request specification and `turn/start`
  encoding; correlated JSON-RPC acknowledgements, matching thread and turn
  notifications, text deltas and explicit terminal status. Other threads and
  turns do not supply a response.
- Both adapters exchange bytes via a **caller-owned, already initialized and
  independently authorized** stream pair. No provider is launched by this package.
- Tool and control approval requests produce only a generic owner-action notice.
  The bridge cannot respond to, authorize, forward inputs from, or execute them.

## Architecture and ownership

```text
human owner: enroll / review exact text / authorize transfer / revoke
                          |
agent or coordinator -> scoped Mailbox -> owner-attached provider stream
                         ^                   |
                         |-- typed receipts -|
```

A Claude sender can submit to an enrolled Codex session, and vice versa, using
the recipient's authorized sender capability issued by the human owner. Each
native session/adapter separately gets a different token. The local host owns
provider sessions, initialization, authentication, process permissions, CLI
launch/cancellation, blocking read deadlines and shutdown. It must not grant the
bridge tools, shared secrets, unrelated sessions or implicit privilege escalation.
A bridge message is untrusted text; approval to send it is not permission for
any tool or provider side effect.

The `Mailbox` is in memory; `PersistentMailbox` in
`tools.agentbridge.store` provides cross-process state on trusted POSIX local
storage. Initialize once via `PersistentMailbox.create(directory=..., owner=...)`
and reopen via `PersistentMailbox(directory=...)`. Its private directory and
files are checked for ownership and mode, filesystem links are rejected,
transactions are serialized using a bounded OS file lock, and persistence uses
atomic replacement and fsync. A delivery attempt is committed before the
native write; after ambiguous interruption the owner must reconcile, not
resend. The state contains private plaintext messages; it is not encryption,
and same-UID code is not an isolation boundary. The owner is responsible for
secure out-of-band distribution of role capabilities. There is no daemon or
automatic pruning.

Optional `RoutinePolicy` grants allow only the fixed nonpersonal status,
blocker or handoff prompts enumerated by `RoutineAction`. A named sender
role (owner's label for the enrolled sender token) and exact recipient,
category, finite deadline (at most one hour) and count (1–16) are bound by
the owner. Exact replays do not consume additional quota; expiry and
revocation are checked before emission. Free text requires review every time.
No grant authorizes provider actions or sharing personal information.

Limits: 64 enrollments and 1,024 requests; one text at most 16 KiB UTF-8,
one frame at most 64 KiB. No discovery, network, credentials, arbitrary RPC
method, command, or shell forwarding. Native session identity is opaque.
Provider initialization and native approval handling remain an explicitly
owner-managed responsibility.

## Provider contracts and current availability

| Provider | Verified local CLI | Transport and boundary |
| --- | --- | --- |
| Claude Code | `2.1.116`; `--resume`, `--input-format stream-json`, `--output-format stream-json`, `--replay-user-messages` visible in CLI help | `claude_arguments(...)` returns a fixed resume specification retaining default permission handling. Provider lifecycle is owner-supplied; live execution not tested. |
| Codex | ChatGPT Desktop bundled `codex-cli 0.180.0-alpha.5.1`; `app-server proxy --sock` available, not on normal PATH | Existing app-server may expose an owner-authorized local socket; never discover or connect by default. A host must negotiate `initialize` and `initialized`, resume the exact authorized thread with `codex_resume_frame(...)`, then attach an owned stream. Local JSON schemas generated offline for `TurnStartParams`, `TurnStartResponse`, `ThreadResumeParams`, `AgentMessageDeltaNotification`, and `TurnCompletedNotification` were inspected and match the implemented fields. No live desktop socket or session was accessed. |

Provider source references:

- [Claude Code CLI reference](https://code.claude.com/docs/en/cli-reference)
- [Official Anthropic SDK streaming input contract](https://github.com/anthropics/claude-agent-sdk-python/blob/main/src/claude_agent_sdk/query.py)
- [Official Anthropic SDK streaming example](https://github.com/anthropics/claude-agent-sdk-python/blob/main/examples/streaming_mode.py)
- [Codex app-server protocol](https://github.com/openai/codex/blob/main/codex-rs/app-server/README.md)
- [Codex app-server platform overview](https://developers.openai.com/blog/codex-as-a-platform)

## Local CLI

Run `agentbridge PRIVATE_MAILBOX OPERATION` from the dedicated installed
environment, or `python -m tools.agentbridge.cli PRIVATE_MAILBOX OPERATION`
from the Toolbox checkout. Only the explicit directory and fixed operation are allowed
on argv. Pass the JSON request via a private stdin pipe from your trusted local
host; **never paste capability tokens into terminal history or agent messages**.
Responses contain no capabilities. Supported operations and exact input keys:

| Operation | Input JSON keys |
| --- | --- |
| `send` | `capability, session, request, message` |
| `read` | `capability, session, request` |
| `routine` | `capability, session, request, grant` |
| `review` | `capability` (owner) |
| `approve` / `reject` | `capability, request` (owner) |
| `revoke` | `capability, session` (owner) |

A human owner enrolls recipients and issues routine grants using the
`PersistentMailbox` owner API in a trusted process. Native transport hosts
use the separate adapter capability with `claim`, `AttachedStream.send/read`
and `report`; no CLI operation launches a native process or forwards a native
permission response. For live sessions a trusted owner independently initializes
and attaches each provider stream, and distributes role capabilities privately.

## Owner-mediated relay host

The trusted local host can use the relay entry point without implementing
queue and response plumbing. It must already own the exact initialized
provider stream pair, enforce its own blocking read/write deadline, and
verify the provider's actual session identity out of band. Do not pass an
unverified process or socket handle. Example for the trusted host:

```python
from tools.agentbridge.relay import NativeBinding, Relay

# store, owner, session, adapter, reader and writer are supplied by the
# trusted owner host. They are never supplied by an agent-facing CLI.
relay = Relay(
    store=store, owner=owner,
    binding=NativeBinding(session=session, adapter=adapter,
                          reader=reader, writer=writer),
)
receipt = relay.advance(owner=owner)
```

One invocation claims at most one admitted message and handles at most
128 scoped events. It may return no receipt if no message was approved or
if the event batch is exhausted. A native owner-action notice pauses the
relay; the host must handle native approval through the original provider
and explicitly invoke `advance` again. The bridge never responds to a
native approval request. A terminal receipt is durable and readable by the
authorized CLI sender. EOF, oversized response, malformed framing or
ambiguous native write retires the relay, and the owner must reconcile the
native state before a new attachment; no retry is attempted.

The tests use independent, spawned local CLI client processes with private
synthetic mailbox state, passing both fake Claude and fake Codex protocol
frames through this relay and reading the durable results with a second
client process. No real session or external service is contacted.

## Offline example

The standalone `kairos-agentbridge` distribution declares no third-party
runtime dependencies. Use a reviewed, locally built wheel for isolated installation;
keep the bridge separate from provider and project environments. There is no daemon,
network listener or provider launcher. From the checkout or installed environment,
import `tools.agentbridge`. The following uses only a synthetic `StringIO`
fixture; it cannot contact a model or execute commands.

```python
from io import StringIO
from secrets import token_urlsafe
from tools.agentbridge import Mailbox, Provider, State
from tools.agentbridge.transport import AttachedStream, EventKind

owner = token_urlsafe(32)
mailbox = Mailbox(owner=owner)
session = mailbox.enroll(owner=owner, provider=Provider.CLAUDE,
                         native_id="fixture-session")
receipt = mailbox.submit(session_id=session.identifier,
                         sender=session.sender, request_id="sample-1",
                         message="Synthetic status inquiry")
# A human reviews the exact recipient and message in a production host.
mailbox.decide(owner=owner, request_id=receipt.request_id, approve=True)
dispatch = mailbox.claim(session_id=session.identifier, adapter=session.adapter)
if dispatch is not None:
    reader = StringIO('{"type":"result","session_id":"fixture-session",'
                      '"subtype":"success","is_error":false,'
                      '"result":"Fixture complete"}\n')
    writer = StringIO()
    transport = AttachedStream(session=dispatch.session, reader=reader,
                               writer=writer)
    transport.send(dispatch=dispatch, mailbox=mailbox, adapter=session.adapter)
    event = transport.read(mailbox=mailbox, adapter=session.adapter)
    if event.kind == EventKind.FINISHED:
        mailbox.report(session_id=session.identifier, adapter=session.adapter,
                       request_id=receipt.request_id, state=State.FINISHED,
                       text=event.text)
```

A native integration may stream safe text deltas into the authorized local
host. On provider `ASK` events it must present a native owner-action notice;
it must not invent or auto-post a decision. A terminal Codex notification is
successful only when `turn.status` explicitly equals `completed`. For the
acknowledged exact thread and turn, the host prefers completed assistant
items and terminal turn items over streamed fragments; conflicting duplicate
items and invalid or oversized observations fail closed. When complete text
is unavailable, the receipt explicitly labels its response as streaming-only.
Neither wire adapter is a
full provider SDK replacement or a general control-protocol dispatcher.

## Validation and limitations

- The corrected source was exercised by 53 offline synthetic tests. Canonical
  coverage was 91.76% overall and every measured source file exceeded 80%.
  Gate evidence applies only to the scoped AgentBridge source, not the whole
  monorepo or an untested native provider.
- An earlier bounded local Codex OSS/Ollama trial established two independent
  ephemeral sessions and completed one approved delivery. Its receipt was
  missing a requested marker prefix; the native completed assistant item was
  not retained, so the cause remained inconclusive. The corrected adapter
  prefers authoritative completed text and has synthetic regression coverage.
  A subsequent host-mediated local Codex OSS/Ollama trial demonstrated
  exact bidirectional native conformance; hosted Claude/Codex peer-autonomous
  conformance remains unverified.
- The standalone zero-dependency wheel can be built and installed offline.
  Installed synthetic tests use independent CLI clients, no hosted provider.
- The bridge has no daemon startup, command execution endpoint, automatic
  native approval, credential forwarding or dependency on a project tracker.
  Native sessions must still be bootstrapped and attached by their owner.
  Native I/O deadlines and explicit scoped capability distribution are the
  responsibility of the owner-controlled application.

## Directory contents

- `__init__.py`: Public protocol and mailbox exports.
- `mailbox.py`: Typed enrollment, approval, claim, receipt and revocation model.
- `transport.py`: Bounded provider framing and pre-attached stream adapters.
- `store.py`: Private POSIX cross-process durable mailbox and receipts.
- `cli.py`: Explicit scoped local sender and owner commands over stdin.
- `relay.py`: Owner-mediated bounded queue/native stream relay entry point.
- `pyproject.toml`: Standalone zero-dependency wheel and CLI packaging.

- `pyproject.toml`: Standalone, dependency-free distribution and console entrypoint.
- [`skills/`](skills/README.md): Agent-facing usage and consent guidance.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Project-independent local message bridge; no automatic provider access.
- [`cli.py`](cli.py) — One-request local CLI, with no secrets in command-line arguments.
- [`mailbox.py`](mailbox.py) — Owner-scoped, bounded in-process message and receipt registry.
- [`pyproject.toml`](pyproject.toml) — Provide pyproject toml content.
- [`relay.py`](relay.py) — Owner-mediated, finite relay over already initialized dedicated streams.
- [`store.py`](store.py) — Private local state; lock and commit attempts before native emission.
- [`transport.py`](transport.py) — Bounded JSON-lines adapters for owner-attached provider streams.

### Subdirectories

- [`native/`](native/README.md) — macOS review of one message before it could be sent. **It works with synthetic data only.** It is not an authorization system: it opens no Touch ID prompt, reads no mailbox, contacts no agent and sends nothing.
- [`skills/`](skills/README.md) — No direct files besides this README.

<!-- exactus:inventory:end -->
