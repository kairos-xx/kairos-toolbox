# Lorybird validation and acceptance

## Current 0.1.0a5 release candidate

The native Swift host/helper was built and ad-hoc signed, strict signatures verified, and host virtualization entitlement confirmed on Apple Silicon. The source distribution is not notarized. The final immutable-clipboard build passed 32 native Swift tests and 11 focused developer-verifier Python tests, including actual harmless Darwin child exit/failure/timeout handling. Final scoped canonical Exactus validation is a separate release requirement; no prior gate result is substituted for changed source.

### Actual local runtime acceptance

- Installed clean, never-booted macOS-only VM0 from an existing approved local restore image; immutable powered-off `os-base` capture verified.
- Provisioned an independent developer VM from VM0: macOS 26.3.1, Python 3.13.17, Node 24.24.0, npm 11.21.3, uv 0.11.3, Git 2.50.1, Apple clang 21, CLT, psutil 7.2.2, Chromium 161.0.8219.4 and Exactus CLI 0.9.4. No Exactus MCP or District hooks. Actual local compiler, Git, Chromium render and Exactus kwargs smoke passed. Ordinary cold checkpoint preserved.
- Native two-sided guest consent, exact scoped guest status and bounded Python command proven. Accessibility and Screen Recording granted in the test guest. Remembered owner control fences the same authorized guest session; resumption is limited to that scope. Guest Natural Scrolling disabled; host preference untouched.
- Corrected pinned fixed developer verifier returned actual PASS; one-shot detached ordinary guest shutdown located confirmation, produced exact intent/claim/ready witnesses and actual Stopped state/no disk writer. Owner attested sanitation, Exchange detached, immutable golden `base` captured using APFS clone and full disk/storage/config hashes.
- Native cold clone from that golden base completed with verified snapshot and copied-file hashes, distinct VM UUID and machine identifier, separate disk inode, NAT off, no inherited host shares, and credentials provisioning still required. Clone was not booted.
- Clipboard-only session explicitly enabled by owner and guest on the original disposable VM, not the golden base or clone. Authenticated immutable peer counters advanced across more than 20 increments, fresh synthetic host-to-guest and guest-to-host markers both matched, generations/acknowledgements remained stable without echo, and explicit OFF retired the bridge. A new synthetic host marker after OFF did not alter the previous guest marker. No preexisting clipboard content was read, displayed or logged. Original guest shut down normally; test share detached; immutable bases and cold clone preserved.

### Limits

The verified developer-tools profile does not imply the stronger browser/SSH provisioning profile. Actual independent clone boot, credential rotation and per-clone agent enrollment remain required before execution. Native SSH/SFTP, local DNS/web route end-to-end checks, arbitrary transfer/log workflows, and interactive Shared Control are not certified by these proofs. Shared Control is an isolated policy/design foundation, not a shipped concurrent GUI feature. No generic host input, host shell, public network exposure, unattended credential setup or unconditional agent access is supplied.

The native build and runtime evidence is retained privately; no instance identifiers, disks, guest credentials, tokens, clipboard payloads, private paths or runtime logs are distributed with source.
