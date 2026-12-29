# ADR 0001: Immutable container-like QEMU workers

Status: accepted

## Context

Conjure needs one operational model for portable Docker and QEMU workers.
Users should select an image and execute commands without manually managing
disks, firmware, port forwarding, SSH options, or boot commands. A full copied
disk per QEMU worker is too large and slow, while modifying a shared disk would
break isolation and concurrent use.

## Options considered

1. Copy the complete virtual disk for each worker. This is simple but has high
   startup, storage, and I/O costs.
2. Boot every worker directly from one writable shared disk. This is fast but
   is not isolated and is unsafe under concurrency.
3. Keep an immutable prepared base and create QCOW2 backing-file overlays for
   each worker. This adds manifest and lifecycle management but preserves
   isolation with small per-worker state.
4. Restore a saved VM state for every launch. This can reduce boot time but is
   coupled to QEMU, CPU, device, and host versions and is not a portable image
   contract.

## Decision

Use option 3. Archives are immutable images. The first run atomically prepares
a reusable base, and each QEMU instance owns disk overlays, writable firmware
variables, a serial log, PID metadata, and forwarded SSH endpoint. Docker and
QEMU share `run`, `use`, `start`, `exec`, `upload`, `download`, `snapshot`,
`restore`, `stop`, `rm`, `ps`, `images`, `logs`, and `inspect` commands. QEMU
readiness requires authenticated SSH command execution.

Arach is the only concurrent network-acquisition mechanism used by Conjure
image batches. Conjure owns artifact verification, conversion, provisioning,
key rotation, snapshots, sealing, and runtime state. Bowman owns signed,
expiring, replay-protected machine references and calls to action; it delegates
validated operations to Conjure rather than implementing another VM runtime.

New archives separate portable image metadata from host runtime dependencies:
`manifest.json` identifies the schema and `runtime/qemu.json` defines QEMU,
firmware, network, SSH, and readiness settings. Host QEMU binaries and
hypervisor drivers are resolved at launch. Version-one asset manifests remain
readable so existing archives do not require immediate multi-gigabyte rebuilds.

## Consequences

- Base disks remain unchanged and multiple prepared workers can share them.
- Cold launches still pay guest boot cost; pooling is an optional future layer.
- `stop` preserves inspectable state while `rm` deletes disposable state.
- Cross-architecture workers use TCG and are slower than matching HVF/KVM.
- A private key embedded by the builder makes the archive sensitive. External
  public-key builds require the matching private identity at launch.
- Concurrent preparation uses isolated staging directories and atomically
  selects one completed base. Launches after preparation are independent.
- Declarative `WorkerProject` values replace procedural integration scripts;
  application/test code selects desired images and capabilities only.
- A QEMU `seal` flattens a provisioned overlay and atomically rewrites its
  archive. Docker snapshots are portable committed-image archives.

## Security and failure handling

Archive extraction uses safe tar filtering. Identifiers and manifest paths are
validated against managed roots. Runtime deletion and log reads are confined
to the instance directory. Failed starts clean their overlays and containers,
and a worker is not recorded as ready until SSH authentication succeeds.
Graceful guest shutdown is attempted before bounded process termination.

## Rollback

The compatibility facade and version-one manifest reader remain available.
Rollback consists of selecting the previous Conjure runtime while retaining
the immutable archives; disposable `workers/IMAGE/instances` data can be
removed independently. No archive or base-disk migration is performed in
place, so rollback does not require data conversion.
