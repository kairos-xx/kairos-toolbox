# Conjure container-like workers

Conjure treats QEMU archives and Docker archives as immutable worker images.
Each `run` creates an isolated disposable instance, waits until it can execute
commands, and returns connection metadata. Image preparation and worker state
live under one images root; the project declaration at
`tools_pipelines/conjure/utm_qemu_export.py` defaults that root to
`artifacts/tools_pipelines/conjure/images`.

## Lifecycle

```bash
python tools_pipelines/conjure/utm_qemu_export.py build-project
python tools_pipelines/conjure/utm_qemu_export.py run linux-arm64
python tools_pipelines/conjure/utm_qemu_export.py run linux-amd64 --name build-1
python tools_pipelines/conjure/utm_qemu_export.py run windows-arm64
python tools_pipelines/conjure/utm_qemu_export.py run linux-arm64 --backend docker
python tools_pipelines/conjure/utm_qemu_export.py use linux-arm64 --name build-1
python tools_pipelines/conjure/utm_qemu_export.py exec build-1 "python --version" --json
python tools_pipelines/conjure/utm_qemu_export.py upload build-1 ./input.txt /tmp/input.txt
python tools_pipelines/conjure/utm_qemu_export.py download build-1 /tmp/result.txt ./result.txt
python tools_pipelines/conjure/utm_qemu_export.py snapshot build-1 before-upgrade
python tools_pipelines/conjure/utm_qemu_export.py restore build-1 before-upgrade
python tools_pipelines/conjure/utm_qemu_export.py logs build-1
python tools_pipelines/conjure/utm_qemu_export.py inspect build-1
python tools_pipelines/conjure/utm_qemu_export.py stop build-1
python tools_pipelines/conjure/utm_qemu_export.py rm build-1
python tools_pipelines/conjure/utm_qemu_export.py ps
python tools_pipelines/conjure/utm_qemu_export.py images
python tools_pipelines/conjure/utm_qemu_export.py prepare linux-arm64
```

Running the project pipeline with no arguments is equivalent to
`build-project`: it builds the exact `PROJECT` declaration through Conjure.
The other commands operate on the resulting saved workers and images.

Use `-o PATH` on any lifecycle command to select another images root. Use
`run --ssh-key PATH` to supply a Docker public key or a QEMU private identity
when the archive was built with an external public key.

`stop` preserves the overlay, logs, and state so the stopped worker remains
inspectable. `rm` removes the container or disposable QEMU files. It never
deletes the prepared base image or archive. QEMU shutdown first executes the
guest shutdown command over SSH, then uses bounded TERM/KILL fallbacks only for
the QEMU process recorded as owned by the worker.

`prepare IMAGE` extracts and verifies one QEMU image's base without starting a
worker, like `docker pull`. A base that still matches its archive by content is
kept, and only its recorded archive location is refreshed, so moving an archive
never forces a multi-gigabyte re-extraction. Sealing flattens a provisioned
worker into the cached base, so `build-project` records that base as current
for the final (partitioned) archive once it exists; the next worker starts
from it without extracting again.

`use` is the idempotent call for automation: it creates a missing worker,
returns an already-running worker, or starts a stopped worker while preserving
its overlay/container state. `exec --json` returns captured command, status,
stdout, and stderr. `upload` and `download` use SCP for QEMU and `docker cp`
for Docker. Snapshots are offline internal QCOW2 snapshots for QEMU and
exported `docker commit` images for Docker; both backends support `restore`.

## Declarative image projects

`WorkerProject` is the production image-builder contract. A caller declares
QEMU registry/direct-download sources, Docker architectures, required SSH and
Python capability, bootstrap identity when a source image needs one, and the
destination. `build_project()` owns acquisition, export, provisioning, key
rotation, verification, snapshotting, and sealing. Test or application code
does not reproduce those mechanics.

Network acquisition is delegated to Arach's `DownloadManager`. Conjure submits
the complete pending image set so downloads run concurrently, then verifies
and converts the results. There is no sequential fallback hidden in Conjure.

`ConjureBowman` turns a `MachineRef(image, name, backend)` and `MachineAction`
into an expiring HMAC-signed `conjure://` call to action. Validation consumes a
nonce before dispatch, so forged, expired, target-mismatched, and replayed
machine actions do not reach the worker runtime. Bowman represents and
authorizes machines/actions; Conjure performs the actual lifecycle operation.

The project pipeline writes provisioned QEMU archives to `images/qemu/<os>` and
Docker archives to `images/docker/<os>`. Worker state, snapshots, and the
shared SSH key pair live beside the images root rather than inside it:
`sources/workers/<os>/<image>-<backend>`, `sources/snapshots`, and `keys`.
The generated Docker build context is written to `sources/docker/<os>`. Every
images root uses this one layout, so an alternative root created with `-o PATH`
needs its parent directory to be writable.

## Partitioned archives

`WorkerProject.archive_chunk_size` partitions every generated QEMU and Docker
archive after provisioning. The pipeline declaration uses 64 MiB chunks. A
complete archive such as `linux-arm64-qemu.tar.xz` becomes a directory named
`linux-arm64-qemu.tar.xz.chunks` containing an ordered manifest and files named
`chunk-000000`, `chunk-000001`, and so on. The manifest records the original
filename, complete size and SHA-256, plus the size and SHA-256 of every chunk.

Conjure validates the complete chunk set before use. QEMU extracts directly
from the continuous chunk stream without recreating the multi-gigabyte XZ
file. Docker requires a filename for `docker load`, so Conjure reconstructs
that TAR in a temporary directory, loads it, and removes the temporary file.
Configure that mount/reconstruction root with
`[tool.conjure.archives].temporary_directory`, `--archive-temp-dir` on `run`
and `use`, or `WorkerRunOptions(temporary_directory=...)`. Project builds use
`WorkerProject.archive_temporary_directory` for chunk staging.
Existing whole `.tar.xz` and `.tar` archives remain supported. Sealing a worker
that came from chunks preserves its original chunk size and atomically replaces
the chunk set.

The public `ChunkedArchive` and `partition_archive` APIs can partition an
existing archive independently:

```python
from pathlib import Path

from tools.conjure import partition_archive

partition_archive(
    archive=Path("linux-arm64-qemu.tar.xz"),
    chunk_size=64 * 1024 * 1024,
    temporary_directory=Path("/Volumes/fast-temp"),
)
```

## Image and cache layout

New QEMU exports use this portable layout:

```text
linux-arm64-qemu/
├── manifest.json
├── disk/
│   └── base.qcow2
├── firmware/
│   ├── code.fd
│   ├── vars.fd
│   └── firmware-config.json
├── cloud-init/
│   ├── meta-data
│   ├── user-data
│   └── seed.iso
├── runtime/
│   └── qemu.json
└── ssh/
    └── id_ed25519
```

`runtime/qemu.json` records the guest architecture, QEMU executable name,
machine, memory, CPUs, acceleration policy, disk format and interface,
firmware, network device, guest SSH port, SSH user, identity, readiness
command, and readiness timeout. Host QEMU binaries and acceleration drivers
are deliberately not archived.

Three optional fields let an image describe hardware QEMU needs to be told
about. All are ignored when absent, so existing archives launch unchanged:

- `cpu`: an explicit QEMU CPU model such as
  `Haswell-noTSX,stepping=4,vendor=GenuineIntel`. Without it the runtime uses
  `host` under HVF or KVM and `max` under TCG.
- `tcg_options`: options appended to the `tcg` accelerator only, for example
  `thread=multi`. They are never applied to HVF or KVM.
- `extra_args`: a list of QEMU arguments appended after the disks, in order.
  `{base}` expands to the extracted image directory, so an image can attach
  its own bundled files (for example an OpenCore EFI folder). Items that are
  not strings are dropped.

The macOS image uses all three: an Intel CPU model with a fixed stepping, a
multi-threaded TCG, and extra arguments for the Apple SMC device, USB keyboard,
tablet and relative mouse, and its bootloader disk.

The first QEMU `run` extracts the archive into
`sources/workers/OS/IMAGE-qemu/base` through a temporary staging
directory. Later runs reuse
that prepared base. Every instance receives a QCOW2 overlay with an explicit
backing format and, when present, its own writable UEFI variables file. The
base disk and firmware templates remain unchanged. Version-one archives with
the earlier `assets` manifest remain supported.
When a version-one archive contains UTM's non-pflash NVRAM file, Conjure uses
the variables template installed with the host QEMU package; version-two
archives always bundle their matching template.

Legacy Vagrant images that omit cloud-init must already contain the manifest's
SSH public key. If such an image only contains its published bootstrap key,
provide the matching local private identity with `run --ssh-key` for diagnosis
and use `rekey` plus `seal` to rotate that credential into a rebuilt archive.
Bootstrap identities are caller-supplied inputs and are not downloaded or
embedded by Conjure.

Windows images can instead be built directly from official installer ISOs
with `WindowsIsoSource`. The unattended XML and first-logon PowerShell are
external files under `tools/conjure/templates/images/windows`, and callers may replace
either path through `WindowsBuildOptions`. The resulting archive contains the
installed immutable QCOW2 base, its installed UEFI variable store, OpenSSH,
Python, and the matching image identity. Runtime attaches Windows disks as
explicit NVMe devices and chooses an inbox-compatible emulated network device.

## Runtime and performance

Matching macOS guests use HVF, matching Linux guests use KVM when `/dev/kvm`
is available, and other combinations use TCG emulation. QEMU user networking
forwards a free loopback host port to the manifest's guest SSH port. Readiness
requires both an SSH banner and a successful authenticated readiness command.

Cold QEMU workers still boot a complete operating system. Keep Python, SSH,
and build dependencies in the base image, and disable unnecessary guest
services for lower latency. Saved VM-state restoration is intentionally not
part of the portable contract because QEMU state is tied to host and QEMU
versions.

## Trust boundaries and recovery

- Archives are local trusted build inputs. Extraction uses Python's safe tar
  data filter, and manifest paths must remain inside the prepared image root.
- Image and worker identifiers cannot contain path separators or traversal.
- State writes are atomic. Runtime deletion and serial-log reads are confined
  to the worker's managed `instances` directory.
- Generated private keys are image credentials. Protect archives and prepared
  caches as secrets. To keep a private key outside an archive, build with an
  external public key and provide the private identity at `run` time.
- Failed QEMU or Docker starts remove the new disposable instance. Serial logs
  are retained when available for diagnosis; no successful state is written.
- An interrupted first extraction leaves no accepted base. The next run
  removes the incomplete derived cache and prepares the archive again.

Concurrent first launches extract into independent staging directories; one
atomically installs the prepared base and the others reuse it. Independent
instances may then launch concurrently.
