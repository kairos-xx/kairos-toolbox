# `js/`

District Activity monitor controller. Implements the responsive desktop/tablet/phone Activity screen with real DOM/ResizeObserver APIs, monochromatic 8-step heat scales, sticky tree + zoomable/scrollable timeline, finish-to-start connectors, accurate getBoundingClientRect() cursor/span scrubbing, stat-chart-stat widgets, shared-baseline overlay, and timestamped Shell I/O.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`agent-panel.js`](agent-panel.js) — Agent resource workbench composed from shared metric and sample widgets.
- [`entity-links.js`](entity-links.js) — Stable links between observed agents, District sessions and MCP records.
- [`fonts.js`](fonts.js) — Register the shared monitor's bundled typefaces.
- [`icons.js`](icons.js) — Build decorative SVG icons from the monitor's local outline sprite.
- [`inspector-sheet.js`](inspector-sheet.js) — Move a shared inspector into a native modal on narrow screens.
- [`metadata.js`](metadata.js) — Grouped metadata inspector for domain adapters.
- [`metrics-panel.js`](metrics-panel.js) — Reusable, accessible metric summaries and ranked breakdowns.
- [`metrics.js`](metrics.js) — Aggregate bounded observations without implying unobserved traffic.
- [`monitor.js`](monitor.js) — District Activity monitor controller. Implements the responsive desktop/tablet/phone Activity screen with real DOM/ResizeObserver APIs, monochromatic 8-step heat scales, sticky tree + zoomable/scrollable timeline, finish-to-start connectors, accurate getBoundingClientRect() cursor/span scrubbing, stat-chart-stat widgets, shared-baseline overlay, and timestamped Shell I/O.
- [`resource-samples.js`](resource-samples.js) — Stat–chart–stat resource widgets with explicit gaps and sample scope.
- [`selection.js`](selection.js) — Preserve a history selection across refreshed, filtered or reordered data.
- [`terminal-output.js`](terminal-output.js) — Safe, read-only terminal rendering shared by monitor consumers.
- [`timeline.js`](timeline.js) — Aggregate only loaded timestamps into a bounded, shared activity strip.

### Subdirectories

- [`hooks/`](hooks/README.md) — Adapt hook-backed session snapshots to the shared monitor inspector.
- [`mcp/`](mcp/README.md) — The MCP dashboard page: polls the statistics endpoint while the tab is visible and renders what comes back. A failed refresh keeps the figures already on screen and says so, instead of blanking the page.
- [`workbench/`](workbench/README.md) — `app.js` composes the approved graphite master/detail layouts with independent Shells, Hooks, command, MCP and agent-overview content. It consumes authenticated session snapshots and MCP history. Hook registration/execution fixtures are accepted only from an explicitly marked demo response.

<!-- exactus:inventory:end -->
