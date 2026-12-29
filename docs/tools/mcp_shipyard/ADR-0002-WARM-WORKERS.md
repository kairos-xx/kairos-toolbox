# Warm disposable workers

Cold guest startup dominates latency, especially for emulated Windows guests.
A process pause retains RAM and device state while releasing guest CPU time.
A disk snapshot alone does not retain the running operating system.

Use a bounded pool of prepared, paused workers. Claim each standby worker only
once, bind it transactionally to its authenticated tenant, resume it, and destroy
it after that lease. Never return a used tenant environment to standby. The
provider-neutral lease registry owns standby expiry, capacity and cleanup.
VM-specific suspend/resume stays in Conjure. Unsupported providers fail closed.

This avoids cloning guest random-generator state, SSH sessions or tenant secrets
from a running tenant. Standby preparation installs only operator-approved
artifacts, before issuing any agent access credential. Standby identifiers and
internal ownership are not agent capabilities. Resume rechecks the approved
profile, process identity and deadline; concurrent claims must have one winner.

Paused processes retain their memory allocation. Standby is opt-in and bounded
by the same worker capacity and lifetime limits as active leases. Durable RAM
migration templates may later reduce idle memory, but require matching machine,
CPU, device, firmware and QEMU versions, integrity-checked private state files,
and explicit entropy/identity handling. They are not interchangeable with disk
snapshots and are not claimed by this change.

Rollback disables prewarming and destroys remaining standby workers through the
normal ownership-checked cleanup path. Existing active leases remain unchanged.
macOS guest execution remains deferred by the user's instruction.


The SQLite lease registry upgrades schema version 1 to 2 transactionally without
rewriting or deleting existing rows. Version 2 adds the `standby` lifecycle state
and a conditional ownership-transfer operation. Older readers reject version 2.
For rollback, stop the service and destroy all standby workers using version 2
before restoring a version 1 backup; no automatic downgrade is performed.

Operator code calls `EnvironmentBroker.prewarm(profile="sealed", seconds=900)`
or the underlying `EnvironmentLeases.prewarm` API.
The normal `create(owner=..., profile="sealed")` path consumes an unused matching
standby first. It still works with cold creation when the pool is empty. No new
agent-accessible prewarming endpoint or automatic memory allocation is enabled.
