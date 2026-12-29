# ADR 0001: Agent-session environments supervised over District

Status: proposed; the job, progress, result, cancel and monitor layer it
builds on is implemented but untested (see Verification)

## Context

### Invitation replay persistence (2026-11-01)

Bowman signatures authenticate short-lived environment invitations. Consumed
request identifiers now live in `invitation-nonces.sqlite3` under the broker
data root, shared by broker processes. A unique primary key makes redemption
atomic; restarting the broker does not reset replay protection. The ledger
has SQLite schema version 1, initializes existing installations additively,
and refuses unknown versions without downgrading them. Entries are retained
for at least the configured invitation lifetime and pruned on consumption.

The protected assets are tenant environments and their access routes. A
caller may copy, alter, race, or replay an invitation, including across a
broker restart. Signature and audience validation precede nonce consumption;
tenant authorization precedes consumption so a foreign tenant cannot burn
another tenant's invitation. The database stores nonce identifiers and times,
never invitation URIs or credentials. Protect the data root from untrusted
writers: deleting the ledger removes replay evidence. Database errors fail
closed. No network access is needed for this mitigation.

An in-memory store was simpler but lost evidence on restart. Persistent
storage adds a local transaction per redemption. Rollback to an older broker
retains the additive database but loses this protection; revoke outstanding
invitations before such a rollback. Direct access, explicit revocation, and
interactive relay remain separate pending work.

`exactus_mcp` started as a run-per-container service: one uploaded archive
becomes one queued job, one fresh `docker run`, one result. The project owner
changed the model:

- Each **agent session** is one long-lived, sandboxed **environment**. Jobs
  are posted into it and results received while the environment keeps its
  state (workspace, caches, installed dependencies).
- The environment is created **automatically** by detecting the agent type
  and session id, the way District's agent hooks already attribute shells.
- The **District shell is the only shell in the container.** A **job is a
  command executed on that District** with its output read back, and the
  District is shared with a **supervisor that may be outside the local
  network**. SSH access for the agent is a later step.
- Network, lifecycle and concurrency are not hard-coded. They are set by an
  **agnostic, mutable, role-controlled contract** following Bowman's policy
  model, and can be revoked.
- After a service restart an environment is **re-attached if the agent
  session is still alive**.

## Decision

1. **Environment = (owner, agent, session id) -> one container running
   District.** Created idempotently by a District session hook on
   `SessionStart`, destroyed by `SessionEnd` or by contract expiry.
2. **A job is a command run through the environment's `district-lite`.**
   The broker sends the argv over the lite supervisor channel and reads
   status, exit code and output back; command history is kept by the
   broker's job store. The queue, progress (`@activity.json`), result JSON, log cursors,
   cancel and monitor already built for run-per-container are kept; only the
   executor changes from `docker run` to "exec on the environment's District".
3. **The container keeps `--network none`.** The supervisor never connects
   to the container. It talks to the **broker** (this service, over HTTPS and
   WebSocket, authenticated with Bowman-signed credentials), and the broker
   reaches District inside the container through `docker exec` or a
   bind-mounted unix socket. "Outside the local network" is solved at the
   broker, using Charter's existing exposure, not by giving the sandbox an
   outbound tunnel.
4. **The contract is data.** A Bowman envelope (signed, expiring,
   revocable, delegable) carries: network mode, command allow-list, folder
   roots, write/exec permission, concurrency, idle and absolute lifetimes.
   Roles map to who may change it. Defaults are the strictest the sandbox
   supports, matching District's tunnel policy (network, elevation and device
   access denied by default).
5. **SSH is a broker feature.** The broker proxies an interactive
   `docker exec` PTY to the authorized agent; no `sshd` enters the image.

## Backend contract: Conjure, not Docker

The environment is a Conjure worker, never a raw `docker` call. Conjure's
`LocalRunner`, `DockerRunner` and `QemuVm` share one contract (`start`,
`run`, `upload`, `download`, `close`, `is_running`), so the same broker runs
an environment on Docker today and on a VM or the local OS later. Images are
declared with Conjure's `WorkerProject` (`DockerImageRequest` already names
the `exactus-python-ssh` family, which also supplies the SSH access planned
later) instead of a Dockerfile in this package. The broker therefore never
reads a job's files through a host bind-mount, which only Docker could
offer: it goes through `runner.run` and `runner.download`.

## Jobs are files in the environment

`district-lite job start|stop|status` (implemented, in
`tools/district_lite/jobs.py`) runs one argv command as a detached process
group and keeps its state in `<workspace>/.district/jobs/<id>/`:
`output.log` (stdout and stderr interleaved), `exit.json` (written last,
atomically), `runner.pid`, `child.pid`. Consequences: no long-lived channel
to keep alive, a broker restart loses nothing, and a `lost` state reports a
runner that died without recording an exit (for example after a container
restart).

## Tensions found while reading the code

- **Mutable network cannot be done in place.** A container started with
  `--network none` cannot later gain a network. A contract that may grant
  network access later requires the environment to start on a user-defined
  network with egress controlled outside the container, or to be recreated
  from its persistent volume. Proposed: start on a restricted user-defined
  network whose egress is closed by default, and open or close it by
  connecting and disconnecting.
- **`district-lite` is the shell; its supervisor channel is missing.**
  It is the standard-library, single-file shell this design wants inside
  the container. Today it opens a local shell tagged with `DISTRICT_ID` and
  an optional `DISTRICT_HOST` route, and its `Receiver` forwards argv
  commands from a receiver to a District host
  (`/api/tunnel/v1/{session}/command`). Nothing yet runs a command *in* the
  container on a supervisor's behalf and returns stdout, stderr and the exit
  code; its README marks that tunnelling as reserved. That channel is the
  new work. Proposed default: lite serves it on a unix socket inside the
  bind-mounted environment volume, which the broker reads, so the container
  stays offline. A contract may instead allow lite to dial out to exactly
  one supervisor endpoint (the `dlh1.` host token already encodes the
  route), which needs egress to that endpoint.
- **Cancel did not kill.** Run-per-container cancel only changed the queue
  row while `docker run` kept going. Fixed by `Supervisor.kill`; in the
  environment model cancel becomes "interrupt the District command".
- **Persistence is per-session, not per-job.** The workspace volume must
  outlive any single command and be removed with the environment, not with a
  job. Per-run `0o777` upload directories do not fit; a per-environment
  volume owned by the sandbox user does.
- **Re-attach needs a liveness source.** District already tracks agent
  session start and end through its hooks; the broker should ask District
  whether the session is alive instead of inventing a second heartbeat.

## Phases

1. Job, progress, result, cancel+kill, monitor, telemetry and the
   REST/MCP/WebSocket surfaces over run-per-container (implemented, to be
   re-based on environments; `Supervisor` shells out to `docker` and must
   move onto the runner contract).
2. `district-lite job` (implemented and tested). Environment entity and
   storage, hook-driven auto-create, per-environment volume, a runner-based
   executor that starts, follows and kills jobs through lite.
3. Public exposure of the broker through Charter and Bowman-signed
   invitation URIs redeemed for scoped grants, so a host or agent on another
   public network can attach.
4. Bowman contract, role checks, mutable network, lifetime reaper.
5. Re-attach on restart; SSH proxy.

## Consequences

- Positive: state survives between jobs; one execution model shared with
  District's own agents; the sandbox boundary does not widen to reach a
  remote supervisor.
- Negative: a larger image, and a long-lived container that accumulates
  state and attack surface compared with one-shot containers.
- Security: Docker access is privileged on the host. A persistent
  environment shared by many commands is a weaker boundary than a container
  per job: one compromised command can tamper with everything later jobs in
  that session read. Treat an environment as one trust domain per agent
  session, never across sessions or owners.

## Verification

Phase 1 (`mcp/`) has passed static analysis only (`exactus --lints`: 0
findings); it has no tests and has not run against Docker. In phase 2,
`district-lite job` is covered by 12 tests that run real detached
processes (start, interleaved output, exit codes, timeout, process-group
stop, SIGTERM-ignoring commands, unsafe input). Everything else is not
implemented.
