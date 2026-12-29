# Lorybird

Native macOS workspace for AI agents, inside Kairos Toolbox. It separates the **host owner**, one selected Apple Silicon macOS VM, and a manually authorized guest helper. No cloud service, LAN/public listener, implicit guest installation, host input injection, or host shell-execution API. Host-local DNS/SSH routes exist only through explicit per-guest authorization in the a5 source candidate. Guest direct argv and private interactive SSH are separately consent-bound.

## Build and verification status

**0.1.0a5 release candidate (unpublished):** source distribution and locally built, ad-hoc-signed native application, not a notarized distribution. Actual macOS VM installation, owner/guest handoff, developer-tools verification, ordinary verified shutdown, immutable golden base, independent cold clone, and bidirectional clipboard sharing with OFF isolation were demonstrated on Apple Silicon. See `VALIDATION.md` for precise acceptance limits; SSH, local web exposure, and interactive Shared Control remain separate runtime work.

### Explicit build (when resource budget permits)

After installing the Python source distribution, run `lorybird --export-native ./lorybird-native` to export the native build sources to a new directory. This does not compile, install or start anything. Then `cd lorybird-native` and execute `bash scripts/build-app.sh` only when ready.

From a Toolbox checkout:

```sh
cd tools/lorybird/native
./scripts/build-app.sh
```

This builds the host AppKit menu-bar app and guest helper from local source using SwiftPM; no third-party dependencies. It signs the host with `com.apple.security.virtualization`, signs the guest helper, verifies the resulting bundle, and refuses to replace an existing destination. The build script was executed and strict signing verified for the accepted native candidate. Open the resulting `.dist/Lorybird.app` only after a successful verified build. Uninstall means quitting the app and removing the app bundle explicitly; VM data is preserved under `~/Library/Application Support/Lorybird/`. Never remove that folder unless the owner explicitly chooses to discard the VM.

### One-session workflow

1. Choose a local Apple macOS restore image (`.ipsw`), vCPU count, RAM, disk size and display dimensions. Guest NAT is **off by default**, and no external network is forwarded to the agent API. Apple image compatibility and VZ configuration are checked before starting. The installer refuses an existing VM directory and reserves the declared disk size plus 20 GiB; sparse disk creation does not bypass this guard. This is intentionally conservative.
2. Select **Install macOS** and confirm. Native `VZMacOSInstaller` reports progress. Do not stop or pause installation; incomplete files are retained for manual recovery, not overwritten. A successful install stores the original machine identifier, hardware model, auxiliary storage and disk image.
3. Start the VM; the real `VZVirtualMachineView` supplies the framebuffer, keyboard and trackpad. Pause, resume, graceful shutdown, and separately confirmed force-stop are provided. Automatic display resize is supported by the view, so configured resolution is an initial display setting, not a guarantee of later screenshot size.
4. Choose a specific Exchange folder (not home/system/VM root or any symbolic-link path). Read-only guest access is default; explicitly enable guest writes if needed. Import/export copy named regular files without overwriting existing files, and Reveal opens the chosen folder in Finder. Share changes take effect on the next boot. Guest macOS exposes the mount under Shared Files; mount naming must be confirmed on the actual guest. Do not select sensitive source folders unnecessarily. Guest files are not implicitly executed; only a separate approved executable/guest command scope may run them.
5. For lifecycle access, choose **Authorize CLI management…** or explicitly **Remember local owner controls for this VM…**. Guest access is separate. Use **Prepare guest handoff…**, guest-local consent and owner review/release for the two-sided handoff. The host mounts only that session’s fresh AgentBridge directory alongside the optional exchange; no bridge is mounted without a session. The Unix connection file is private (0700 directory, 0600 file/socket) and only the owner may share its path with the intended agent. It contains a session-specific 256-bit random token; never paste its contents into logs or publish it. The listener also verifies peer effective UID. Same-UID local processes can read owner files, so do not treat filesystem permissions as isolation against malicious software running under the same macOS account.
6. Copy the signed `Contents/Resources/LorybirdGuest` helper into the guest using Exchange or another explicit local transfer. In the **guest’s** interactive Terminal run it with the path of the mounted `AgentBridge-<session UUID>` folder. The helper refuses a nonvirtualized machine. Guest-local execution was verified on an Apple Silicon test VM. Type `ALLOW` in the guest; Accessibility and Screen Recording are separately prompted by the guest OS. If either is denied, corresponding operations fail. There is no auto-install, LaunchAgent, login item or background persistence.
7. Client commands can now request a screenshot, mouse move/click/right-click/double-click, wheel scrolling, a virtual key with modifiers, Unicode text and explicit guest clipboard read/write. Revoke in the host, or stop the helper inside the guest, to end the session. Pausing/shutting down revokes first. The lease/socket expire after 30 minutes. Revocation prevents new requests and removes lease/share; an input event already submitted cannot be undone. Session directories are retained for owner-controlled cleanup, rather than deleting guest-controlled contents automatically.

## Agent-first lifecycle (successor source)

The native host UI initially authorizes a time-limited management session and selects a local IPSW and the narrow Exchange folder. The CLI then resolves a private, owner-created connection pointer. Each new VM gets a full UUID and collision-checked stable eight-hex alias. One VZ host process owns **one active VM at a time**; other registered instances are powered off. The permanent interface is the macOS menu-bar status item; Setup and guest display only appear when deliberately opened or initially required. Visible windows participate in Dock/Cmd+Tab; background operation returns to accessory mode. Closing/hiding the explicitly opened guest-display console leaves the VM running headless; Quit refuses while running, paused or installing. No hidden daemon or launch agent is installed. Initial macOS Setup Assistant and guest TCC still require an owner-visible interaction; headless operation follows that setup and remains subject to native proof.

```sh
# First open the built host app once, select an approved local IPSW and
# authorize Agent lifecycle in the UI. No automatic download or login bypass.
lorybird configure --cpu 4 --memory-gib 8 --disk-gib 64 --width 1440 --height 900
lorybird create
# Read the actual instanceID in the response / list; example alias only:
lorybird --list
lorybird a7c92f10 status --samples 5 --interval 2
lorybird a7c92f10 start
lorybird a7c92f10 authorizeGuest
```

The initial `create` request queues installation and returns the pending identity/progress state; poll status until actual installation completes. `start` is asynchronous and returns a request receipt, not a fabricated boot success. `list`/`--list` reports only Lorybird-owned instance registry and distinguishes pending/uninstalled from installed. `select` or `start` with an exact registered ID can switch to another stopped instance only when no VM is active. Unknown, ambiguous, stale or mismatched IDs reject. Guest sessions have distinct tokens tied to exact immutable VM identity; management is a separate capability. Lifecycle verbs `stop`, `restart`, `pause`, `resume` act on the explicit selected instance. `--kill-all` is a graceful-stop request for the single active owned VM; `--force` queues a visibly owner-confirmed force stop, never kills unrelated host processes. Snapshot operations do not stop/overwrite a VM implicitly.

## Falcon.app and datasets: exact owner-controlled setup

1. In native UI, select a host Exchange folder that contains `Falcon.app` and a test `dataset/`, with guest read-only by default. Keep the compiled app and dataset in this narrow selected source, not the entire host home. Start the intended VM and authorize its guest session. Copy `LorybirdGuest` into that guest explicitly. In the **guest** Terminal run it (replace paths with actual mounted locations):

```sh
mkdir -p ~/LorybirdWorkspace
./LorybirdGuest '/Volumes/My Shared Files/AgentBridge-<actual-session-UUID>' \
  --workdir "$HOME/LorybirdWorkspace" \
  --exchange '/Volumes/My Shared Files/Exchange' \
  --allow-executable /usr/bin/open --allow-executable /usr/bin/python3 \
  --max-copy-mib 8192 --max-copy-files 20000 --max-copy-seconds 600 \
  --allow-logs yes --allow-pull yes --ssh-user lorybird
```

The actual mount prefix must be verified; the default Apple path shown is a hint, not a measured result. Type `ALLOW` and, for the explicit working directory/executables/copy permissions, `ALLOW EXEC` inside the guest. Screen Recording and Accessibility are separate OS prompts; never bypass TCC. Guest-to-host export also requires an owner-enabled RW Exchange in host UI.

```sh
# Real guest ID displayed by the CLI, no manual IP/port/key discovery.
lorybird a7c92f10 startup --copy Falcon.app:Falcon.app --copy dataset:dataset \
  --copy-timeout 600 --progress \
  --startup-command '["/usr/bin/open","Falcon.app"]'
lorybird a7c92f10 screenshot --output screenshot.png
lorybird a7c92f10 run --timeout 60 -- /usr/bin/python3 -V
lorybird a7c92f10 pull --copy results:results-export --copy-timeout 600 --progress
```

`startup` runs copies first and then literal argv, stopping at first failure. It is an explicit finite invocation after actual guest readiness, not a persistent startup daemon. Agent `run` accepts exact argv via `--` or `--argv-json`; it does not interpolate shell syntax. Only manually allowlisted absolute executables run inside the guest working directory. Guest execution uses POSIX spawn, bounded output and timeout, an owned process group, cancellation on revoked lease, and group cleanup. Programs deliberately allowed inside the guest may still escape their process group/launch a GUI through LaunchServices; the VM and guest account remain the security boundary. Do not approve untrusted tools. No guest arbitrary command runs on the host. A directly launched Falcon GUI is intentionally allowed to remain running in the guest; stop the guest when done.

Transfer accepts files/folders, relative to selected Exchange and guest workspace. `--exchange-root` maps absolute paths only inside the explicit canonical host Exchange. `push`/`copy` transfer host-to-guest; `pull`/`get` transfer guest-to-host to the approved RW Exchange. Temporary sibling staging and exclusive atomic rename publish only verified final destinations, no overwrite. Partial staging is retained on failure and clearly identified. Each regular file is hashed and read back with SHA256. A `.app` bundle preserves executable bits and metadata via native `fcopyfile`, supports only lexically confined relative internal symlinks, refuses setuid/setgid and special files, and runs actual guest `codesign --verify --deep --strict` before final publication. No re-signing or quarantine stripping. VirtioFS metadata fidelity, bundle signature validity, and actual Falcon launch must be confirmed on the real guest; if metadata or atomic publication is unsupported, the operation fails closed. `--progress` streams actual copied byte/file counts as JSON lines; no guessed total or ETA.

## Live mounts, logs and metrics

```sh
lorybird a7c92f10 share list
lorybird a7c92f10 share add --share-name Inputs --share-path /absolute/selected/folder
# Owner approves the proposed folder in the native UI; read-only by default.
lorybird a7c92f10 share remove --share-name Inputs
lorybird a7c92f10 --host telemetry --samples 5 --interval 2
lorybird a7c92f10 telemetry --samples 3 --interval 2
lorybird a7c92f10 --host logs --minutes 5 --limit 20
lorybird a7c92f10 logs --minutes 5 --limit 100 --plain
```

Named shares are actual VirtioFS mappings, separate from copy/push/pull; owner must approve each new directory and explicitly opt into `--share-rw`. Host list returns names, paths and write permission; live replacement of the VZ share object is sourced, but actual guest mount/remount behavior is not yet verified (restart may be needed). No whole-home share. Host metrics describe only Lorybird host app peak RSS/CPU time and configured VM/disk sizes, not all VZ backend resources. Guest telemetry queries actual guest kernel CPU ticks, RAM pages, guest root disk and bounded process list (PID, name, optional RSS/CPU, never argv/env). Missing/unavailable values are explicit. Guest logs use Apple `log show` fixed bounded arguments within the authorized guest; default metadata only, `--include-message` opt-in with limited pattern redaction (not proof all secrets are removed). No host unified logs, no logging daemon or background persistence. Host logs contain only Lorybird phase observations in memory. Guest permissions can return denied/incomplete/truncated.

## Offline snapshots and golden base

```sh
lorybird a7c92f10 stop
# Wait for Stopped, then capture actual offline disk + auxiliary storage + config.
lorybird a7c92f10 snapshot create --name 'Before test'
lorybird snapshot list
lorybird snapshot restore --snapshot-id '<full snapshot UUID>'
# After owner has explicitly sanitized/attested a golden base in UI:
lorybird a7c92f10 base prepare --name 'Clean macOS + tools'
lorybird base clone --snapshot-id '<base UUID>'
lorybird base launch --snapshot-id '<base UUID>'
```

No live snapshot is claimed. Snapshots require a powered-off guest, hash original logical snapshot content, use APFS `clonefile` first, and ordinary copy only after conservative logical disk +20 GiB reserve. Hashing large disk files still costs time, even when APFS cloning is near-instant. Restore verifies exact manifest/snapshot/clone bytes, selects a **new instance path**, and never replaces an existing VM/snapshot. A base clone gets a new immutable instance UUID and VZ machine identifier, disabled NAT and cleared host shares; it requires manual owner-confirmed guest credential/SSH host key rotation before guest agent authorization. Base sanitation is owner attestation, not automatic proof: install reusable tools, remove private keys/credentials/personal data and turn off guest Remote Login before capturing. Base launch can start the cloned guest; first clean account/SSH/TCC setup is not magically inherited safely.

## Interactive guest shell, SSH/SFTP and optional private FTP

```sh
# Prepare a new local secret file, not a guest account or host login.
lorybird --prepare-credentials ./guest-setup.json
# Optional overrides from private owner files (never passwords in argv):
lorybird --prepare-credentials ./guest-override.json --username lorybird \
  --password-file ./private-password.txt --ssh-public-key ./id_ed25519.pub
# After guest Setup Assistant and Remote Login for this account, owner-approved NAT,
# and helper with --ssh-user lorybird:
lorybird a7c92f10 shell
lorybird a7c92f10 sftp --identity-file ~/.ssh/id_ed25519
```

Default username `lorybird`, unique generated per-setup human-readable password in a new 0600 file; no universal/default password reused across VMs. The guest account and Remote Login are NOT automatically provisioned: the installed Apple SDK does not expose a documented unattended account/SSH setter. In the guest Setup Assistant use the prepared credentials, then enable **System Settings > General > Sharing > Remote Login**, only for that selected account, preferably an approved public SSH key. Do not bypass Setup Assistant, use Recovery-store hacks, passwordless sudo, or host login. NAT must be explicitly enabled by the owner; no bridged/public/tunneled service. `shell` resolves the exact authorized VM pointer, fetches actual guest-private en0 IPv4 and actual public SSH host key from guest helper, checks a guest loopback listener, pins that key per instance, verifies it strictly and does not send passwords in argv or disable host-key checking. A changed pin fails; verify key rotation manually. Interactive commands require a TTY, and fixed host `/usr/bin/ssh`/`sftp` client launches only the validated private guest endpoint without reading user SSH proxy/command config. The real handshake/login remains NOT RUN.

Use SFTP for file transfer by default. Literal legacy FTP is not native to current macOS and is **NOT IMPLEMENTED / NOT INSTALLED**. If specifically needed, install an owner-approved FTP server inside the guest only (e.g. pyftpdlib after license/disk review), restrict to selected exchange, use per-instance authentication, bind to guest loopback and access via an explicitly approved local SSH forward for control and fixed passive ports. Do not expose plaintext FTP on NAT/LAN/Internet or auto-download a dependency. The existing VirtioFS and `push`/`pull` do not require FTP.

## Local agent API

The Python 3.13 client has no third-party dependency. JSON is the default output; `--progress` enables incremental verified transfer receipts; `--plain` renders bounded log output. From the Toolbox checkout:

```sh
python -m tools.lorybird --session '/path/copied/from/app/session.json' status
python -m tools.lorybird --session "$SESSION_FILE" screenshot --output screenshot.png
python -m tools.lorybird --session "$SESSION_FILE" click --x 0.45 --y 0.23
python -m tools.lorybird --session "$SESSION_FILE" scroll --x 0 --y -320
python -m tools.lorybird --session "$SESSION_FILE" key --key 8 --modifier command
python -m tools.lorybird --session "$SESSION_FILE" text --text 'Hello'
python -m tools.lorybird --session "$SESSION_FILE" clipboardRead
python -m tools.lorybird --session "$SESSION_FILE" clipboardWrite --text 'Only in guest'
```

The independently installable Python package has its own `pyproject.toml` and console entry point; packaging or installation has not been run. The API is newline-delimited UTF-8 JSON, one request per socket connection, request maximum 32 KiB and response maximum 16 MiB. The descriptor identifies a single ephemeral session. A request contains `{token,command:{session,id,operation,x,y,key,text,modifiers}}`; optional fields may be null or omitted. `session`/`id` are UUIDs; each request ID is accepted once, up to 4096 per 30-minute lease. `click`, `rightClick`, `doubleClick`, `move` take display-normalized x/y in [0,1]; scroll takes bounded signed pixel deltas in [−1200,1200]; key takes macOS virtual key 0–127 plus optional `command`, `shift`, `control`, `option`; text/clipboard values are UTF-8 ≤4096 bytes. No host shell, arbitrary host path, host desktop capture or host event injection operation exists. Guest run and copy have separate scoped policies. The helper verifies an active lease and UUID, rejects malformed operations, and only posts Quartz events to the guest desktop. A successfully submitted event does not guarantee application acceptance; inspect the next screenshot. Screenshots are actual main-guest-display PNG if ScreenCaptureKit and TCC succeed; no fallback to host screen or fabricated image.

Reply `{id,ok,message,text?,png?}` uses a matching request UUID. The PNG is base64, limited to 10 MiB raw, not automatically opened. The client writes PNG only to a new explicit path. Host turnaround is serial, bounded to 12 seconds; an unavailable helper returns a timeout. The client is only a local tool protocol, not yet a registered MCP app. The normal host/guest File Exchange is for bulk payloads, not the command channel.

The guest share uses inode-pinned directory descriptors and `openat`/`linkat`/`unlinkat`, denying leaf symlinks, path traversal and replacement of a request/reply. This is a containment mechanism for named files, not a VM authenticity attestation. The guest can lie in a reply or fill a writable exchange directory; do not treat an untrusted guest as a source of verified assertions or enable arbitrary guest write access to confidential files. No output is logged by default. Local screenshots or clipboard content are sensitive and must be shared onward only with separate user authorization.

## Apple API sources

- [Installing macOS on a Virtual Machine](https://developer.apple.com/documentation/virtualization/installing-macos-on-a-virtual-machine)
- [Native Virtualization framework view](https://developer.apple.com/documentation/virtualization/vzvirtualmachineview)
- [VirtioFS device and automount](https://developer.apple.com/documentation/virtualization/vzvirtiofilesystemdeviceconfiguration)
- [ScreenCaptureKit screenshot API](https://developer.apple.com/documentation/screencapturekit/scscreenshotmanager)
- [Quartz event API](https://developer.apple.com/documentation/coregraphics/cgevent)
- [Accessibility permission](https://developer.apple.com/documentation/applicationservices/1459186-axisprocesstrustedwithoptions)

`VZVirtualMachineView` does not expose a documented public API to inject artificial input or export raw framebuffer images. The separate guest helper uses documented guest-side system APIs instead, subject to the guest’s consent. Host functionality must not be inferred from that helper.


## Native management: menu bar only (a3 source candidate)

The system menu-bar icon displays actual lifecycle state with a colored indicator and a textual, accessible state. The owned registry submenu lists the immutable short ID, current selection, lifecycle, CPU and RAM; stopped instances can be selected explicitly, with one active guest at a time. No generic main window opens on app launch. Configuration, approvals and results use native modal controls or file selectors invoked from the menu.

- VM controls: choose local IPSW, resource/network configuration, install, start, pause, resume, graceful shutdown, stop all, confirmed force stop. Installation percentage is the actual VZ progress when supplied.
- **Show console / Take control** opens the full virtual macOS graphical desktop through `VZVirtualMachineView`, not a terminal. Manual takeover revokes ordinary guest authority. The optional remembered exact owner controls instead fence the same scoped guest session with a fresh acknowledgement; closing/releasing can resume only that prior unexpired scope. No new guest RPC is admitted while owner console input is active. Existing already-executing guest events and independent SSH connections are not guaranteed cancelled; exclusive enforcement against arbitrary guest-local software is not claimed. A paused console cannot inject meaningful guest input until resumed.
- File exchange: select Exchange, toggle RW while stopped, import/export regular files, reveal, add/remove named owner-selected shares while stopped, approved guest push/pull with confined relative names and actual receipts. CLI still supports the existing approved live share mechanism.
- Snapshots and golden bases: powered-off capture, list, restore into a new instance and launch fresh base clone, explicit sanitation and credential rotation. No live snapshot claim.
- Inspect actual configured/host resources, guest resources/processes, bounded lifecycle and guest system logs metadata, save actual guest screenshot. The guest helper and separate consent must already exist; unavailable actions are disabled or return a failure. The shell menu item copies the exact instance-specific SSH command; it does not open a host shell or pretend to connect. Run it in your terminal after genuine guest Remote Login provisioning.
- Permissions: authorize/revoke management and selected guest separately, review pending shares and force-stop requests, copy scoped connection-file paths. No authentication material displayed in the status item.
- The CLI provides explicit VM selection/lifecycle, guest input and screenshot. Show/hide native console and owner takeover are menu-only in this candidate; there is no CLI instruction claiming to switch native view state. This is deliberate until a separately authenticated owner approval flow is verified.
- System NSMenu handles native keyboard navigation and VoiceOver labels; dialogs use labeled controls; traffic lights are never the only status information.

The current release candidate is locally native-validated for the menu, guest console, two-sided handoff, bounded guest command, verified shutdown, clipboard and cold clone. Other advertised operations retain their individual acceptance limits; see `VALIDATION.md`.


### Dense monitoring panel
While the menu is open it samples host app cumulative CPU counters and peak RSS every 3 seconds, and at most one guest telemetry request every 6 seconds, only in an already authorized running guest with actual helper response. It ceases new sampling as soon as the menu closes. In-flight requests are bounded and their results are discarded if the menu generation, guest ID or session changes. Host app CPU is normalized per core; it is not VM backend or whole-host usage. Host peak RSS is historical maximum, not instantaneous total. Virtual disk allocated/logical bytes are shown without a fictitious utilization percentage. Actual guest OS CPU ticks (two valid samples), active memory fraction, free memory, guest disk occupancy/available, system uptime and largest observed process by RSS are separate, with explicit stale/unknown/partial markers. Color gauges use 75% amber and 90% red as visual attention thresholds, not a medical or safety claim. Guest process command lines/secrets are not gathered. Aggregate guest activity covers at most the single active VM. No metric is extrapolated from configuration.


## Agent-ready golden-base provisioning (a4)
See [offline provisioning recipe and exact acceptance](native/provision/README.md). Three visible profiles (Minimal, Dev, Browser), source implementation of guest-local plan/apply/verify, offline content-addressed cache and exact receipt gate before owner-attested golden snapshot. Python.org installer, Apple CLT, Remote Login and browser-profile Chrome require explicit initial guest setup; no automatic host install. The independently verified developer-tools base uses actual locally provisioned Python, Node, Chromium and Exactus CLI. The three stronger provisioning profile executions and browser/SSH acceptance remain separate from that proof.

## Host-local guest web address (a5, source-only)

Use a simple exact selected-VM command:

    lorybird a7c92f10 expose 80
    lorybird a7c92f10 expose list
    lorybird a7c92f10 expose remove --port 80

The request appears under Guest web addresses in the native menu for explicit owner approval. It obtains the already authorized guest helper's private en0 IPv4 and Ed25519 host public key, pins the exact VM ID, and verifies a real pinned-key guest SSH login before announcing a route. Owner selects the guest-specific local private SSH identity in the file panel; noninteractive key authentication required (no password argv, no insecure host key bypass, no arbitrary host execution). No port scan. A confirmed hostname is intended to be http://a7c92f10.lorybird/ or http://a7c92f10.lorybird:3000/ on the same host. The request to expose 3000 can return that explicit URL separately. Direct mode deliberately permits all guest listening ports that the host can reach, not a per-port firewall. This is DNS naming only, not a reverse proxy, and the guest OS/network policy remains the security boundary. Do not select direct mode for a guest that exposes sensitive services.

### Optional one-time host-only resolver setup

No root edits are performed by the app. A knowledgeable owner can manually create the previously absent /etc/resolver/lorybird file in a normal macOS administrator session; never overwrite existing foreign configuration. Verify exact contents, root-owned, no group/world write:

    domain lorybird
    nameserver 127.0.0.1
    port 53535
    timeout 1

System macOS resolver(5) documents this domain-specific port capability. The app binds UDP DNS only to 127.0.0.1:53535 while needed. It answers only exact authorized eight-hex instance labels under .lorybird, A record zero TTL; no upstream recursion, wildcard, or general DNS replacement. No edits to /etc/hosts, default DNS, router or LAN. Unknown labels return NXDOMAIN, AAAA known returns no data, malformed/unsupported messages are refused. Direct mode still requires actual host getaddrinfo resolution to exact authenticated private guest IP. If the scoped resolver is absent/foreign, cannot bind, or resolution is not exact, fallback is a dedicated SSH local tunnel. Remove the owner-created resolver file manually if retiring Lorybird; application quit/stopping guest revokes mapping/listener, not system configuration. macOS DNS caching and actual NAT reachability require native validation; private IP might change during a lease, so reverify before sensitive direct use. Direct IP transport is not encrypted or authenticated like the SSH fallback.

### Loopback-only fallback

For exact requested guest port, the app uses a managed SSH process, fixed destination guest 127.0.0.1:<port>, local 127.0.0.1:8080–8083 collision attempts; no dynamic forwarding, proxy, LAN listener, or privileged bind. Actual PID-owned listener check (lsof) before returning a URL. HTTP and WebSocket traffic are carried transparently as TCP; guest service reachability/content is explicitly unverified until tested. A live DNS mapping is independent of the requested port; revoking one direct route removes the hostname mapping (all direct routes), while loopback tunnels revoke individually. Revocation of guest session, VM stop, owner takeover or app quit cancels registered routes and terminates owned SSH processes. No background daemon or auto-start. Separate guest-side SSH sessions do not become host-forward routes.

Acceptance still required: actual signed app; guest NAT/host direct connection; owner scoped DNS configuration; check exact hostname DNS and HTTP on guest 80 and 3000 with independently known response; WebSocket and TCP test; negative wrong-host key/foreign IP/port collision/non-owner scope; route revocation and expiry without stale DNS; direct LAN access not implied. No native DNS/SSH route end-to-end test has been completed for this route feature; the general VM and local browser smoke proofs do not establish it.


## Toolbox example and operational manual

From the repository root, run the real local request-validation example via the established tools example runner:

    python examples/tools lorybird
    python -m examples.tools.lorybird
    python -m tools.lorybird --demo
    python tools/lorybird --demo

The installed successor also provides lorybird --demo, --help and --version. The example is clearly marked SYNTHETIC_OFFLINE_DRY_RUN and does not create, connect to, or execute a guest. Read the [detailed operational manual](../../docs/tools/lorybird/DOCS.md) for all commands, native prerequisites, guest tooling, and exact quality-gate scope.

### VM0 → VM1 immutable base workflow (candidate, actual guest validation pending)

When a selected guest is stopped, choose **Virtual machines → Prepare new blank VM0…** and explicitly confirm. Existing disks remain untouched. Choose the owner-approved local IPSW and install in the fresh unique instance directory. The clean OS source cannot boot; after the native installer has stopped, capture it offline:

```sh
lorybird <actual-vm0-id> snapshot capture-os --name VM0
lorybird <actual-vm0-id> snapshot list
lorybird <actual-vm0-id> snapshot clone-os --snapshot-id <actual-vm0-snapshot-uuid>
```

The `os-base` snapshot is read-only and carries source instance and parent snapshot IDs. The new fork gets its own VZ machine identifier, blank network/share configuration and explicit credential attestation before guest authorization. The owner performs initial guest Setup Assistant without a personal Apple ID. Do not use ordinary restore for `os-base`. The existing browser verification and owner sanitation attestation remain required for a provisioned VM1 golden base. See `native/provision/vm1-manifest.plan.json` for candidate tools and unverified guest acceptance: Exactus CLI 0.9.4, Python 3.13, uv, Node, Chromium/Chrome, Git and CLT. No MCP service is needed. The plan is intentionally not an executable artifact manifest; acquire/verify exact guest-compatible inputs before filling real provisioning pins.

The menu bar icon uses a fixed native item. Crowded macOS menu bars can hide status items; launch/reopen the accessory app's Setup window and choose **Open VM management menu…** for the same native controls. **Open guest console…** uses the existing owner takeover confirmation. No permanent Dock icon is required.

### Native presentation and application identity

The menu-bar item is persistent while the host app runs. When a Setup, guest console or modal owner window is visible, the app uses regular macOS activation policy so it can appear in the Dock and app switcher. Closing, minimizing or hiding the last visible window restores accessory operation without shutting down the guest. The release bundle is named `Lorybird.app` with `CFBundleDisplayName=Lorybird` and a bundled original bird `.icns`; the menu uses its monochrome template mark. Rebuild the icon from native vector source with `native/scripts/render-icon.swift` and the standard `iconutil` workflow. Never replace a running native host to update presentation assets.

### Native v6 candidate owner controls

The locally built native v6 adds **Copy Agent Instructions** (complete English agent usage prompt, no credentials), **Detach Exchange folder** (powered-off only; does not delete host files), durable CLI configuration, and **Prepare guest handoff…** / **Review guest consent and release console…**. Pending enrollment publishes no active agent lease/socket until real guest-local consent and explicit owner release. The native **Clipboard Sharing** toggle defaults OFF, binds one exact selected VM, requires explicit owner and guest approval, supports bounded automatic plain-text synchronization over a separate ephemeral encrypted channel, and does not imply ordinary agent access. No initial clipboard transfer or persistent plaintext; no automatic enable on clones. Runtime validation is still required. See the [handoff design](native/GUEST-HANDOFF-DESIGN.md), [clipboard design](native/CLIPBOARD-DESIGN.md), [agent instructions](native/Resources/AgentInstructions.md), and [validation record](VALIDATION.md).

### Native v8 owner workflow

The owner may explicitly remember scoped local lifecycle and automatic console control for one selected VM. This is not a guest command grant: the current OS user and exact signed app are bound to the policy, fresh bounded local lifecycle credentials are issued, and the menu can revoke the remembered policy. Opening owner console fences the existing guest scope; closing it may resume only that exact unexpired scope after a matching fresh acknowledgement. The owner can still revoke guest commands separately. A new build identity requires a new owner opt-in. The menu-only normal launch does not open Setup for an installed guest; a deliberate Open setup/reopen action does.

For guest command enrollment, **Prepare guest handoff…**, launch the verified helper in the selected guest, explicitly approve its scope locally, and **Review guest consent and release console…**. The host publishes the guest connection only after a real ready acknowledgement. Clipboard Sharing has its own separate opt-in and guest acknowledgement; no existing clipboard is transferred on enable. See [actual local validation](VALIDATION.md) for what has been proven and what remains pending.

## Directory contents

- [`LICENSE`](LICENSE) — Project license text.
- [`MANIFEST.in`](MANIFEST.in) — Python distribution inclusion rules.
- [`__init__.py`](__init__.py) — Python package marker.
- [`__main__.py`](__main__.py) — Lorybird CLI and offline demonstration entrypoint.
- [`cli.py`](cli.py) — Scoped local client for authorized guest and management operations.
- [`native/`](native/README.md) — Native macOS application, guest agent, protocol and offline provisioning sources.
- [`skills/`](skills/README.md) — Agent-facing Lorybird usage guidance.
- [`source-manifest.json`](source-manifest.json) — Native source inventory and checksum manifest.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`LICENSE`](LICENSE) — Provide LICENSE project content.
- [`MANIFEST.in`](MANIFEST.in) — Provide MANIFEST in content.
- [`VALIDATION.md`](VALIDATION.md) — The native Swift host/helper was built and ad-hoc signed, strict signatures verified, and host virtualization entitlement confirmed on Apple Silicon. The source distribution is not notarized. The final immutable-clipboard build passed 32 native Swift tests and 11 focused developer-verifier Python tests, including actual harmless Darwin child exit/failure/timeout handling. Final scoped canonical Exactus validation is a separate release requirement; no prior gate result is substituted for changed source.
- [`__init__.py`](__init__.py) — Lorybird: a local, consent-bound Apple Silicon VM workspace.
- [`__main__.py`](__main__.py) — Run the Lorybird client and the sole-flag offline demonstration.
- [`cli.py`](cli.py) — Send bounded, authenticated requests to an explicitly authorized guest.
- [`pyproject.toml`](pyproject.toml) — Provide pyproject toml content.
- [`source-manifest.json`](source-manifest.json) — Provide source manifest json content.

### Subdirectories

- [`native/`](native/README.md) — Native macOS application, guest agent, protocol and offline provisioning sources.
- [`skills/`](skills/README.md) — Use Lorybird to isolate authorized software development and testing in an owner-controlled macOS guest. Keep the host, every immutable base, and every other agent's guest protected. Do not treat the VM as a means to bypass security or to access material outside the authorized test scope.

<!-- exactus:inventory:end -->
