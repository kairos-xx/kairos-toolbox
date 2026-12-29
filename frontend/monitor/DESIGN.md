# District Monitor design language

This shared frontend retains District's established visual language. It has a
local documented design language (L1); no Figma library or enterprise metadata
is configured. The previous card-and-glyph composition was rejected.

## Contract

The reference concept is `artifacts/frontend/monitor/redesign/concept.png`,
interpreted alongside the user's District Activity references. Code-native
controls and records remain functional. The concept's separate request and
response JSON labels are intentionally replaced by one retained-record JSON
viewer: raw bodies are not captured.

The user's Exactus Studio action-chain panel is the primary visual reference.
Use graphite `#202325`, panel `#25282b`, raised controls `#303439`, fine
dividers `#3b4046`, text `#e3e5e8`, muted `#afb5bd`, and pale blue
`#a6cbe5` only for focus and selection. Outcomes use muted semantic accents.
Keep compact aligned rows, quiet outlined controls, and right-aligned metadata.
Typography uses 16px page/inspector headings, 14px values, 13px controls and
labels, and 12px supporting metadata. Control faces are32px inside44px targets.
Use Manrope for interface text and JetBrains Mono for identifiers and values.
Use the existing District outline SVG family, extended consistently for the
new controls. Artwork is20px in a24px slot; interactive targets are44px.
Do not use glyph icons, gradients, ornamental shadows or stat-card grids.

## Composition

A184px sidebar, single header, flat counters, one toolbar, loaded-data activity
strip, then a viewport-bounded history/inspector workbench. History gets about
64% of the content width and the inspector about36%. Rows remain the focus;
selection highlights the row and uses the tool name as the native action.
The first call must begin above280px at1440px width.

On390px screens use two-line records and a native modal inspector sheet.
Keep the first record above320px. Native dialogs provide focus containment,
Escape dismissal and focus return; no hand-written focus trap is used.
Advanced filters retain all original fields and live behind one Filters
control. Tools statistics remain available as a secondary view.

## Integrity and shared boundaries

Timeline bars count only loaded records; they do not imply complete traffic
or fabricate missing observations. Empty optional metadata is grouped under
Unavailable fields; real zero and false values remain visible. The raw
retained record stays accessible. No request/response bodies are invented.

Layout, icons, selection, timeline aggregation, metadata and native sheet
behavior belong to shared modules. MCP and hook adapters own data transport,
field lists, labels, formatting, status meaning and actions.

## Acceptance

Check390,1440,1728 and breakpoint-adjacent widths. Verify populated, empty,
no-match, stale, long-name and selected states. All original scope/filter,
pause, retained-history, metadata, JSON and hook actions remain reachable.
No accidental wrapping of times, controls or inspector tabs. Compare the
concept and rendered screenshot for hierarchy, density, typography, palette,
container model and SVG consistency, in addition to behavior checks.
