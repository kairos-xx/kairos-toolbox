# `js/`

Provide monitor.test js content.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`dom-harness.mjs`](dom-harness.mjs) — Minimal DOM/browser stand-ins so monitor.js mount() + renderers run under node:test. Every element is a permissive stub: property gets return usable defaults and method calls are recorded for later dispatch.
- [`fonts.test.mjs`](fonts.test.mjs) — Verify local font registration and graceful failures in the shared monitor.
- [`inspector-sheet.test.mjs`](inspector-sheet.test.mjs) — Verify responsive native-dialog ownership without a manual focus trap.
- [`metrics.test.mjs`](metrics.test.mjs) — Measured summaries preserve scope, missing values and truthful distributions.
- [`monitor.test.mjs`](monitor.test.mjs) — Provide monitor.test mjs content.
- [`terminal-output.test.mjs`](terminal-output.test.mjs) — Retained shell text stays intact and inert while status hierarchy is added.
- [`timeline.test.mjs`](timeline.test.mjs) — Verify loaded-observation integrity and readable retained metadata.
- [`workspace.test.mjs`](workspace.test.mjs) — Shared monitor behavior remains independent of any tool or MCP server.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
