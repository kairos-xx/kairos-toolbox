# Lorybird operational manual

Lorybird is Kairos Toolbox's dedicated Apple Silicon macOS VM workspace. It uses Apple's Virtualization.framework and a native AppKit menu-bar application, not a generic QEMU/container runner. The CLI controls only Lorybird-owned, owner-authorized instances. Conjure remains the Toolbox's cross-platform job execution tool; existing Conjure, District and Bowman functionality is unchanged.

**Release boundary:** PyPI contains the earlier public source alpha. The local 0.1.0a5 candidate has actual core native VM installation, two-sided guest handoff, verified developer-tools shutdown, immutable golden base, independent cold clone and bidirectional clipboard/OFF acceptance. It is not a notarized or published successor. Actual clone boot/credential rotation, SSH/DNS/web routes and interactive Shared Control remain separate acceptance steps.

## Fast, safe demo

From the repository root:

    python -m examples.tools.lorybird
    python examples/tools lorybird
    python examples tools lorybird
    python -m tools.lorybird --demo
    python tools/lorybird --demo

From the matching installed source version:

    lorybird --demo
    lorybird --help
    lorybird --version

The example uses the **actual** local copy-path, guest command and session-scope validators. It prints a synthetic immutable instance ID, an allowed copy request, a validated launch argv, and actual refusal messages for cross-instance and parent-directory access. It prints mode SYNTHETIC_OFFLINE_DRY_RUN and guest_execution NOT_RUN. It writes no files and starts no native app, VM, shell, socket, network service or external command. The ordinary Toolbox example runner discovers it from examples/tools/lorybird/run.py; checkout module --demo uses the shared one-flag dispatcher, installed CLI uses the same demonstration function without requiring a Toolbox checkout. No simulated "successful VM installation" or guest screen is presented.

## Install and build (explicit native steps)

Prerequisites:

- Apple Silicon macOS 14+ host, working Xcode command-line Swift toolchain, Apple's Virtualization.framework (SwiftUI is not an outstanding mandatory UI dependency).
- Python 3.13 or newer for host CLI, standard library only. Python 3.13 exact patch required for optional guest provisioning recipe.
- A legally obtained compatible local Apple macOS restore image (.ipsw). Nothing downloads automatically.
- Adequate host free disk, RAM, CPU; default guest configuration 4 vCPU, 8 GiB RAM, 64 GiB logical disk. The actual installer rejects impossible resource choices and requires disk capacity plus reserve.
- To use agent input, the guest helper needs manually granted guest Accessibility and Screen Recording permission. Host privacy settings are not silently changed.

The package contains native Swift source, entitlements, scripts, tests and offline provisioning recipe. Its Python entrypoint is lorybird = lorybird.cli:main. Exporting source is not installation:

    lorybird --export-native ./lorybird-native
    cd lorybird-native
    bash scripts/build-app.sh

Or from a checkout:

    cd tools/lorybird/native
    bash scripts/build-app.sh

The native script builds locally, signs the host with virtualization entitlement, signs the guest helper, verifies signature, and refuses an already existing output app. Native build must be performed only after the owner approves resource use, and actual macOS guest install/setup is a separate explicit action. Do not equate any source-only validation with a signed app.

## Real first-run demonstration

1. Open a successfully built and verified Lorybird.app. The only permanent host UI is the macOS menu-bar icon. Choose local IPSW, specify CPU/RAM/disk/resolution, optional NAT and a narrow Exchange folder. Select Install macOS and confirm. Observe actual installer progress; no fake timings.
2. First guest boot requires Apple's Setup Assistant. Configure one unique guest account. Open the full graphical console for this setup rather than an SSH terminal. Close it to run headless; the VM stays running.
3. Authorize CLI management in the menu (30-minute lease), then select the precise VM ID. Guest input and guest-local execution require independent consent.
4. Copy the signed guest helper into the guest and launch it manually with the selected mounted bridge/workspace, explicit permissions and allowed executable list. Confirm guest OS accessibility grants when prompted. Revoke at any time.
5. For a real Falcon demo, stage its compiled Falcon.app and only selected allowed test data. Copy into the guest workspace using the authenticated CLI, launch the guest app using exact argv, capture actual screenshot or results. Read-only live shares are separate from copies; do not share the whole host home.
6. Verify real output and record any failure. Do not advertise guest functionality as accepted until native proof exists.

Illustrative commands (replace a7c92f10 with exact current owned short ID):

    lorybird --list
    lorybird configure --cpu 4 --memory-gib 8 --disk-gib 64 --width 1440 --height 900
    lorybird create
    lorybird a7c92f10 start
    lorybird a7c92f10 status
    lorybird a7c92f10 authorizeGuest
    lorybird a7c92f10 push --copy Falcon.app:Falcon.app
    lorybird a7c92f10 run -- /usr/bin/open Falcon.app
    lorybird a7c92f10 screenshot --output screenshot.png
    lorybird a7c92f10 pull --copy result.txt:result.txt
    lorybird a7c92f10 stop

These are instructions for a future real demonstration, not captured results. The actual app bundle transfer performs strict guest codesign verification and preserves metadata subject to native filesystem acceptance. The host does not launch Falcon.

## CLI reference

Specify the exact eight-hex short ID before an operation, or --vm ID. The owner-created descriptor is discovered through an exact per-instance pointer; --session PATH selects one explicit descriptor. Management and guest-specific credentials are not interchangeable. JSON is default; --plain is available for logs only. Status exits nonzero for refused, malformed or failed operations.

### VM lifecycle and native menu

| Command | Scope and semantics |
|---|---|
| --list | Owned registered VM instances, no host-wide process scan. |
| configure | CPU/RAM/disk/display/NAT settings only while powered off; owner permission for NAT. |
| create | Request install from owner-selected local IPSW, not an automatic download. |
| ID select, start, status | Exact instance identity, current state and available observed metrics. |
| ID pause, resume, restart, stop | Native VZ lifecycle; graceful stop preferred. |
| --kill-all | Graceful stop of Lorybird-owned active guest, never host process termination. |
| --kill-all --force | Explicit owner confirmation required. |
| ID authorizeGuest | Request scoped guest bridge; guest-local helper consent still required. |

The menu item handles explicit guest console, headless toggle, take/release owner control, setup/configuration, snapshots and route authorization. There is only one active guest per host app process; other instances are stopped. Taking owner control revokes managed leases before attaching VZVirtualMachineView. Already-issued events or separately authenticated SSH sessions cannot be retroactively revoked. Close/release the console and explicitly reauthorize an agent to resume agent control. No global interception of host input.

### Files, execution, and input

- ID share add --share-name Data --share-path PATH [--share-rw], share list, share remove --share-name Data: scoped named VirtioFS share, RO default. Native live mount updates still require verification.
- ID push --copy SOURCE:DEST, pull --copy SOURCE:DEST, get alias: approved guest workspace/host Exchange, relative names; --exchange-root for owner-selected canonical absolute host path; --copy-timeout 1–600 seconds. No overwrite, symlink escapes, hardlinks or special-file copies.
- ID run -- /absolute/guest/program arg or --argv-json with exact argument array: approved guest executable, default 30 seconds; 1–120 second bound. No shell expansion, host command or automatic privilege.
- ID startup --copy SOURCE:DEST --startup-command '["/usr/bin/open","Falcon.app"]': order is copy before run, stop on failure. No implicit persistence.
- ID screenshot --output PATH; click/rightClick/doubleClick/move/scroll --x --y; key --key --modifier; text --text; clipboardRead/clipboardWrite. Guest helper owns these explicit operations, not global host keyboard/mouse.
- ID telemetry; ID logs --minutes 5 --limit 50 --plain; optional --samples / --interval for bounded repeated read-only telemetry. Actual guest CPU, memory, disk, process PID/name/cumulative counters and guest uptime remain separate from host app RSS and CPU. No fabricated utilization.

### SSH and host-local guest web access

After actual guest Remote Login and guest-specific authentication:
 
    lorybird a7c92f10 shell
    lorybird a7c92f10 sftp

Exact host key is pinned for the VM, private path/key changes refuse; no manual IP discovery or disabled host-key checks. Authentication requires a real guest account and terminal. --identity-file selects approved private SSH key. Legacy FTP is not installed.

    lorybird a7c92f10 expose 80
    lorybird a7c92f10 expose list
    lorybird a7c92f10 expose remove --port 80

Menu owner approval, selected per-instance identity and actual guest SSH probe required. Direct hostname can be http://a7c92f10.lorybird/ or another reachable port such as :3000 only with owner-installed scoped resolver and verified direct resolution. Direct DNS maps the private guest IP and is not a per-port firewall. Fallback only loopback TCP forwarding bound to 127.0.0.1; no Internet/LAN exposure or proxy. Route revocation removes the mapping/listener/owned tunnel. Actual HTTP and WebSocket content must be independently tested.

### Snapshots, golden base and provisioning

- ID snapshot create --name NAME / snapshot list / snapshot restore --snapshot-id UUID.
- ID base prepare --name NAME / base clone --snapshot-id UUID / base launch --snapshot-id UUID.
- Only powered-off snapshots; manifest/hash verification, APFS clonefile when supported, conservative copy fallback, new instance default on restore, old data preserved.
- Golden base requires actual current selected-guest verification plus explicit sanitation and credential rotation. No reusable private keys or personal data baked into clones.
- ID provision plan|apply|verify --profile minimal|dev|browser --timeout 120. Guest-only content-addressed offline recipe; exact pins, reviewed licence, archive size/digest checks, no automatic downloads or root install. First boot manual Python 3.13, CLT, Remote Login; browser profile also signed Chrome. See [complete provisioning guide](../../../tools/lorybird/native/provision/README.md).

### Optional Exactus inside the dev guest

Exactus is not a Lorybird runtime dependency. It can be installed as an owner-approved additional private developer tool after normal dev profile verification. This avoids forcing a large toolchain on every user or bundling a differently licensed dependency into the public Lorybird package.

A read-only local reference on the development Mac is the existing owner-installed Exactus executable (reported incumbent version 0.9.3), SHA256 d35c06a068e9842d10e0d77ab4570fed9e2018c6c750a686dfb6e7828d242dbe. Exactus checkout currently declares 0.9.4 and MIT, but that is not proof that this incumbent binary or an unverified 0.9.4 bundle can be redistributed. Exactus's toolchain includes independent third-party licences; verify exact native target manifest, full checksums and distribution terms first. Do not publish or embed patched/private or copyleft binary content without its corresponding-source/licence obligations. No package is downloaded or transferred here.

For private owner test guests, use an approved independently verified macOS ARM64 Exactus tool artifact and its complete receipt/NOTICE. Put it in an expressly selected guest Exchange, verify its exact SHA256 in guest, preserve executable permissions, and install to a new guest-local tool path after explicit owner acceptance. Run its real version and tool listing in the guest; then run the desired gate against the guest copy of the test project. A private 0.9.4 release is not a substitute for an unverified official cross-target binary. Exactus itself is not part of the current dev profile success receipt; optional integration is NOT RUN. Only freeze a golden base with this extra component after successful explicit guest verification, sanitation and license review.

## Engineering validation (all Exactus gates)

The Toolbox root is canonical because implementation is under tools/lorybird, tests under tests/tools/lorybird, examples under examples/tools/lorybird and docs under docs/tools/lorybird. Running the gate from only tools/lorybird would hide the tests and examples; do not move/copy test files into the product package just to make a gate pass.

From the Toolbox root, under an admitted resource window, use the actual approved installed Exactus version, confirm its version and receipt, then run each gate sequentially with independent output directories. Source filters below select the entire four Lorybird trees, not a handpicked list of files or ignored findings. Preserve all receipts and distinguish command exit from acceptance.

    ROOT="$PWD"
    OUT="$ROOT/artifacts/lorybird-exactus"
    exactus --lints "$ROOT" --no-fix --json-only --output-dir "$OUT/LINTS" \
      --include 'tools/lorybird/**' --include 'tests/tools/lorybird/**' \
      --include 'examples/tools/lorybird/**' --include 'docs/tools/lorybird/**'
    exactus --kwargs-typehints "$ROOT" --json-only --output-dir "$OUT/KWARGS_TYPEHINTS" \
      --include 'tools/lorybird/**' --include 'tests/tools/lorybird/**' \
      --include 'examples/tools/lorybird/**' --include 'docs/tools/lorybird/**'
    exactus --docs "$ROOT" --json-only --output-dir "$OUT/DOCS" \
      --include 'tools/lorybird/**' --include 'tests/tools/lorybird/**' \
      --include 'examples/tools/lorybird/**' --include 'docs/tools/lorybird/**'
    exactus --coverage-tests "$ROOT" --json-only --output-dir "$OUT/COVERAGE_TESTS" \
      --source-root tools/lorybird --source-root examples/tools/lorybird \
      --include 'tests/tools/lorybird/**' --include-unreached \
      --fail-under 90 --per-file-minimum 80 --jobs 1

Use the actual native version's accepted spelling if its tool list exposes an underscore alias, and retain the actual command line. Before accepting coverage inspect the discovered test files, source roots and report for all expected tool/example Python files, including unexecuted modules. If a glob is unsupported or the source root is resolved differently, stop and correct the scope, do not claim clean. Do not disable native diagnostics, hide test files, turn off branch coverage or change thresholds. The README inventory generator can modify Markdown: run Exactus readme on a disposable exact source mirror of the four trees first, inspect proposed inventory updates, and apply only owner-approved Lorybird changes; never clear other Toolbox artifacts or run a root-wide modifying gate blindly.

For its explicit inventory phase, set MIRROR to a new disposable exact four-tree source mirror retaining the repository layout and applicable policy files. This is a generation/review step, not a way to bypass actual live-source acceptance:

    exactus --readme "$MIRROR" --json-only --output-dir "$OUT/README" \
      --include 'tools/lorybird/**' --include 'tests/tools/lorybird/**' \
      --include 'examples/tools/lorybird/**' --include 'docs/tools/lorybird/**'

Confirm all actual expected Lorybird documentation inventories, inspect the changes, and use exact source preimages before integrating them. Recheck live documentation after applying approved edits.

The scoped Python quality checks and branch coverage are separate from all Exactus gates. Native Swift semantic build, macOS entitlements, UI/VM/guest functionality, and actual SSH/WebSocket/DNS remain additional acceptance boundaries. This manual records commands for future execution; full Exactus gates have not been run on Lorybird while the current Falcon gate is active.
