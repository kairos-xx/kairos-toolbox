# `mcp/`

The MCP dashboard page: polls the statistics endpoint while the tab is visible and renders what comes back. A failed refresh keeps the figures already on screen and says so, instead of blanking the page.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`mcp.js`](mcp.js) — The MCP dashboard page: polls the statistics endpoint while the tab is visible and renders what comes back. A failed refresh keeps the figures already on screen and says so, instead of blanking the page.
- [`model.js`](model.js) — The MCP dashboard's view model: turns the server's statistics snapshot into the figures and rows the page shows. It touches no DOM, so it can be tested on its own.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
