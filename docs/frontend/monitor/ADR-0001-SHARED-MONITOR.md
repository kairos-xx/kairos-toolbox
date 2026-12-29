# Shared monitor with domain adapters

The monitor's canonical source is `frontend/monitor/web`. District Activity's
existing visual language remains the reference. A reusable interface must not
make an MCP server, a hook provider, or District itself own shared presentation.

Shared modules provide stable history selection, grouped metadata inspection,
local font loading, and responsive record/inspector layout. Adapters supply
record identities, transport, field groups, labels, status meanings and actions.
The MCP adapter lives in `js/mcp/`; it queries District's authenticated statistics
and retained-history endpoints. The generic inspector does not fetch data or
execute commands. It writes values as text, including JSON and error messages.
The `js/hooks/panel.js` adapter connects District's existing Hooks screen to
these same primitives. It projects an explicit field allowlist from session
snapshots, preserves selection, and supplies Hook, Context and Resources
sections. Session controls remain owned by District. Raw hook payloads and
results are not captured by this adapter; its notice states that boundary.
Shared behavior tests also exercise event and result field configurations.

The existing process prototype (`index.html` and `js/monitor.js`) remains a
fixture, not a source of live MCP or hook measurements. Its process-specific
charts are not projected onto protocol calls. Moving the live process view onto the shared primitives remains a separate
integration step.

District mounts shared static files at `/monitor-assets`. `/mcp/dashboard`
retains owner authorization; moving static presentation does not grant access
to history. Source checkouts resolve the canonical frontend directory. Release
builds stage these same bytes under `district/web/monitor`, including fonts and
adapter modules, so installed wheels and rebuilt source archives do not need
the repository tree. There is no maintained second copy of the monitor source.

This changes internal asset locations, preserving the public dashboard URL and
backend API contracts. The shared UI keeps server-provided redaction: it does
not manufacture request/response bodies or recover data absent from history.
Storage limits remain owned by the backend. The history list loads retained
calls by default and preserves selection across refreshes and counter resets.

Rollback requires restoring the previous dashboard assets and their server
route together; no persisted schema or user history needs migration.
