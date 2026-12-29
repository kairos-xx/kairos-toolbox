# `monitor/`

Shared monitoring interface with domain-specific adapters.

Canonical assets live in `web/`. Shared modules own record selection,
metadata inspection, fonts and responsive workspace layout. The `js/mcp/`
adapter supplies protocol fields, filters and the host's authenticated API.
The `js/hooks/panel.js` adapter connects District hook sessions to the same
inspector. Keep hook, process and MCP actions in their adapters rather than
branching inside shared presentation.

District serves the MCP adapter at `/mcp/dashboard` and mounts assets at
`/monitor-assets`. Its release builder includes the canonical assets. The
process-only `web/index.html` is a fixture; static serving does not connect
that prototype to a live backend.

See [architecture](../../docs/frontend/monitor/ADR-0001-SHARED-MONITOR.md).

## Read-only demo

Run from the repository root with Node.js:

```sh
node frontend/monitor/preview.mjs --port 63382
```

Open `http://127.0.0.1:63382/` for the District interface or
`http://127.0.0.1:63382/mcp/dashboard` for MCP history and metrics.
Use `--help` for CLI help and Ctrl+C to close the server and its sockets.
The server binds only to loopback. All non-GET requests return405; no command,
share, session, shell, VM, or package installation can be created by this demo.
Console and unsupported API routes explain that the action is unavailable.

The fixture provides48 MCP calls across4 tools and3 clients,6 shell sessions,
4 hook sessions, and18 completed command runs. All identifiers and paths are
synthetic. Demo titles/branding distinguish these screens from a live service.
The preview uses only Node built-ins and does not install dependencies. It
never reads a District database, credentials, or actual session telemetry.

## Metrics and drill-down

The MCP Metrics view computes success rate over classified outcomes, nearest-rank
median/p95/p99 over measured nonnegative durations, duration buckets, and ranked
tool/client/outcome/transport breakdowns. Every total is scoped to the loaded,
filtered history (up to1,000 records), separately from server-wide counters.
Missing durations and unknown outcomes are excluded from their denominators;
measured zero durations remain valid. Click a tool, client, or outcome to open
matching history, preserving other filters. Clear filters removes every active
constraint. Breakdowns display the top12 groups and retain all groups in totals.

Hooks share the breakdown renderer and expose current sessions by agent/state,
plus reported CPU, resident memory and process totals. These describe current
snapshots rather than historical invocation counts. Unavailable measurements
must not be interpreted as measured zero.

The hook details also use the Activity specification's stat–chart–stat pattern
for CPU and resident-memory samples. Latest, peak, average and change use only
reported samples, capped at120. Invalid/missing samples break the line. These
snapshot arrays carry no timestamps, so charts explicitly say timing is
unavailable and do not claim a cursor, span, or timed history. The compact hook
command feed uses actual command start timestamps and exit statuses; secondary
copy/end controls remain under More.

## Accepted-mock workbench

`web/workbench.html` and `web/js/workbench/app.js` implement the shared desktop
workbench, separate hook registrations/executions, shell inspector, command
history, MCP records and related-identity navigation. The read-only preview
serves this workbench at `/`; `/district` retains the existing full operator UI.
Production integrations can serve the shared HTML from the mounted monitor
assets; this does not replace the existing production root entry point.

The mock-only registration/run endpoint is `/api/monitor/demo`; the UI accepts
its fixture records only when `demo` is explicitly true. Without that endpoint,
hook registrations are unavailable rather than inferred from shell sessions.
MCP history and session snapshots continue to use authenticated service APIs.
Execution and configuration mutations remain unavailable in this preview.

Cockpit charts show loaded durations and reported shell CPU/RSS samples, with
scope and timing limits visible. Related shell usage is not attributed to an
individual command. Sample gaps remain gaps. The eight concept images are the
visual targets, not proof that every proposed backend capability is available.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`DESIGN.md`](DESIGN.md) — This shared frontend retains District's established visual language. It has a local documented design language (L1); no Figma library or enterprise metadata is configured. The previous card-and-glyph composition was rejected.
- [`preview.mjs`](preview.mjs) — Serve isolated, read-only mock telemetry without connecting to District.

### Subdirectories

- [`fixtures/`](fixtures/README.md) — `demo.json` contains synthetic MCP calls, hook and shell snapshots, resource samples, and command history for the read-only monitor preview. It contains no captured user sessions or credentials. Fixed timestamps make checks repeatable; the preview does not imply these observations were collected live.
- [`web/`](web/README.md) — Provide index html content.

<!-- exactus:inventory:end -->
