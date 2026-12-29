# ADR 0002: macOS images - Intel QEMU, plus Apple Silicon where supported

Status: proposed

## Context

The project needs a provisioned macOS worker that can compile macOS-native
software, including binaries that run on Apple Silicon, and that any user can
launch from Windows, Linux or macOS on ARM or Intel hardware. Conjure's other
images are QEMU archives, so macOS should be one too.

Facts established while investigating this decision:

- Virtualization.framework runs only arm64 macOS guests and only on Apple
  hardware. Its restore step and first boot cannot be automated: Setup
  Assistant has no supported unattended mechanism, as the `vm-im` macOS
  provider documents.
- An arm64 macOS guest cannot be produced by a non-Apple PC at all. QEMU's
  `vmapple` machine needs Apple's boot ROM from a Mac host.
- An **Intel** macOS guest runs under QEMU on any host. Installation is only
  practical with hardware acceleration (KVM on an x86-64 Linux host).
  Installing under pure TCG emulation, as on an Apple Silicon Mac, takes many
  hours and is not a supported build path.
- Xcode's toolchain on an Intel Mac targets `arm64`, `x86_64` and `universal2`
  with the same compiler (`clang -arch arm64`), so an Intel guest can *build*
  Apple Silicon binaries without being able to *run* them.
- macOS 26 is the last release that supports Intel hardware.
- The QEMU 11 build on the development machine provides `isa-applesmc`,
  `usb-kbd`, `usb-tablet`, `vmxnet3` and AHCI, which macOS guests need.

## Options considered

1. Virtualization.framework arm64 guest as the only macOS image. Rejected:
   Apple hosts only, so it cannot be built or launched on a PC. Kept as an
   optional second image (see Decision).
2. Intel guest under QEMU with the OpenCore bootloader. Chosen as the image
   every user can launch.
3. Commercial hypervisors. Rejected: not portable and not scriptable here.

## Decision

Provide two macOS images in one `WorkerProject` declaration:

- `macos-amd64-qemu`: the Intel QEMU image described below. It launches on any
  host.
- `macos-arm64-vz`: a native Apple Silicon guest driven by
  Virtualization.framework, restored from the IPSW retained as
  `sources/iso/macos/macos-arm64-vz.ipsw`. It exists for users whose machine
  can run it. The retained IPSW is macOS 26.3.1 (build 25D2128), so the two
  images carry different macOS releases.

**Host support is automatic and silent.** Every image request may carry a
host requirement. `macos-arm64-vz` requires macOS on Apple Silicon. On any
other host the image is left out of builds, listings and runtime selection
without a message or flag, so nobody has to know it exists. Only an explicit
request by name for an unsupported image reports why it cannot run.

- **Acquisition is in-house.** Conjure implements Apple's recovery-image
  request itself (`macos_recovery.py`) and verifies the downloaded image
  against Apple's RSA-signed chunklist. OpenCore comes from the official
  OpenCorePkg release, pinned by version and SHA-256. No third-party
  pre-built bootloader image is used. Downloads go through Arach, which
  gained optional per-download headers for Apple's asset token.
  The offer is requested over HTTPS, but Apple's payload CDN
  (`oscdn.apple.com`) presents no valid certificate, so the payload is
  fetched over HTTP and **integrity rests on the signed chunklist alone**:
  the signature is checked against Apple's key and every chunk is hashed
  before the image is installed.
- **Pinned guest version.** One macOS release per declaration, initially
  macOS 15 (Sequoia), recorded in the declaration. Moving to macOS 26 is a
  separate change once it has been validated.
- **Provisioning contract.** The finished image has Remote Login (SSH) with a
  per-image key, Xcode Command Line Tools, and a universal2 Python. Readiness
  requires that `clang -arch arm64` builds a test program and
  `lipo -archs` reports `arm64`, in addition to authenticated SSH.
- **Launch everywhere.** The runtime selects acceleration per host: KVM on
  Linux x86-64, HVF on Intel macOS, WHPX on Windows x86-64, and TCG on every
  other combination, including all ARM hosts. TCG launches are supported but
  documented as slow. QEMU arguments specific to macOS (SMC device, CPU model,
  USB input, firmware) live in the image's `runtime/qemu.json`, not in code
  branches.
- **Build host.** Hardware acceleration (an x86-64 host with KVM) is the
  supported fast path. Emulation was measured on an Apple Silicon Mac: QEMU
  TCG boots the Sequoia recovery kernel to userland in about a minute, so a
  build there is possible but slow. The builder must say which acceleration
  it found and must not silently fall back.
- **First-boot automation** is experimental. It drives the installer and sets
  up the user and SSH through QEMU's monitor and screen captures, optionally
  creating the account from Recovery's Terminal. Screens are specific to each
  macOS version, so each automation script is tied to the pinned release.
- **Licence acknowledgement.** Apple's macOS licence permits macOS in a virtual
  machine only on Apple-branded hardware. Building on other hardware
  contravenes it. An Apple Mac satisfies the licence by itself; on any other
  host `fetch-recovery` refuses unless `--accept-apple-licence` is passed,
  and says why. Nothing enables the acknowledgement by default.

Layout follows the existing convention: the recovery image in
`sources/iso/macos/macos-amd64-qemu.dmg`, the extracted worker in
`sources/workers/macos/macos-amd64-qemu`, and the sealed archive in
`images/qemu/macos/macos-amd64-qemu.tar.xz.chunks`.

## Findings from the first runs

Recorded so the next person does not rediscover them:

- Sequoia's recovery image for board `Mac-7BA5B2D9E42DDD94` and
  `os=latest` is macOS 15.6.1 (24G90), 888,615,275 bytes, 85 signed chunks.
  `os=default` returns the board's original, much older release.
- The recovery volume is HFS+, so the OpenCore EFI needs `OpenHfsPlus.efi`;
  `qemu-img convert -f dmg -O raw` turns the image into a bootable GPT disk
  on any host.
- The sample `Kernel > Add` list must be emptied: it names kexts that are not
  shipped, and OpenCore halts on the first missing one.
- QEMU's `Haswell-noTSX` model reports stepping 1 and the kernel panics with
  `Haswell pre-C0 steppings are not supported`. The CPU needs `stepping=4`.
  The panic is invisible on screen at that stage; it was found by dumping
  guest RAM and searching for `panic(cpu`.
- `AppleIntelMCEReporter` cannot initialise on QEMU's CPU: it logs `This
  platform does not support CMCI` and `Controller failed to Init()!`, then
  its error path calls the destructor on a half-built object and the kernel
  panics. TCG has no CMCI, and the driver lives in each base system's own
  `BaseSystemKernelExtensions.kc`, so OpenCore's `Kernel > Block` and
  `Kernel > Patch` (which only reach the Boot collection) cannot touch it.
  The first attempt overwrote the driver's `start()` on the recovery disk,
  but the installer's second stage boots a different base system from
  `/macOS Install Data/BaseSystem.dmg`, which is signed by a chunklist and
  cannot be patched, and it panicked again.
- **Root cause and fix.** The reporter's IOKit personality is gated on the
  platform's `board-id`: `AppleIntelMCEInterruptController` only matches
  `Mac-F60DEB81FF30ACF6`, `Mac-7BA5B2D9E42DDD94` and `Mac-27AD2F918AE68F61`
  (MacPro6,1, iMacPro1,1, MacPro7,1). The guest was presenting `iMacPro1,1`
  because that is the board the recovery image was requested for. Presenting
  `iMac20,1` instead means the driver is never matched: no panic in the
  recovery, none in the unpatched installer base system. The recovery
  *download* board and the *presented* model are independent. The disk patch
  and the `Kernel > Patch` entry were removed, and `generate_identity` now
  refuses the three affected models.
- QEMU suspends the whole VM when the guest sleeps, and an idle Recovery does
  sleep after about 90 minutes. Disable ACPI sleep with
  `-global ICH9-LPC.disable_s3=1 -global ICH9-LPC.disable_s4=1`.
- The sample config's `prev-lang:kbd` is Russian; set it to `en-US:0`.
- A recovery disk shared by two guests needs `snapshot=on` (an IDE disk
  cannot be `readonly=on`), or the second guest fails on the write lock.
- `serial=3` sends the kernel console to the serial port and freezes the
  video console, so a still screen then says nothing about progress.
- Even without `serial=3`, the verbose kernel text stops repainting early in
  the boot; the screen shows the last frame until WindowServer starts, about
  ten minutes later under TCG. Judge progress from the serial log.
- With the OpenCore Recovery boot, Sequoia's Recovery reaches the language and
  Recovery menu in English, with Utilities > Terminal giving a root shell.
- **Input.** QEMU's monitor `mouse_move` queues *relative* motion, so it does
  nothing to an absolute `usb-tablet`; the guest enumerates the tablet and
  keyboard fine but the pointer never moves. Hot-plug a relative mouse
  (`device_add usb-mouse,bus=xhci.0`); it becomes the active mouse, and
  moving into a corner and then by `(x, y) / 0.945` lands on screen
  coordinates. The keyboard works as is. Use `ctrl-f2` to focus the menu bar,
  `Tab` to cycle Recovery's list and `space` to activate. Installer buttons
  are only reachable by `Tab` after enabling Full Keyboard Access (`ctrl-f7`),
  and the disk chooser cannot be driven by keyboard at all. A built image
  should therefore declare a relative `usb-mouse` in its runtime
  configuration instead of hot-plugging.
- `diskutil eraseDisk APFS MacintoshHD GPT disk2` from Recovery's Terminal
  formats the blank target in under two minutes under TCG.
- After the installer's first phase the guest reboots into the OpenCore
  picker and stops there; the second phase needs the `macOS Installer` entry
  chosen. The Boot Menu timeout does not apply to the first pick, so the
  builder has to press Return.
- Virtualization.framework needs the `com.apple.security.virtualization`
  entitlement in the calling binary. Unsigned, `VZMacOSRestoreImage.load`
  fails with error 10004 ("Unable to connect to installation service"). An
  ad-hoc signature (`codesign --sign -`) is enough, so Conjure can compile and
  sign its own helper with `swiftc`; PyObjC is not available and is not a
  Conjure dependency.

## Consequences

- Positive: one macOS image that any user can launch on any host and that
  produces arm64, x86_64 and universal2 binaries.
- Negative: the guest is a frozen, aging macOS release. Fresh builds need an
  x86-64 Linux machine with KVM. Automation can break when Apple changes the
  installer screens. Launching on ARM hosts is slow.
- Compatibility: additive. No existing archive, CLI flag or persisted format
  changes. `images/qemu/macos` and `sources/iso/macos` were already reserved.
- Security: only HTTPS sources, with digests or chunklists verified before use;
  no credentials in archives other than the per-image SSH key; the licence
  acknowledgement gate above.
- Validation: unit tests can run anywhere with doubles, but an end-to-end
  build can only be proven on an x86-64 KVM host. Until one has run it, the
  image must not be reported as verified.
- Rollback: remove the `macos-amd64` request from the project declaration;
  nothing else depends on it.
