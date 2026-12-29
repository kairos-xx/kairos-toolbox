# Explicit clipboard transfer for macOS guests (candidate design)

The current production-v5 console forwards VZ keyboard and mouse events, but not host pasteboard data. The Apple SPICE clipboard sample is explicitly a Linux guest integration requiring `spice-vdagent`; it is not evidence that a clean macOS guest has clipboard support. See [Apple clipboard API](https://developer.apple.com/documentation/virtualization/clipboard-sharing), [Linux guest sample](https://developer.apple.com/documentation/virtualization/running-gui-linux-in-a-virtual-machine-on-a-mac) and [VZVirtualMachineView](https://developer.apple.com/documentation/virtualization/vzvirtualmachineview).

## Immediate offline onboarding

With an explicitly approved read-only Exchange folder, an owner can double-click `Install VM1 Tools.command` inside the guest Finder, or drag the file into a guest Terminal after typing `bash `. This does not read or synchronize either pasteboard.

## Proposed native owner action

* Add **Send clipboard text to guest…** under Files and live shares; disabled unless the exact selected running VM has a valid, user-authorized *guest* session and a consenting guest helper, and no console takeover or other guest operation is active.
* Capture only exact instance ID, helper session ID and host `NSPasteboard.changeCount` before presenting a native confirmation. Do not read content yet. The confirmation clearly identifies destination and scope: a one-time plain-text clipboard replacement (4 KiB UTF-8 maximum), no background sync, no automatic paste or execution, and a reminder that clipboard contents can be sensitive. Cancel causes no read, no write, no log of content.
* After explicit owner confirmation, revalidate the exact instance, session, expiry, no console takeover, and unchanged pasteboard change count. Read only `.string`; reject absent, oversized or changed data; never enumerate other UTI types or copy images/files. Recheck change count after read. Send through existing authenticated `ownerGuest` → `session.ownerExchange` → guest `.clipboardWrite` wire operation, with target binding and existing 4096-byte validation. Never expose a host-clipboard operation to CLI/API, persist clipboard text, or send content to third parties.
* Clear any golden-base verification receipt before guest clipboard write: this is a guest state change. Report only success/failure, never clipboard bytes. A revoked/expired/replaced session, target switch or owner takeover fails closed. Guest helper already explicitly requests clipboard access on startup; owner must still consent to each host→guest transfer.
* Manual console takeover continues to revoke helper and management authority, so this action cannot secretly bypass a takeover; users may paste the explicitly delivered text later after switching into manual guest control. A future scoped console-only guest app could improve ergonomics, but must have separate reviewed guest consent and address instance authentication. No continuous or bidirectional mirroring by default.

## Verification

Wire command accepts plain text at <=4096 bytes; oversized payload fails. Unit tests cover exact-instance/session checks, cancel/no-read, changeCount race, empty/nontext, 4KiB boundary, revoked session, wrong VM, console takeover, transport failure, and no content in log. Native test of actual explicit owner action needs a live approved helper on disposable VM; compare a synthetic non-secret marker only. No real clipboard contents may be inspected or logged as part of tests. Current document is candidate design only; no runtime claim.

## Revised owner requirement: opt-in Clipboard Sharing toggle

The owner has clarified that the desired experience is a **Clipboard Sharing** checkable item, not only a one-shot transfer. It is an independent per-live-instance capability, OFF by default, not stored in persistent settings or inherited by snapshots/forks. One-shot sender code is merely a staged precursor and does not satisfy this requirement.

### Capability/enrollment boundary

A separate clipboard-only helper mode, explicit host-native toggle confirmation and actual guest-local consent are required. No ordinary `AgentSession`, management socket, arbitrary guest command processing, screen capture, TCC grants, input injection, filesystem copying, shell or SSH is implied by toggle. The owner-visible confirmation identifies the exact VM, bidirectional plain-text clipboard synchronization, the possibility of copying sensitive text unintentionally, and how to switch off. Only after both sides consent is sharing ON. The secure two-phase enrollment pattern in `GUEST-HANDOFF-DESIGN.md` applies, but clipboard capability can coexist with manual console because it carries no input/exec authority; the existing ordinary agent takeover revocation is preserved. Timeout, VM selection change, owner takeover/lease revocation, guest stop, quit, helper disappearance, trust reset, or toggle off closes both directions and clears in-memory state. Do not silently resume after any such event.

### Synchronization protocol

Use authenticated exact-instance, short-lived clipboard-only transport with fixed message types: `offer`, `accept`, `changed`, `apply`, `ack`, `revoke`; no generic command dispatch. Use monotonic local generation and session nonce, strict max 4096 UTF-8 bytes, plain text only, bounded rate, no persist or log payloads. At activation record change counts as baselines **without reading or transferring existing contents**. After activation observe local `NSPasteboard.changeCount`, read string only when it changes, and only while current session is authorized. Reject empty, file/image-only, oversized, changed-during-read and untrusted or expired session payloads. On receiving a transfer, require that destination generation has not changed since its last acknowledged baseline; if changed, preserve local clipboard and surface a non-content conflict token, no overwrite. Before applying, record expected current generation; after applying record its actual new changeCount as a suppressed echo. Do not send it back. Multiple rapid changes coalesce to last *local* valid event, not repeated replay; each generation/nonce processed once. A one-way marker for each own write is held in memory only, not a content history. Toggle off invalidates generation/nonce and cancels pending writes before any further application; a write already completed may remain in clipboard and must be disclosed honestly. Never clear clipboard on disable, since that deletes owner's current value.

### Native UX and acceptance

Top menu displays `Clipboard Sharing` unchecked/checked only for exact selected VM. A pending approval indicator is distinct from ON; failures return to OFF with brief non-content reason. Explicit permissions can be revoked independently. Tests cover no read until both consents; no initial transfer; guest-only capability cannot use any generic command, shell or input; Unicode byte boundary; stale/expired/wrong instance; destination changed; duplicate/echo; concurrent edits; cancellation before write; toggle off; owner/VM switch; no clone inheritance; transport/guest helper failure; no persistence/logging. Native acceptance uses two newly written synthetic non-secret markers with exact expected directions and a simultaneous change conflict, then disables and proves a subsequent marker does not cross. No actual user clipboard content in test. This revised design is not yet implemented or live; current VM1 must first be verified and cold-snapshotted.

## First live v8 observation (2026-12-29)

Owner and guest explicitly accepted exact VM1, both peer counter files appeared, and guest printed `Clipboard Sharing on`. The helper then exited and the host removed the bridge before a synthetic round-trip could be demonstrated. This is a safe failure, not a transfer PASS. Candidate root causes to isolate without reading clipboard contents: the current counter protocol uses absolute peer wall-clock tolerance (guest/host clock skew can reject live peer observations), a remove/create gap on every heartbeat, and fail-closed exit on any transient counter publication error. Diagnostic output should expose stage/error category only, never clipboard bytes or key material. Next implementation should use monotonic increasing per-side heartbeat sequence, local monotonic liveness deadlines, confined atomic replacement of the designated peer-owned mailbox slot, and explicit pending/failed/off state. Test with synthetic in-memory clipboard adapters and intentionally delayed/reordered counters before another real consent. Retain the exact session/VM/nonce, authenticated ciphertext, no initial transfer, bounded text and conflict/echo policy. No changes to the currently running v8 clipboard code during golden-base acceptance.

## Isolated reliability correction proposal (not active)

The peer counter is authenticated with the existing in-memory session key and
carries a strictly increasing per-side heartbeat sequence. Liveness uses local
monotonic elapsed time and advances only on a fresh, correctly authenticated
counter for the exact instance/session/nonce and direction. An expired peer
cannot silently revive. The owner's absolute consent scope expiry remains a
separate fail-closed check.

The four counter/ciphertext slots use type-specific atomic same-directory
replacement in the pinned clipboard mailbox; the ordinary bridge writer still
refuses overwrite. Before peer readiness, only local generation counters are
observed, never contents; guest ON is announced only after a fresh peer counter.
The host and guest surface fixed, non-content failure categories. OFF removes
active scope and retires peers as before. Synthetic tests exercise replay, wrong
keys and scopes, tampered counters, readiness baselines, exact typed replacement,
and refusal of generic overwrite without reading the actual clipboard.

This intermediate proposal did not demonstrate host/guest clipboard transfer or a native
release. The owner-authorized live synthetic marker round-trip and OFF revocation
proof remain required, together with the separate clonable base acceptance.

### Diagnostic-only heartbeat follow-up

A real timeout after host and guest heartbeat counters each advanced is not proof of stale VirtioFS cache. A timeout receipt now includes only local and last authenticated remote sequence, aggregate fresh/duplicate/missing/I/O/invalid/decode/rejected counts, local monotonic milliseconds since the last fresh counter, and maximum tick gap. No clipboard generation, content, identifiers, path, tokens, keys, or raw errors are included; the eight-second fail-closed deadline is unchanged. The local synthetic test uses two independent pinned directory handles, no pasteboard and no VM. Cross-VirtioFS isolation requires a separate, explicitly owner-approved temporary test directory with only synthetic counters and two participating test processes, not the live clipboard share or existing Exchange data. Confirm visibility in both directions for at least 20 increments, and report only aggregate counts, sequence endpoints and monotonic ages. Do not retry an uncertain enrollment or transfer, expose a general command path, or treat local APFS results as guest filesystem proof.

### Immutable slot follow-up (candidate only)

Actual second runtime diagnostic was `local=7 remote=1 fresh=1 duplicate=1 missing=0 io=0 invalid=17 decode=0 rejected=0 ageMS=8097 maxGapMS=437`. The host's writer continued advancing. This isolates invalid file metadata/read-size admission rather than clock skew, scheduling, decode or authentication. An inert local filesystem test reproduced the old opened inode's link count changing from 1 to 0 on fixed-name replacement, consistent with but not proof of stale VirtioFS vnode visibility. No actual user clipboard value was read in this diagnosis.

The candidate replaces both counter and encrypted-payload fixed paths with immutable names bound to a bounded monotonic sequence (1–8192 per consent), using the existing exclusive publication with strict regular/nlink1/nofollow/size checks. The already pinned session directory only is scanned (512 entries maximum); canonical own side/sequence names within 32 slots of the last authenticated counter are considered newest first. Malformed/unlinked/oversized/wrong-MAC candidates do not refresh liveness; older valid candidates within the admission window can still progress. Keep at most 64 normal retained counters per side by removing the exact older slot after publication. No reuse. Consent expiry and 8s local freshness deadline are unchanged. The pending ciphertext slot is authenticated by counter HMAC and ciphertext AES-GCM AAD; exact side, scope, source/destination generation and sequence must agree. After a replacement counter commits (never before its new pointer is visible at source), or on authenticated acknowledgement, remove only the exact prior own slot; revoke removes only canonical side-qualified slots in the pinned directory, never recursively deletes an arbitrary path. An oversized hostile directory fails closed; any stranded ciphertext stays encrypted and keys expire in memory. No generic writer relaxation or permanent channel.

Synthetic tests check the local stale inode mechanism, immutable successor visibility, bidirectional independent directory handles, bounded typed namespace, forged highest counter, symlink/oversize/extra names, duplicate and replay, and authenticated slot-pointer/envelope relocation rejection. Actual cross-VirtioFS delivery and both clipboard directions still require a separately authorized bounded synthetic roundtrip with no pre-activation text transfer, no echo and OFF revocation. A local mechanism reproduction does not prove guest cache behavior.

## Accepted immutable mailbox runtime

The final immutable-sequence build was tested in the original disposable macOS VM with a narrowly selected read-only Exchange. Explicit owner and guest clipboard-only consent activated both peers; fresh authenticated counters advanced more than 20 increments, two newly written synthetic markers crossed in both directions, no echo was observed, and a post-OFF synthetic marker did not cross. The bridge retired and the guest shut down normally. No prior pasteboard content was read, displayed or logged. The immutable golden base and separate cold clone were not used for this test. Earlier failure observations above are historical; they are not current acceptance claims.
