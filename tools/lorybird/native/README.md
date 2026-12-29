# native

Native macOS application, guest agent, protocol and offline provisioning sources.

## Directory contents

- [`CLIPBOARD-DESIGN.md`](CLIPBOARD-DESIGN.md) — Clipboard authorization and sharing design.
- [`GUEST-HANDOFF-DESIGN.md`](GUEST-HANDOFF-DESIGN.md) — Guest handoff protocol design and ownership boundaries.
- [`HANDOFF-DEADLINE-DESIGN.md`](HANDOFF-DEADLINE-DESIGN.md) — Deadline and acknowledgement behavior for guest handoff.
- [`Lorybird.entitlements`](Lorybird.entitlements) — Native application entitlement declarations.
- [`PERSISTENT-OWNER-DESIGN.md`](PERSISTENT-OWNER-DESIGN.md) — Remembered owner identity and permission design.
- [`Package.swift`](Package.swift) — Swift package targets and dependencies.
- [`Resources/`](Resources/README.md) — Bundled native application resources.
- [`SHARED-CONTROL-DESIGN.md`](SHARED-CONTROL-DESIGN.md) — Shared control contract and independent approval boundaries.
- [`Sources/`](Sources/README.md) — Swift application, guest and protocol targets.
- [`Tests/`](Tests/README.md) — Native Swift regression tests.
- [`__init__.py`](__init__.py) — Python package marker.
- [`provision/`](provision/README.md) — Offline profile provisioning and verification.
- [`scripts/`](scripts/README.md) — Native packaging and resource tools.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`CLIPBOARD-DESIGN.md`](CLIPBOARD-DESIGN.md) — The current production-v5 console forwards VZ keyboard and mouse events, but not host pasteboard data. The Apple SPICE clipboard sample is explicitly a Linux guest integration requiring `spice-vdagent`; it is not evidence that a clean macOS guest has clipboard support. See \[Apple clipboard API\](https://developer.apple.com/documentation/virtualization/clipboard-sharing), \[Linux guest sample\](https://developer.apple.com/documentation/virtualization/running-gui-linux-in-a-virtual-machine-on-a-mac) and \[VZVirtualMachineView\](https://developer.apple.com/documentation/virtualization/vzvirtualmachineview).
- [`GUEST-HANDOFF-DESIGN.md`](GUEST-HANDOFF-DESIGN.md) — The owner console deliberately revokes all active management and guest leases. While `ownerInput` is true the native menu cannot authorize a guest. `LorybirdGuest` currently requires an active `lease.json` before it can prompt the guest user for consent. Consequently a new guest cannot complete consent through the very owner console that triggers revocation. Do not remove revocation or automatically supply `ALLOW`.
- [`HANDOFF-DEADLINE-DESIGN.md`](HANDOFF-DEADLINE-DESIGN.md) — The finalizer candidate's guest accepted `ALLOW` and `ALLOW EXEC` near the end of the five-minute preparation offer. The native menu visibly showed `Guest accepted · review by 17:27:44`; the owner review action arrived after that deadline and failed closed. There was no active guest pointer, no verifier/finalizer execution, and no reuse of expired consent. The VM was subsequently powered off normally. This is a timing/UX failure rather than a demonstrated detached-finalizer failure.
- [`Lorybird.entitlements`](Lorybird.entitlements) — Provide Lorybird entitlements content.
- [`PERSISTENT-OWNER-DESIGN.md`](PERSISTENT-OWNER-DESIGN.md) — Owner requested fewer repetitive confirmations, not unrestricted permanent agent authority. Defaults remain OFF for new installations and every clone. Existing 30-minute management and guest sessions, native owner approvals, and guest credential/permission checks remain in force unless the specific new opt-in is explicitly activated by the owner after deployment. No approval may be silently fabricated from this document.
- [`Package.swift`](Package.swift) — Provide Package swift content.
- [`SHARED-CONTROL-DESIGN.md`](SHARED-CONTROL-DESIGN.md) — The owner has requested visibility and cooperative interaction while an agent operates the dedicated VM. Existing owner-only automatic takeover and agent-only modes remain the default safe authority boundary. The first incremental shared-control mode should be **Observe agent**: a local view-only window for the exact selected VM with input events and key focus disabled. It creates no guest lease, reads no host data and leaves the existing guest scope unchanged. Window closure must not revoke an independent agent session. A prominent **Take control** action switches from observation to exclusive owner input only after the current exact guest session is cooperatively fenced and its fresh nonce acknowledged. A visible **Release** returns to the same unexpired scope; no new grant.
- [`__init__.py`](__init__.py) — Lorybird native sources and guest provisioning.

### Subdirectories

- [`Resources/`](Resources/README.md) — Bundled native application resources.
- [`Sources/`](Sources/README.md) — Swift application, guest and protocol targets.
- [`Tests/`](Tests/README.md) — Native Swift regression tests.
- [`provision/`](provision/README.md) — Run only inside an owner-approved Apple Silicon macOS VM, after initial Apple Setup Assistant. No host dependency install, downloads or privilege automation. The guest script refuses non-VirtualMac hardware and non-arm64 or non-3.13 Python; this is a conservative accidental-host guard, not a hardware attestation against a hostile guest.
- [`scripts/`](scripts/README.md) — Native packaging and resource tools.

<!-- exactus:inventory:end -->
