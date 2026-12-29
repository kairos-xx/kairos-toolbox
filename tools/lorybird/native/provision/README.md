# Agent-ready golden base: offline provisioning (a4 candidate)

Run only inside an owner-approved Apple Silicon macOS VM, after initial Apple Setup Assistant. No host dependency install, downloads or privilege automation. The guest script refuses non-VirtualMac hardware and non-arm64 or non-3.13 Python; this is a conservative accidental-host guard, not a hardware attestation against a hostile guest.

| Profile | Actual required verification |
|---|---|
| minimal | Python 3.13 exact patch; uv exact; system Git/CLT, SSH client, SFTP client; local SSH listener banner |
| dev | minimal plus exact Node and npm isolated ARM64 distribution |
| browser | dev plus exact Playwright package and matching Chromium cache revision with local headless page smoke test; signed Google Chrome exact version |

macOS's existing shell/ssh/sftp/scp/curl/tar/plutil suffice for ordinary terminal commands. The Git/SDK tools need guest Xcode Command Line Tools installed explicitly. Optional developer tools (Ruff, pytest, BasedPyright etc.) can be added as fully pinned offline wheels, but this recipe does not falsely assert every optional tool's execution. For SSH/SFTP server, enable guest Remote Login in System Settings → General → Sharing, restrict account access, create a unique guest account or public key, and verify an authenticated SSH/SFTP session before relying on it. No universal password, private key, or host identity in a base. Legacy FTP is not installed.

## Acquire and pin outside the guest (not accomplished here)

Use actual official vendor release pages and verification metadata: [Python 3.13 installers](https://www.python.org/downloads/macos/), [Python macOS install/integrity](https://docs.python.org/3.13/using/mac.html), [uv official wheels and binaries](https://docs.astral.sh/uv/getting-started/installation/), [Node official release archives](https://nodejs.org/en/download/archive/), [Playwright Python browser/cache rules](https://playwright.dev/python/docs/browsers), [Google Chrome enterprise download](https://chromeenterprise.google/browser/download/), [Apple Xcode command line tools](https://developer.apple.com/xcode/resources/). Use Node stable LTS ARM64 tarball, Python exact stable 3.13 patch universal2 installer (not 3.14/3.15). Do not use "latest" URL at runtime. Confirm vendor SHA/signature, provenance and licence for each exact release, preserve vendor metadata and complete NOTICE/licences in offline cache. Chrome may not be redistributed; keep installer/browser artifacts in licensed private owner cache. Playwright package licence and Chromium/third-party notices are distinct.

The supplied manifest example deliberately has null digests/version/size and fails closed until owner produces genuine reviewed pins; this is not a claim that data was downloaded or current release versions resolved. Browser profile pins exact Playwright wheel, Chromium cache directory revision, Chrome version and signing TeamIdentifier obtained from a verified official package. Version pins represent actual material, not URL guesses. Create one manifest per profile.

wheels.tar contains a flat directory of platform-compatible wheels and requirements.lock, one line per exact dependency (name==version --hash=sha256:<digest>), complete transitive closure. Include uv wheel and, browser profile only, Playwright and its dependencies. Use actual Python 3.13 ARM64 compatible wheel tags. No URLs, includes, editable paths or source installs. Retain all original wheel checksums, lock evidence and licences. The Node artifact is original vendor ARM64 tar archive with one top-level directory. Browser artifact is private prepopulated PLAYWRIGHT_BROWSERS_PATH cache packed from the exact selected Playwright installation; retain cache revision/manifests and vendor checksums. No browser cache download by provisioner. manifest.json binds packages by exact bytes/SHA/expanded payload budget, official HTTPS origin and reviewed licence.

## Manual bootstrap once inside guest

1. Install the verified Python.org Python 3.13 package via macOS Installer (guest admin approval, no host install). Install Apple Command Line Tools in guest (Apple-approved download/confirmation). Verify guest xcode-select -p, Git and Python, enable optional network only when obtaining material. Browser profile: install verified official signed Google Chrome app into guest /Applications manually, no service accounts. Enable Remote Login only for approved guest account, then disable or restrict network as appropriate; guest VM host-private accessibility must be individually verified. 
2. Place the supplied exact provision.py in the approved guest workspace provision/provision.py and cache files in provision/cache/. The native app bundles exact recipe under Resources/Provision; source export includes recipe. Use the already approved guest Exchange transfer, no broad filesystem share. Start guest helper with approved Python executable /Library/Frameworks/Python.framework/Versions/3.13/bin/python3.13 explicitly allowlisted and --workdir selected. Python approval permits arbitrary Python execution inside this guest, never on host. 
3. Select Provision agent-ready base → Dev → Plan in the menu or CLI (exact VM ID):

       lorybird a7c92f10 provision plan --profile dev --timeout 120
       lorybird a7c92f10 provision apply --profile dev --timeout 120
       lorybird a7c92f10 provision verify --profile dev --timeout 120

   The recipe checks all archive hashes and expansion budget and prints the target edition. Apply installs user-local isolated venv/Node/browser cache using offline SHA-pinned wheels, verifies exact versions, Git, SSH banner and (browser) Chromium functional smoke, validates Chrome code signature and approved version. No sudo, no network download commands. Archive path/symlink/data filter rejects escapes; tar member/size limits and free guest disk reserve apply. Python venv stays at its final content-addressed path; failed edition marked FAILED and cannot be considered success. Existing verified editions are reverified, no replacement. An interrupted or failed edition remains for explicit owner review; no automatic deletion or system package rollback. Real larger payloads may exceed 120-second RPC; in that case run the same exact recipe manually in the selected guest Terminal (no host). Retain failed output and repeat verify after repair in a new reviewed edition. A complete initial guest provisioning has not been run.
4. To freeze a golden base: use owner menu Verify for chosen profile in the current running guest. The app binds actual successful guest response and recipe self-SHA against bundled source, profile, current instance and a one-hour in-memory freshness limit. This is a cooperative guest receipt, not a cryptographic attestation against a hostile guest. Do not mutate guest after verifying; gracefully power off, explicitly attest sanitized, then menu Prepare golden base or CLI base prepare after that owner verification. Menu refuses base capture without current receipt; regular offline snapshots remain available. Restore/launch clones have new machine identity, guest network/share cleared, and require per-VM credentials and host-key rotation. Existing separately authorized guest programs can change state after a verification; sanitation/no intervening changes is an owner responsibility. 
5. On each clone use actual provision verify and SSH credential proof before testing. No private credentials or personal data baked into base.

Network abstention: the provisioner itself performs only fixed local commands and a guest loopback SSH banner check; browser smoke uses in-memory HTML and disables common background network behavior, but cannot prove guest-wide network isolation. Keep NAT off for offline verification when possible. The SSH server banner test does not prove credentials/SFTP authorization; use actual guest-specific shell/SFTP test.

Status: source-only a4, no downloaded or pinned payloads, no bootstrap, install, guest launch, native typecheck/build, native test, Exactus certification or published successor. Official docs consulted; no vendor redistribution license inference. 


## Optional Exactus in a private dev golden base

The dev profile does not silently install Exactus. A separately owner-approved, verified macOS ARM64 Exactus artifact may be copied into an explicitly scoped guest Exchange after profile application, then installed to a private guest-local directory, with its exact SHA256/target manifest, licence and bundled notices retained. Verify the actual tool version/list and successful guest use before attesting the base sanitized and ready. See the [tool manual](../../../../docs/tools/lorybird/DOCS.md) for the read-only local reference and full Exactus gate commands. No dependency acquired, licence redistribution approved, or guest Exactus installed in this source-only stage.

## Directory contents

- [`__init__.py`](__init__.py) — Python package marker.
- [`manifest.example.json`](manifest.example.json) — Unpopulated example offline artifact manifest.
- [`provision.py`](provision.py) — Offline-only guest profile provisioning and validation.
- [`verify_vm1.py`](verify_vm1.py) — Developer-tools guest verification script.
- [`vm1-manifest.plan.json`](vm1-manifest.plan.json) — Developer-tools profile artifact plan.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Offline guest profile provisioning.
- [`manifest.example.json`](manifest.example.json) — Provide manifest.example json content.
- [`provision.py`](provision.py) — Offline-only Lorybird guest profile provisioner; run inside the guest.
- [`verify_vm1.py`](verify_vm1.py) — Verify the fixed VM1 developer profile using guest-local tools only.
- [`vm1-manifest.plan.json`](vm1-manifest.plan.json) — Provide vm1 manifest.plan json content.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
