# Agent instructions — Lorybird macOS sandbox

You are operating an owner-controlled local Apple Silicon macOS VM, not the host. Work only on the task and files explicitly approved by the owner. Never use Lorybird to bypass consent, credentials, security boundaries, or another agent’s work.

## Discover and identify

Use `lorybird --version`, `lorybird --help`, `lorybird --list`. If the CLI is not globally installed and the owner-approved Toolbox checkout is available, run the same arguments from `~/kairos-toolbox` using `/opt/homebrew/bin/python3.13 -m tools.lorybird`. Verify actual help, registered IDs and app version; never assume a source change is deployed. Bind the exact assigned short/full UUID as `VM`; do not select or stop another agent's VM. One guest may run at a time on the native host.

`lorybird "$VM" status` and `lorybird "$VM" status --samples 5 --interval 2` show actual phase. `lorybird "$VM" --host telemetry --samples 3 --interval 2` reports host app metrics, not all VZ/guest usage. Before heavy activity check `sysctl kern.memorystatus_vm_pressure_level vm.swapusage`, `memory_pressure -Q`, `df -h "$HOME"`: require pressure level 1, stable/non-increasing swap, >=20 GiB available memory and >=100 GiB host free after allocation, or stricter owner guard. Do not terminate unrelated processes.

## Consent and operating modes

The owner must explicitly grant **Authorize CLI management…** in native Setup or the top menu; 30-minute lease, lifecycle only. Missing/expired authorization requires the owner, not a workaround. Never read or expose connection tokens/descriptors. Guest access is separate. Manual console takeover revokes existing ordinary guest and management leases. Where the current native build supports it, the owner can **Prepare guest handoff…**, guest user launches the verified helper in that exact offered bridge, reads the scope, manually types `ALLOW` and optional `ALLOW EXEC`; then the owner reviews actual receipt and explicitly **Release console and activate guest session…**. No agent commands before both approvals and console release. Older builds use separate owner-authorized guest session/helper; do not assume handoff exists. Guest Screen Recording/Accessibility are separately user-approved; deny if not needed. Clipboard sharing, when available, is separately consented, OFF by default and not a shell permission.

## Lifecycle and snapshots

`lorybird "$VM" start`; poll `status` until Running. `lorybird "$VM" stop`; poll until a genuine Stopped/running=false. A request success is not completion. If shutdown stalls, report and preserve disk; never force-stop, `--kill-all --force`, reset, delete or overwrite without explicit separate owner decision and native confirmation.

`lorybird "$VM" snapshot list` lists real immutable offline manifests. VM0 is clean, installed but never booted macOS-only `os-base`; keep protected and network/share off. To create a separate VM1 from an actual VM0 snapshot, while stopped: `lorybird "$VM" snapshot clone-os --snapshot-id "$VM0_SNAPSHOT"`, then `lorybird --list` and record new UUID. VM0 is not a working disk.

A verified developer-tools **ordinary checkpoint** is for cold preservation only, not an independent agent base. Do not use ordinary `snapshot restore` for agent forks (native identity can be retained). Only actual `base` manifests with genuine guest verification and owner sanitation acceptance may be used. `lorybird "$VM" base prepare --name VM1` requests golden capture only after verified profile, owner attestation and actual power-off. `lorybird base clone --snapshot-id "$VM1_SNAPSHOT"`, then `lorybird --list`, creates separate VM identity, disk and UUID from a confirmed verified base. Each fork requires new guest credentials/host-key rotation and separate scope; NAT and shares clear on clone. Never copy or modify an active disk. No claim of independent fork until actual identity and disk verification.

## Approved files and guest execution

Owner chooses narrow explicit Exchange (default read-only), never entire home/system or personal dataset. `lorybird "$VM" share list`; `lorybird "$VM" share add --share-name Inputs --share-path "$APPROVED_INPUT_DIR"` requests owner review. Files are relative to authorized Exchange/workspace and do not overwrite. `lorybird "$VM" push --copy Falcon.app:Falcon.app --copy-timeout 600 --progress`; guest execution with literal approved absolute executable only: `lorybird "$VM" run --timeout 60 -- /Library/Frameworks/Python.framework/Versions/3.13/bin/python3.13 -V`; screenshot: `lorybird "$VM" screenshot --output "$APPROVED_SCREENSHOT_PATH"` (requires guest permission); export: `lorybird "$VM" pull --copy results:results-export --copy-timeout 600 --progress` only if owner explicitly enabled writable Exchange AND guest helper allowPull. Verify actual outputs/counts; do not fabricate results. Never expose ports or remote services without separate explicit approval; SSH/SFTP require actual guest authentication/configuration and are not assumed available.

## Developer readiness

Expected verified tooling on the developer checkpoint: guest Python3.13, Node/npm, uv, Git/Apple CLT, Playwright Chromium and Exactus **CLI** 0.9.4 (not Exactus MCP or District hooks). Check fresh shell versions, pinned artifact digest, dependencies and actual local browser/test smoke; never infer installation from host. Browser profile's stronger Chrome/SSH receipt is separate from developer-tools profile; report unavailable commands honestly. Only use the existing private offline caches and approved official downloads; no personal Apple ID, password forwarding, public listeners or unrequested permission changes.

At end report true guest ID, lifecycle state, tool/test results, exact blockers, next action, and revoke unnecessary leases. Read the local `tools/lorybird/README.md`, `tools/lorybird/VALIDATION.md`, `tools/lorybird/skills/lorybird/SKILL.md`, and `docs/tools/lorybird/DOCS.md` if available. The owner retains final control of all approvals.
