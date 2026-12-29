# ADR 0001: Consumer-independent hook ownership

Date: 2026-11-01. Decision: extract native configuration management into Hook Shipyard.

District previously duplicated native configuration reads, writes, merging and
ownership detection across four provider modules. Cursor normalized malformed
configuration and could discard foreign fields. A second tool could not reuse
those installers without importing District's runtime and monitoring behavior.

Hook Shipyard owns provider schemas, lifecycle phase names, command registration,
versioned ownership, atomic storage and configuration inspection. District
supplies only its event selections, handlers and explicit legacy launcher flag.
The alternatives were keeping per-provider duplication or moving monitoring
handlers into the generic tool. Both would retain an unnecessary dependency
between lifecycle management and a particular consumer's behavior.

The Python API accepts multiple native commands for an independently named
owner. The CLI replaces that owner's set, lists current configuration, or removes
its recorded commands. Common phases map to native event names; payloads and
matcher semantics are not claimed to be interchangeable. The included guard
demonstrates native tool denials without any logging or monitoring.

Trust boundaries are operator-supplied executable commands, shared native agent
settings, private ownership receipts, and untrusted event JSON. Hook Shipyard never
executes commands during configuration, interpolates event payloads into shell
commands, edits trust hashes, or overrides host approval and enterprise settings.
Its guard reads bounded input and returns fixed denial text. Unsupported events,
options and explicit failure policies are rejected. Hooks remain host-level
guardrails, not a substitute for sandbox enforcement or complete tool coverage.

An exclusive creation lock serializes cooperating writers. Writes use private
temporary files, fsync and atomic replacement, preserving native file modes and
one private original backup. Ownership intent is committed before native edits;
on interruption, retries reconcile both old and desired registrations. Mixed
matcher groups retain foreign child commands. Malformed configuration, future
receipt versions, symlinks and ownership collisions refuse modification.
Non-cooperating editor writers still require coordination; stale locks after a
crash require confirmation that their writer has stopped before manual removal.
Protect backups and receipts as executable configuration and apply local
retention policy after uninstall.

Compatibility: existing District flags, event selection and handler wire formats
remain. Legacy two-argument launchers are recognized by an exact flag, not a
substring; mixed groups no longer lose foreign commands. Malformed Cursor
configuration now fails explicitly. District's release manifest installs the
independent distribution before District, and CI exercises both packages.
Uninstall removes recorded registrations, preserving unrelated configuration.
For rollback, retain the native backup and receipt, inspect differences, and
restore only intended edits; copying a whole backup may erase later foreign
changes. No live agent configuration was migrated or trusted during tests.

Validation targets native schemas and local execution contracts. Tests using
temporary roots do not establish actual execution in all five native hosts or
on every OS. Provider trust/reload, workspace restrictions and timeout behavior
must be checked in the destination application before security reliance.
