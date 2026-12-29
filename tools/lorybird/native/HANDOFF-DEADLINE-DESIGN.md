# Owner-friendly dual-consent handoff — proposed, not activated

## Observed failure

The finalizer candidate's guest accepted `ALLOW` and `ALLOW EXEC` near the end of the five-minute preparation offer. The native menu visibly showed `Guest accepted · review by 17:27:44`; the owner review action arrived after that deadline and failed closed. There was no active guest pointer, no verifier/finalizer execution, and no reuse of expired consent. The VM was subsequently powered off normally. This is a timing/UX failure rather than a demonstrated detached-finalizer failure.

## Proposed phase-specific deadlines

The owner explicitly prepares a pending offer with a visible preparation window of up to 15 minutes and a separate review allowance of up to 5 minutes. Neither interval creates command authority. The offer contains a fresh session and nonce, selected exact VM identity, issued/prepare deadline, declared review allowance and absolute hard expiry. Guest-local approval must arrive and be observed by the host **before** the preparation deadline. The host polls only the pinned pending receipt while the owner console remains open. On the first valid observation the host atomically freezes that exact receipt and records its local monotonic acceptance time; any later modified receipt, repeated observation or retry cannot move the review deadline. The review deadline is the earlier of first observed acceptance plus the declared allowance and the absolute hard expiry. An accepted receipt observed after preparation expiry is rejected; no expired offer is resurrected.

The host publishes an immutable review acknowledgement bound to the exact offer and receipt digest, with the fixed review deadline. This is non-authoritative metadata, not a lease/token/socket. The guest waits only for that matched review acknowledgement or the preparation expiry; after acknowledgement it waits only until the declared fixed review deadline. Both sides continuously fail closed on cancellation, selected-VM change, application/session exit, nonce or receipt mismatch. The host authority uses its monotonic timer for acceptance/review freshness; guest clock observations are bounded and cannot widen the host deadline. No automatic renewal, extension, silent acceptance or grant from external content.

## Interaction

- Preparation window states: **Awaiting guest consent** with deadline, **Guest accepted / review now** with fixed countdown, **Cancelled**, **Expired**, **Activating**, **Active**. No button label implying active command access before actual ready ACK.
- When the guest acceptance is genuinely observed, the native host presents the owner review as an explicit sheet (or visible pending badge if the owner chose non-interrupting behavior). The owner need not navigate several submenus or race to reopen windows. Closing the guest console while accepted leads to the same review, not silent cancellation.
- The guest launcher can present the complete exact scope before one explicit local choice: `ALLOW DISPLAY` or `ALLOW EXEC` (the latter lists executables/workspace and separately mentions fixed verified-base shutdown only if in the declared offer). No permission is implied by opening the launcher. Guest OS TCC prompts remain independent and never automatically accepted.
- The owner may choose a narrower **Prepare verified developer base finalization** intent up front. The final review sheet explicitly includes exact verified developer workflow and ordinary guest shutdown after successful verification. On owner Continue, wait for the real ready ACK, seal all other commands, and perform the already approved exact workflow; no second identical owner confirmation. Any new/changed scope requires a new explicit review. Normal guest delegation remains a separate mode.
- Active lease is issued once, only after both actual approvals and confirmed console release; its 30-minute interval begins at actual activation, not at preparation. Host connection publishes only after matched guest ready acknowledgement. Expiry/revocation immediately invalidates all further requests. No credential persistence or renewal from old consent.

## Required acceptance tests

1. Guest acceptance at preparation deadline minus 1ms is captured once and gets exactly the declared review allowance; at/after deadline is rejected.
2. Repeated guest receipt, changed receipt, wrong VM/session/nonce, stale review acknowledgement, altered deadline and replay cannot activate or extend.
3. Owner review just before fixed review deadline activates once; at deadline fails closed; no pointer until matched ready ACK; late ACK cannot publish.
4. Owner close/cancel during preparation and review clear pending metadata; a new request has fresh nonce and no inherited authorization.
5. Host/guest clock skew, suspended app, missed polling, and actual user interruption demonstrate deterministic pending/fail-closed behavior without hidden grants.
6. Single-choice guest permission UI and combined verified-base intent demonstrate exact same scope as existing successful native handoff, no broadened command capabilities, no repeated confirmations for unchanged approved fixed action.
7. Runtime tests use dedicated disposable VM, protected immutable VM0/VM1, and actual guest/owner approvals. No source-only claim of successful detached finalizer or golden base.

## Isolated vNext implementation evidence

The source candidate implements the two fixed deadlines, first-observed receipt freeze, host monotonic timing, exact offer/acceptance/review checks on the bridge, fresh activation nonce and active lease from actual owner approval, and ready acknowledgement bound to all three nonces. The owner review is surfaced once automatically after genuine acceptance; the owner still explicitly chooses Continue or Cancel. If review is stale or changed before the click, the console remains open and no authority is issued. No automatic finalization or widened permission is added; the existing separate verified-base owner confirmation remains necessary. The current two explicit guest choices remain unchanged pending a separate approved UX redesign.

Offline native tests: 22/22 pass. Covered acceptance 1ms before preparation expiry with fixed independent review, after-deadline rejection, monotonic rollback boundary, no renewal by repeated receipt, changed scope/review refusal, revoked and replay refusal, wrong selected VM, fresh activation lease and stale ready rejection, and no socket publication on a changed receipt. No new signed candidate, application activation or guest restart occurred. Actual macOS runtime handoff and detached finalizer acceptance remain pending.
