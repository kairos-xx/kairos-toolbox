---
name: lorybird
description: "Operate Lorybird local Apple Silicon macOS virtual machines for authorized agent development and testing. Use for VM0/VM1 creation, offline snapshots and independent forks, guest lifecycle, native console, scoped file exchange, guest execution, Exactus CLI verification, and resource-aware troubleshooting."
---

# Lorybird: local macOS agent workspaces

Use Lorybird to isolate authorized software development and testing in an owner-controlled macOS guest. Keep the host, every immutable base, and every other agent's guest protected. Do not treat the VM as a means to bypass security or to access material outside the authorized test scope.

## 1. Discover the real app and authority

Lorybird is a native macOS accessory application plus a Python CLI. The host app must own the VM. The CLI alone is not a hypervisor. Check the installed version and CLI help; do not assume that source changes are present in the running native app.

```sh
lorybird --version
lorybird --help
lorybird --list
```

If the CLI is not installed but the authorized Toolbox checkout exists, use the same commands from `~/kairos-toolbox` via `/opt/homebrew/bin/python3.13 -m tools.lorybird` instead of `lorybird`. Verify the Python executable and checkout before doing so. The local offline demo is `lorybird --demo`; it does not create, connect to, or execute a guest.

The production-named native candidate `tools/lorybird/native/.dist/production-v2/Lorybird.app` was built and ad hoc signed locally; it was activated at a cold VM0 boundary, but recheck the actual running application. It is not a published release. This candidate includes protected VM0 creation, OS-only snapshot/fork, fixed native menu-bar icon, a Setup fallback, and Dock/app-switcher appearance while its windows are visible. Do not launch a second Lorybird host or replace a running app. Verify that the exact authorized host and candidate are active before using its new commands.

The owner must explicitly grant **Authorize CLI management…** in the Lorybird Setup window or Agent permissions menu. The management lease expires after 30 minutes. Use the documented CLI to resolve its private pointer; never read, print, forward, modify, or copy its token/session descriptor. A missing pointer means permission has not been granted or has expired. Guest access is a separate, guest-specific lease, not implied by host management.

If the icon is hidden by a crowded macOS menu bar, reopen the authorized current native app's Setup window and click **Open VM management menu…** if supported. The same native menu manages all registered guests; **Open guest console…** uses explicit owner takeover. An older app may not expose these controls. Do not alter unrelated menu items, login settings, accessibility settings, or permissions to find it.

## 2. Guard host resources and select the exact guest

Before build, installation, snapshot, fork, or boot, check actual memory pressure, swap trend, and disk free space. On the Mac the read-only checks are:

```sh
sysctl kern.memorystatus_vm_pressure_level vm.swapusage
memory_pressure -Q
df -h "$HOME"
```

During shared agent work require pressure level 1, stable/non-increasing swap, at least 20 GiB available memory, and at least 100 GiB host free after the proposed allocation. Respect any stricter owner resource budget. The native installer additionally checks declared disk size plus 20 GiB. If these conditions fail, stop before starting new heavy work and report what is blocking it. Do not terminate unrelated processes or begin concurrent heavy gates.

Use `lorybird --list` and bind the actual short or full UUID from its result to a variable `VM`. Never guess an ID or use an example ID from a guide. Verify selected instance, phase, installed/running/busy flags, and share state:

```sh
lorybird "$VM" status
lorybird "$VM" status --samples 5 --interval 2
lorybird "$VM" --host telemetry --samples 3 --interval 2
```

A successful request receipt is not a completion receipt. Poll moderately and report observed state/progress; do not equate configured memory with guest usage. Host telemetry measures the Lorybird process only, not all VZ backend memory. Only one owned guest runs per native host process; coordinate with other agents rather than silently stopping their VM.

## 3. Create and freeze VM0 (macOS only)

VM0 is an immutable offline clean installation, before initial boot, Apple ID, personal data or developer tools. It is not a currently running guest. Keep NAT off, shares empty, and use an existing verified compatible local Apple IPSW where available. Never re-download an existing image unnecessarily.

In the current Bases candidate, when the chosen guest is safely powered off, use **Virtual machines → Prepare new blank VM0…**, explicitly confirmed by the owner. This selects a fresh independent instance path without overwriting existing disks. Select the local IPSW in the native file chooser. After an actual management grant, use the documented example allocation or owner-approved resources:

```sh
lorybird configure --cpu 4 --memory-gib 8 --disk-gib 64 --width 1440 --height 900 --network off
lorybird create
lorybird --list
```

Bind the returned new instance ID to `VM0`. Poll `lorybird "$VM0" status` until both installation and stopped state are proven. The Bases candidate intentionally refuses to boot the VM0 source; do not work around the hold. A prior older-app guest that already booted cannot be certified retroactively as never-booted VM0.

```sh
lorybird "$VM0" snapshot capture-os --name VM0
lorybird "$VM0" snapshot list
```

Wait for terminal successful snapshot state and the actual `os-base` manifest UUID. Record that UUID as `VM0_SNAPSHOT`; it is not the VM instance UUID. Snapshot storage contains disk, auxiliary storage and configuration, with verified SHA-256, read-only publication and source/parent lineage. APFS copy-on-write is preferred; fallback copies need conservative space. Full logical hashing still costs time. A live, paused, stopping/shutting-down or uncertain guest is not eligible. No raw copy of an active disk; no deleting, overwriting or modifying a base.

## 4. Derive and verify VM1 (developer base)

From the actual immutable VM0 snapshot, while the selected host guest is stopped:

```sh
lorybird "$VM0" snapshot clone-os --snapshot-id "$VM0_SNAPSHOT"
lorybird --list
```

Poll until the new instance is registered and selected; record its new `VM1` UUID. The `os-base` fork gets a new native machine identifier, cleared shares, disabled NAT, independent disk path and its own guest-credential setup. Do not use ordinary snapshot restore for an `os-base` or for independent agent forks. Ordinary historical snapshots are not credential-sanitized golden bases.

```sh
lorybird "$VM1" start
lorybird "$VM1" status
```

Only claim boot once actual status is Running. The owner-visible console is **Show console · leave headless mode** or **Open guest console…**. Taking manual control explicitly revokes management and guest leases; close/release it when appropriate, then get a new grant before resuming automation. Initial macOS Setup Assistant and credentials, Apple licensing, guest OS permissions and any security-sensitive step are owner decisions. Do not enter credentials, accept EULAs, sign into a personal Apple ID, enable unrequested analytics/location, or bypass TCC. Owner must explicitly attest rotated guest credentials for a new fork before guest agent authorization. No reusable private secrets or personal files in a base.

VM1 must actually contain and verify Python 3.13 (isolated runtime and dependencies), Exactus **CLI 0.9.4**, uv, Node/npm, Git/Apple CLT, Playwright Chromium and Chrome. Do not activate Exactus MCP, District hooks or external services. Use verified guest-compatible local/official artifacts, complete exact hashes/versions/licences and pinned dependency closure; the host-installed binary is not proof of guest portability. The local `native/provision/vm1-manifest.plan.json` is deliberately incomplete and not an execution manifest. Prepare the real browser-profile manifest using the documented `native/provision/README.md` and `manifest.example.json`. Missing pins fail closed. No redundant downloads; request narrowly scoped authorization if missing material or guest network access is actually necessary.

After owner-approved setup and an authenticated guest helper, the existing guest provisioning client supports:

```sh
lorybird "$VM1" provision plan --profile browser --timeout 120
lorybird "$VM1" provision apply --profile browser --timeout 120
lorybird "$VM1" provision verify --profile browser --timeout 120
```

Native menu **Provision agent-ready base → Browser → Verify** binds a real guest verification receipt for base capture. In addition, obtain actual guest-local Exactus CLI version, dependency, autocomplete and test fixture/gate evidence; never infer that from host version or browser-only receipt. Complete tool/version and network/sanitation checks, gracefully stop the guest, and have the owner attest the sanitized base. Only then create the immutable VM1 golden base:

```sh
lorybird "$VM1" base prepare --name VM1
lorybird "$VM1" snapshot list
```

Record the actual successful `base` snapshot UUID as `VM1_SNAPSHOT`. Do not label an unverified merely provisioned image VM1.

## 5. Give each agent an independent VM1 fork

While the selected guest is stopped, with owner authorization, clone the verified VM1 base to a fresh independent instance. Bind the new actual UUID; keep original VM0 and VM1 untouched.

```sh
lorybird base clone --snapshot-id "$VM1_SNAPSHOT"
lorybird --list
lorybird "$AGENT_VM" start
lorybird "$AGENT_VM" status
```

`base launch` combines clone and requested boot; prefer explicit steps when validating separation. Verify independent native identity and disk, unique credentials and separate authorized guest session; do not reuse host keys, passwords, guest tokens, shares or privileges. Agent forks remain local and network-off by default. Never call an agent fork isolated solely because it has a new display name. Coordinate the one-active-guest host limit.

## 6. Guest access, transfers and execution

Get owner approval for the particular guest and exact scoped Exchange folder. Select an isolated local folder containing only approved test fixtures/builds, never the whole home, system root or a personal dataset. The default Exchange and named shares are read-only to the guest. The owner grants **Authorize selected guest…**, then the signed LorybirdGuest helper must be run inside that exact guest using its actual mounted AgentBridge path and manually consented executable allowlist. Follow the guest-helper procedure in the installed version's README; the default mount path there is only an example. GUI capture/input requires separate guest OS Screen Recording/Accessibility permission; do not bypass or forward credentials. Verify the helper is really ready before executing.

```sh
lorybird "$AGENT_VM" share list
lorybird "$AGENT_VM" share add --share-name Inputs --share-path "$APPROVED_INPUT_DIR"
# Owner explicitly approves the proposed narrow share; read-only by default.
lorybird "$AGENT_VM" push --copy Falcon.app:Falcon.app --copy-timeout 600 --progress
lorybird "$AGENT_VM" run --timeout 60 -- /usr/bin/python3 -V
lorybird "$AGENT_VM" screenshot --output "$APPROVED_SCREENSHOT_PATH"
lorybird "$AGENT_VM" pull --copy results:results-export --copy-timeout 600 --progress
```

Push/pull paths are relative to selected Exchange and guest workspace; no overwrite. Pull requires the owner's explicit writable Exchange approval and guest helper permission. `startup` performs explicit copies and literal JSON argv, not a persistent startup daemon. Use literal absolute, manually allowlisted guest executables; never use this to run arbitrary host commands. A screenshot is guest-only and permission-bound. Use exact observed copy counts/receipts; do not fabricate results. Actual app bundle transfer/signing fidelity must be tested in the guest, not assumed from source. Do not expose public or LAN services, use weak default credentials, forward host credentials, or connect unrelated services. Network routing, SSH or extra shares are not necessary for ordinary local test execution; only use them within separately approved scoped purposes.

## 7. Finish and recover safely

```sh
lorybird "$AGENT_VM" stop
lorybird "$AGENT_VM" status
lorybird --list
```

Wait for real Stopped/running=false. If it stays Shutting down, report the exact state and preserve the disk. Do not issue `--kill-all --force`, kill the host process, reset a guest or delete files as a workaround. A forced stop is an explicit separate owner decision and native confirmation, not routine recovery. Never snapshot until stopped; never overwrite a failed instance. Revoke guest and management leases through the owner UI when work concludes. No unattended credential forwarding or privilege persistence.

## Evidence and reporting

The locally signed core candidate has verified native VM0 capture, actual developer-tools verification and ordinary shutdown, immutable golden base, independent cold clone, two-sided command handoff, and bidirectional synthetic clipboard transfer with no echo and OFF isolation. Clone boot and credential rotation are separate owner steps; SSH/web routes and interactive Shared Control remain unverified. Re-check actual live registry and manifest UUID, exact CLI help and current authorization before each task. Report completed, blocked and next steps separately.

Authoritative local references in the Toolbox checkout: `tools/lorybird/README.md`, `tools/lorybird/VALIDATION.md`, `tools/lorybird/native/provision/README.md`, `tools/lorybird/native/provision/vm1-manifest.plan.json`, and `docs/tools/lorybird/DOCS.md`. Use the source and actual result when docs differ. No secret descriptor contents in reports.
