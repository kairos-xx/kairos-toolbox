# Conjure project pipeline

The project declaration in
[`tools_pipelines/conjure/utm_qemu_export.py`](../../../tools_pipelines/conjure/utm_qemu_export.py)
selects the Linux, Windows, and Docker images required by this repository. It
contains configuration only; acquisition, conversion, provisioning,
snapshotting, sealing, and runtime lifecycle operations belong to
[`tools/conjure`](../../../tools/conjure/README.md).

## Build contract

Run the declaration directly to build all configured images:

```bash
python tools_pipelines/conjure/utm_qemu_export.py
```

The explicit equivalent is:

```bash
python tools_pipelines/conjure/utm_qemu_export.py build-project
```

A build resumes instead of repeating work. Installing Windows takes hours,
so when the complete whole archive (`<name>-qemu.tar.xz`) already exists, which
only happens between installation and partitioning, `build-project` skips the
installation and goes straight to provisioning. A guest proves SSH with its own
`ssh_check_command` (`true` by default, `cmd /c exit 0` for Windows), and a
failed provisioning run always removes its disposable worker.

Build only some images by repeating `--image` with a declared name
(`linux-arm64`, `linux-amd64`, `windows-arm64`, `windows-amd64`, or `docker`
for the Docker family); an unknown name fails and lists the valid ones:

```bash
python tools_pipelines/conjure/utm_qemu_export.py build-project --image windows-arm64
```

Conjure resolves the registry sources and submits each pending download set to
Arach's concurrent download manager. QEMU guests are booted, checked for SSH
and Python, snapshotted, and sealed as immutable archives. Docker images are
built for the declared architectures with Python and SSH already installed.

The Windows declarations use the ISOs under `sources/iso/windows/`. Conjure
verifies each ISO digest, selects the declared WIM index and locale, creates a
disposable NVMe QCOW2 disk, and performs unattended setup. Windows Setup and
first-logon provisioning are rendered from external assets:

```text
tools/conjure/templates/images/windows/
├── setup/Autounattend.xml
└── provision/provision.ps1
```

The PowerShell template enables OpenSSH, installs the architecture-matched
Python installer from `installers/windows/`, installs the image SSH key, and
removes the temporary automatic-logon secret. Template paths and Windows
memory, CPU, disk, timeout, and temporary-directory settings are configurable
under `[tool.conjure.windows]`, through `build-project --windows-*` options,
or with `WindowsBuildOptions` in the Python API.

## Artifact layout

Provisioned outputs are stored outside source and test packages. Every path
below is created by running the pipeline or its benchmark. Top-level
directories follow the lifecycle: `sources` the pipeline builds from and the
workers it extracts, `installers` it fetches for guests, `images` it
produces, and `keys`. Below each, files are grouped by operating system, and
everything built for a target is named `<os>-<arch>-<backend>`
(`windows-arm64-qemu`, `linux-amd64-docker`).

```text
artifacts/tools_pipelines/conjure/
├── sources/
│   ├── iso/
│   │   ├── windows/
│   │   │   ├── windows-arm64-qemu.iso
│   │   │   ├── windows-arm64-qemu-drivers.iso
│   │   │   └── windows-amd64-qemu.iso
│   │   ├── linux/
│   │   │   ├── linux-arm64-qemu.iso
│   │   │   └── linux-amd64-qemu.iso
│   │   └── macos/
│   │       └── macos-arm64-vz.ipsw
│   ├── docker/linux/{Dockerfile,entrypoint.sh,.dockerignore}
│   ├── workers/{windows,linux,macos}/<os>-<arch>-<backend>/{base,instances}/
│   └── snapshots/
├── installers/
│   └── windows/
│       ├── windows-arm64-qemu.exe
│       └── windows-amd64-qemu.exe
├── images/
│   ├── qemu/{windows,linux,macos}/<os>-<arch>-qemu.tar.xz.chunks/
│   ├── docker/linux/<os>-<arch>-docker.tar.chunks/
│   └── benchmarks/<UTC timestamp>/
└── keys/
```

- `sources/iso` holds every ISO the pipeline consumes, grouped by operating
  system and named after the image it builds. The virtio-win driver ISO used
  by the Windows ARM64 image is stored as `windows-arm64-qemu-drivers.iso`.
  The Linux files are the Ubuntu 26.04 live-server installers, matching the
  Bento `ubuntu-26.04` boxes the Linux images are built from, verified
  against Ubuntu's published `SHA256SUMS`. The `macos` folder is reserved for
  the Intel macOS recovery image described in
  [ADR 0002](../../../tools/conjure/ADR-0002-MACOS-QEMU-IMAGES.md). It also
  keeps `macos-arm64-vz.ipsw` (macOS 26.3.1, build 25D2128, an Apple
  Virtualization.framework restore image for the `vz` backend). arm64 macOS
  guests are not supported, so nothing uses it; it is retained as a stored
  source.
- `sources/docker` holds the generated Docker build context (`Dockerfile`,
  `entrypoint.sh`, `.dockerignore`) for each operating system. The launcher
  script and offline README stay beside the archives in `images/docker`.
- `sources/workers` holds each extracted `base` and its disposable
  `instances`, one directory per image and backend. `sources/snapshots` holds
  Docker worker snapshots.
- `installers` holds the guest Python installers fetched by the pipeline,
  named after the image that installs them.
- `images/qemu` and `images/docker` hold finished archives only. Each
  `.chunks` directory contains ordered `chunk-NNNNNN` files and a
  `manifest.json`. A build in progress appears as
  `<name>-qemu.tar.xz.partial` beside its final location until it is
  partitioned.
- `images/benchmarks` holds one timestamped directory per benchmark run.
- `keys` holds the shared SSH key pair. The private key is ignored by Git and
  must never be committed.

macOS is not built yet. The planned image is `macos-amd64-qemu`, an Intel
macOS guest that builds arm64, x86_64, and universal2 binaries and launches on
any host; arm64 macOS guests are not supported. See
[ADR 0002](../../../tools/conjure/ADR-0002-MACOS-QEMU-IMAGES.md) for the
design, the Apple licence restriction, and why building needs an x86-64 host
with hardware acceleration. The `macos` folders stay empty until then.

Generated archives, caches, and worker state are ignored by Git.
`images/qemu`, `images/docker`, and `images/benchmarks` stay present through
tracked `.gitignore` contracts; `sources`, `installers`, and `keys` are
ignored by the root `.gitignore`. Source image bootstrap credentials remain
under the ignored `dev/images/bootstrap` tree and are never copied into
documentation or source control.

## Worker lifecycle

The same declaration is the lifecycle entry point:

```bash
python tools_pipelines/conjure/utm_qemu_export.py use linux-arm64 --name job-1
python tools_pipelines/conjure/utm_qemu_export.py exec job-1 "python --version" --json
python tools_pipelines/conjure/utm_qemu_export.py upload job-1 ./input.txt /tmp/input.txt
python tools_pipelines/conjure/utm_qemu_export.py snapshot job-1 ready
python tools_pipelines/conjure/utm_qemu_export.py download job-1 /tmp/result.txt ./result.txt
python tools_pipelines/conjure/utm_qemu_export.py stop job-1
```

QEMU workers use disposable QCOW2 overlays over immutable bases. Docker
workers use the corresponding exported image archive. `use` creates, starts,
or reuses a named worker; `restore`, `rm`, `logs`, `inspect`, and `images`
complete the container-like lifecycle.

Bowman can encode a machine and action as an expiring, signed, one-use
`conjure://` call to action. Bowman validates identity, expiry, target, and
replay protection before Conjure receives the operation. It does not duplicate
Conjure's runtime implementation.

## Provisioned-worker benchmark

Run the complete sequential benchmark across all four QEMU images and both
Docker images:

```bash
python tools_pipelines/conjure/benchmark_provisioned_workers.py
```

For every target, the runner uses Bowman-signed one-use actions to start or
reuse the worker, create a clean snapshot, upload `benchmark_payload.py`, run
it with the provisioned Python interpreter, download and verify its text
result, restore the clean snapshot, and stop the restored worker. Restoration
is also attempted after an execution or transfer failure so benchmark changes
do not remain in the guest.

Each run creates a timestamped ignored directory under
`artifacts/tools_pipelines/conjure/images/benchmarks`. It contains one verified text
file per successful target and an atomically updated `benchmark.json` report
with per-step, workflow, and total durations. Targets run sequentially so
their timings do not compete for host CPU, memory, or disk bandwidth.

Use `--target` repeatedly for a subset, `--output` for an explicit report
directory, or `--keep-running` to leave each restored worker running. Snapshot
restoration remains mandatory even with `--keep-running`.

## Archive partitioning

The declarative `PROJECT` sets `archive_chunk_size` to 64 MiB. After guest
provisioning, snapshot sealing, and Docker export complete, Conjure partitions
each generated archive and removes the redundant complete file. Results point
to directories ending in `.tar.xz.chunks` for QEMU and `.tar.chunks` for
Docker. Each directory is independently transferable and contains a versioned
manifest with ordered sizes and SHA-256 checksums.

Worker startup accepts both these chunk directories and the earlier whole
archive files. QEMU consumes a verified continuous stream directly. Docker
temporarily reconstructs its TAR only for `docker load`. Set
`archive_chunk_size=None` in another `WorkerProject` to retain whole archives,
or choose a different positive byte size to match a transfer medium.
Use `archive_temporary_directory=Path(...)` in `WorkerProject` to stage chunk
creation elsewhere. For worker reconstruction, set
`[tool.conjure.archives].temporary_directory`, pass `--archive-temp-dir`, or
construct `WorkerRunOptions(temporary_directory=...)` in the Python API.
