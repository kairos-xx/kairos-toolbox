# District Hook Shipyard integration

District's consumer-specific lifecycle handlers live here. They use
`hook_shipyard` for native configuration management and District's public services
for session recording. They do not implement another hook manager.

- `__init__.py` identifies the installed `hook.tools.district` package.
- `claude.py` handles Claude Code lifecycle events.
- `codex.py` handles Codex lifecycle events.
- `cursor.py` handles Cursor lifecycle events.
- `devin.py` handles Devin lifecycle events.
- `hook_prompt.py` renders District session instructions.
- `hook_session.py` records District hook-backed sessions.
- `artifacts/hook/tools/district/` holds distribution archives and temporary build staging.

The existing District distribution includes these handlers. Existing `district.claude`,
`district.codex`, `district.cursor`, `district.devin`, `district.hook_prompt`
and `district.hook_session` imports remain compatibility exports; all behavior
is implemented here. Native CLI flags and configuration paths are unchanged.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Connect District attribution to consumer-neutral Hook Shipyard.
- [`claude.py`](claude.py) — Bind District observation to the Claude Code hook provider.
- [`codex.py`](codex.py) — Bind District's normalized observer to the codex Hook Shipyard provider.
- [`cursor.py`](cursor.py) — Bind District's normalized observer to the cursor Hook Shipyard provider.
- [`cursor_state.py`](cursor_state.py) — Record normalized embedded-agent activity in District's session model.
- [`devin.py`](devin.py) — Bind District's normalized observer to the devin Hook Shipyard provider.
- [`hook_prompt.py`](hook_prompt.py) — Generate the session-start identity prompt through QRpen.
- [`hook_session.py`](hook_session.py) — Hook-backed sessions for agents whose shells District cannot own.
- [`install.py`](install.py) — Install or remove District observation hooks in selected native targets.
- [`observer.py`](observer.py) — Translate normalized Hook Shipyard events into District session effects.

### Subdirectories

- [`templates/`](templates/README.md) — Prompt wording is maintained here and rendered through Hook Shipyard's strict literal template renderer. Templates are packaged with the District integration.

<!-- exactus:inventory:end -->
