# Application-independent MCP infrastructure

See [the host guide](../../../tools/mcp_shipyard/README.md) for the runnable example,
public contracts and current provider limitations.

`ADR-0001-HOST-BOUNDARIES.md` records ownership, trust boundaries and migration.
`HANDOFF.json` records measured acceptance and remaining implementation work.
`RELEASE-0.1.0.json` records publication, public artifact hashes and independent
installation checks for the `mcp-shipyard` PyPI distribution.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`ADR-0001-HOST-BOUNDARIES.md`](ADR-0001-HOST-BOUNDARIES.md) — Status: implemented foundation; VM execution and generic interactive access remain pending. Date: 2026-11-01.
- [`ADR-0002-WARM-WORKERS.md`](ADR-0002-WARM-WORKERS.md) — Cold guest startup dominates latency, especially for emulated Windows guests. A process pause retains RAM and device state while releasing guest CPU time. A disk snapshot alone does not retain the running operating system.
- [`HANDOFF.json`](HANDOFF.json) — Provide HANDOFF json content.
- `RELEASE-0.1.0.json` (local artifact; not included in this release) — Provide RELEASE 0.1.0 json content.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
