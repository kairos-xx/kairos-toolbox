# Demo telemetry

`demo.json` contains synthetic MCP calls, hook and shell snapshots, resource
samples, and command history for the read-only monitor preview. It contains no
captured user sessions or credentials. Fixed timestamps make checks repeatable;
the preview does not imply these observations were collected live.

The fixture is loaded only by `../preview.mjs`. Production adapters continue to
read their authenticated services and never fall back to mock data.
