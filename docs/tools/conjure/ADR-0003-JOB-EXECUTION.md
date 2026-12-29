# ADR 0003: Sandboxed job execution, queue and distributed backend in Conjure

Status: accepted; implemented as library modules (see Verification)

## Context

A standalone package, `docker_job_server` (phases P0 to P4), shows how to run
ZIP-submitted code in locked-down Docker containers and scale it from one host
to several. Conjure already owns Docker and QEMU workers, sealed image
archives and the provisioning pipeline around them, but it has no notion of a
*job*: a unit of untrusted work with an owner, limits, logs and artifacts.

The decision, taken with the project owner, is to bring the package's ideas
into Conjure as new capabilities rather than ship it as a second tool. All four
areas are in scope: safe container execution, queueing and leases, the
distributed backend (PostgreSQL plus S3-compatible storage) and operations
features (telemetry, metrics, backup, webhooks, client).

## Decision

Implement in phases. Each phase is usable alone, fully tested, and leaves the
single-host behaviour unchanged when later phases are not configured.

1. **Safe execution (this phase).** Credential and scope model with only
   hashed secrets retained; digest-pinned image policy; bounded, streaming
   extraction of container output into a quota-checked tree with SHA-256
   digests; disk-backed artifact archives that re-verify every file. Next in
   this phase: hardened `docker run` argument builder (non-root, no network,
   dropped capabilities, read-only root, bounded tmpfs, CPU/memory/PID limits)
   and ZIP input validation.
2. **Queue, scheduling and leases.** A job store with priorities, idempotency
   keys, retries only for infrastructure failure, absolute log cursors with
   retention, and worker leases with fencing tokens so several workers share
   one queue. Capacity-aware placement (CPU, memory, architecture).
3. **Distributed backend.** PostgreSQL for job, lease and log coordination and
   S3-compatible object storage for payloads, shared files and artifacts, so
   an API and its workers need no shared filesystem. Both must be configured
   together; otherwise the local backend applies. The store is a protocol with
   a local implementation first so the distributed one is a drop-in.
4. **Operations.** OpenTelemetry spans, Prometheus-format metrics,
   backup/restore with integrity checks, signed webhooks and a typed client.

## Adaptations to this repository

- Calls pass keyword arguments, constants live in `@final` `Constants`
  classes, and nothing is suppressed; the source package follows none of these.
- Dependencies stay optional. `boto3` and a PostgreSQL driver are imported
  only by the distributed backend and are never required for local use.
- Names follow Conjure's flat module layout (`job_*.py`).

## Consequences

- Positive: Conjure can run untrusted jobs on any Docker host and, in phase
  3, across hosts, reusing its existing Docker plumbing.
- Negative: a large surface. Phases 2 to 4 each need live infrastructure
  (Docker, PostgreSQL, an S3 endpoint) to be proven; unit tests with doubles
  cannot establish container-level or multi-host behaviour. Until a phase has
  run against real services it must not be reported as verified.
- Security: Docker access is privileged on the host and containers are not a
  sufficient boundary for hostile multi-tenant workloads. The webhook sender
  remains exposed to DNS rebinding unless used behind an egress allowlist.
- Rollback: each phase is additive; removing its modules restores the prior
  behaviour.

## Implementation

| Phase | Module | Role |
| --- | --- | --- |
| 1 | `job_security.py` | Hashed credentials, scopes, digest-pinned images |
| 1 | `job_artifacts.py` | Quota-checked tar extraction, SHA-256 manifest, ZIP |
| 1 | `job_sandbox.py` | Hardened `docker run` argument builder |
| 1 | `job_zip.py` | Submission ZIP validation without extraction |
| 2 | `job_store.py` | Queue, priorities, idempotency, fenced leases, retries, log cursors, placement |
| 3 | `job_store.py` | PostgreSQL dialect (`open_postgres_store`, `SKIP LOCKED`) |
| 3 | `job_blobs.py` | Local and S3-compatible blob stores (client injected) |
| 4 | `job_ops.py` | Prometheus text, tracing hook, signed webhooks, backup/restore |
| 4 | `job_client.py` | Typed client over an injected transport |

## Verification

Unit tests cover every module with doubles and real subprocess/SQLite where
possible (see `tests/tools/conjure/test_job_*.py`). Not yet verified, and not
to be reported as verified until run for real:

- The sandbox flags against a live Docker daemon.
- The PostgreSQL dialect against a live PostgreSQL server. The tests prove
  placeholder translation, the `SKIP LOCKED` clause and commit/rollback
  through a SQLite shim, not PostgreSQL's concurrency semantics.
- `S3BlobStore` against a real S3 endpoint.
- OpenTelemetry export against a collector.
- The worker's `SubprocessExecutor` against a real Docker daemon.

Also implemented: `job_worker.py` (lease, sandbox, log streaming under the
fencing token, artifact collection only on success, container removal),
`job_api.py` (authenticated REST handler plus an `http.server` binding, tested
end to end with the typed client over loopback) and `deliver_webhook` in
`job_ops.py` (address policy, signature, bounded retries via an injected
`post`).

Not built or not wired: a command-line entry point that starts the API and
worker together, a periodic sweep that expires stale logs and artifacts, and a
real HTTP sender for `deliver_webhook` (the function takes the sender as a
parameter). TLS termination is expected in front of `serve`; it listens in
plain HTTP.
