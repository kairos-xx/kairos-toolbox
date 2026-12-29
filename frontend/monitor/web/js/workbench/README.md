# Shared Shipyard workbench

`app.js` composes the approved graphite master/detail layouts with independent
Shells, Hooks, command, MCP and agent-overview content. It consumes authenticated
session snapshots and MCP history. Hook registration/execution fixtures are
accepted only from an explicitly marked demo response.

Selection is addressable through `#/shells?id=...`, `#/hooks?id=...`,
`#/hooks?tab=runs&id=...`, `#/commands?id=...` and `#/mcp?id=...`.
Related-record links preserve actual session, command and request identifiers.
Search and agent filters operate on the current loaded records.

Status badges share one renderer and one stylesheet, including typography,
spacing and line height. Search uses a borderless contrasting fill; a focus
outline remains visible. Sections use single dividers and flat surface tones.
Retained terminal output preserves literal text and whitespace while timestamps
and outcome tokens receive restrained emphasis.

Charts use shared gap-aware ResourceSamples. CPU/RSS histories describe the
related shell, not an individual command. Duration plots describe loaded
records, and no missing timestamps or measurements are fabricated. Native
mobile dialogs retain keyboard containment and return focus when dismissed.

The read-only preview runs with `node frontend/monitor/preview.mjs` from the
repository root. Desktop and mobile captures are retained under
`artifacts/frontend/monitor/redesign/`. Production registration APIs and
operator mutations are not supplied by the demo server.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`app.js`](app.js) — Accepted District mockups implemented as one domain-aware workbench.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
