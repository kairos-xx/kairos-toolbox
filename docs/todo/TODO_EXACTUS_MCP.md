# TODO — MCP (Exactus environments + District MCP server)

Handoff record (AGENTS.md AGT-007), merged 2026-11-01. Only open work is
listed. Nothing is claimed done unless it says VERIFIED.

## Implementation progress — 2026-11-01

- VERIFIED foundation: `tools/mcp_shipyard` owns application-independent protocol,
  registry, payload/response, stdio and disposable-environment contracts.
  Exactus delegates protocol and tool authorization through its adapter.
- VERIFIED: 217 focused host, Conjure, District and Exactus tests passed;
  one upstream Starlette/AnyIO deprecation remains. Shared host branch-inclusive
  coverage is 97%, every host module at least 80%. Scoped Ruff and BasedPyright
  passed. These results do not establish whole-repository readiness.
- VERIFIED: generic Docker execution used the local digest-pinned Python image,
  non-root uid 65534 and NoNewPrivs=1. Nonzero exit, deadline and output overflow
  cases were exercised; no `mcp-` test containers remained afterward.
- VERIFIED: District-lite archive/bootstrap and Bowman nonce persistence are
  independent of Exactus. Broker bootstraps include the deterministic client
  SHA-256 and reject remote HTTP, credential-bearing and malformed URLs.
- VERIFIED: independent `shipyard` wheel builds and its extracted CLI runs;
  release publication and cross-platform execution are not verified.
- OPEN: hardened VM provider/templates for each target OS/architecture;
  durable generic leases; shell capability issuance/revocation and URI routing;
  Windows bootstrap; managed package installation and scoped resource exposure.
  Unsupported policy dimensions fail closed in the new Docker provider.
- OPEN: generic dashboard integration/redesign and Better Design public-preview
  acceptance. Earlier browser mechanics checks are not visual acceptance.

- VERIFIED: HTTP tests use client-level cookies; the four per-request cookie
  deprecation warnings are gone.
- VERIFIED: HTTP history authentication and all filter query parameters have
  regression coverage, including untrusted `X-Forwarded-For` origin claims.
- VERIFIED: deterministic per-call usage, `stats(recent=1)`, and the
  `district_history` MCP tool have server regression coverage.
- VERIFIED: invitation replay protection persists across broker restarts.
  The additive SQLite nonce ledger uses schema version 1 and rejects newer
  formats without overwriting their version. Restart replay and schema refusal
  have regression tests; the ADR records the security boundary and rollback.
- NOT COMPLETE: unchecked acceptance criteria below remain open. Invitation
  revocation and maximum-age/session-end policy have regression coverage;
  that does not establish interactive data-plane revocation, direct publishing,
  policy queues, all-OS sandbox enforcement, or release completion. Existing
  routes/invitations were already implemented; section 3's heading must not be
  read as evidence that they are absent.

## Done (VERIFIED, do not redo)

- Exactus: environments, jobs, results and artifacts, REST + MCP + WebSocket,
  maire `install|uninstall|list`, `stage` payload, real Docker e2e (16/16).
  Scoped lints, docs, kwargs_typehints and readme PASS; coverage PASS
  (every MCP module >= 80%, package 91%).
- District MCP server: stdio + Streamable HTTP, tools, resources, prompts,
  read-only profile, `district --mcp-token`, owner-only `/mcp/dashboard`.
- Telemetry: counters, histograms, Prometheus, bounded audit log, usage
  (CPU, RSS), origin, `HistoryQuery` (18 telemetry tests pass).
- Exactus base64 GET submission, `environment_access` links, District-lite
  preset client.
- Last full regression: 940 passed. It predates the usage/origin/history work.

## 1. Tests owed (backend exists)

- `mcp_server`: usage fields per call; `Payload` / `_detail`;
  `district_history` tool; `stats(recent=...)`.
- `mcp_http`: origin over HTTP (peer, kind, user agent); `X-Forwarded-For`
  recorded but never trusted.
- `/api/mcp/history`: every filter (tool, outcome, client, origin, peer,
  session, text, since, limit) and its auth.
- Adversarial: hostile upload paths (`..`, absolute, symlink), malformed
  shell JSON, huge logs, concurrent `ensure` races, `set_policy` during a
  job, broker restart mid-job, vanished container, injected clock for idle
  reap, invitation tamper/expiry/replay.
- Contract tests for REST/MCP schemas and the sqlite format (schema
  versioning, fresh init and upgrade, AGT-014).
- Real-Docker tests behind an explicit marker (reuse `docker_smoke.py`).

## 2. District MCP dashboard (requested, not started)

Files: `tools/district/web/mcp.html`, `css/mcp.css`, `js/mcp/model.js`,
`js/mcp/mcp.js`.

- CPU and origin columns in the recent-calls table.
- Expandable detail row per call: payload metadata, usage, origin, trace id,
  command preview (only when `history_days > 0`).
- Search and filters backed by `/api/mcp/history`.
- Interactive timeline (brush a window, click a bucket to filter).
- Model and JS tests in `tests/tools/district/js/mcp.test.mjs`.
- Only existing `--semantic-*` aliases; no new tokens.
- Better Design checks owed: `inspect-spacing` (never completed; 1728 not
  measured), `get-review-rules`, `check-comprehension`.

## 3. Exactus data plane and security (not built)

- Relay endpoint (host process streaming into the sealed container, works
  with `--network none`) and direct route (only when policy opens a network
  and publishes a port; bind address, port allocation, conflicts).
- Enforce `shell_owner` (`host` for relay/both, `environment` for direct).
  Today it is stored and role-gated only.
- Route advertisement: loopback, then LAN, then Charter public fallback.
  Same-network detection from the agent source address vs host interface
  subnets; never trust a client-supplied claim for security decisions.
- Bowman-signed invitation URI via `SignedURIManager`: sign `{env_id, routes,
  shell_owner, expiry, nonce}`, short TTL, single audience, replay
  protection, revocation list. Test across networks with Charter.
- Threat model (AGT-009) before shipping: assets, trust boundaries, attacker
  capabilities, abuse cases, mitigations.
- Recommended for `--network none`: thin host relay; direct only when the
  policy opens a network.

## 4. Exactus concurrency, lifecycle, policy

- Per-environment serial queue (conjure `Capacity.arch="env:<id>"` with lease
  heartbeats) and `max_jobs`.
- Policy dimensions: network (none/bridge/allow-list), lifecycle (idle
  timeout, max age, destroy on session end), concurrency (`max_jobs`, queue
  depth), role mapping following bowman policies; audit every change.
- Job timeout in the shell and from the broker; `lost` state after container
  restart; log retention/rotation bounds (AGT-012).
- Document idempotency of `ensure`, `stop`, `destroy`.
- Maire: reversible service start/stop action, settings-file action,
  data-root creation (never deleted on uninstall without an explicit flag).

## 5. Gates not run on the final tree

- Bare `exactus` was deliberately not run (see caveats). Run scoped audits
  instead, then the full regression: `tests/tools/district`, `tests/mcp`,
  JS tests, maire, charter.
- `performance` tool never completed (greenlet crash, then 22 min stall in
  the browser-driven audit). Rerun with `exactus --tool performance`.
- Qt/HTTP shard hazard: segfault when PySide6 maire tests share a process
  with the stationer remote-server test. Isolate Qt tests (own process or
  marker).

Gate caveats:
- Put the venv first: `PATH="$PWD/.venv/bin:$PATH" VIRTUAL_ENV="$PWD/.venv"`.
  Without it you get bogus `missing-import` and coverage shards die.
- Audit with `--no-fix` (lints) or `--dry` (others). The bare-`exactus`
  autofix collapses wrapped calls to 80 columns while E501 allows 79 and
  churns hundreds of files. Write lines whose collapsed form is < 80.
- Use globs, not many per-file `--include` flags. Scope narrowly.
- zsh does not word-split plain variables; use arrays for flag lists.

## 6. Docs

- ADR update: `docs/mcp/external/exactus/ADR-0001-SESSION-ENVIRONMENTS.md` (relay,
  direct, both, maire-installed lite shell; trade-offs, security, rollback).
- `docs/tools/district/DOCS.md`: MCP server, telemetry, history, dashboard.
- Exactus docs: base64 submission and access links.
- `district --mcp-token` help text.
- README inventories (managed blocks, never hand-edit between markers):
  `tools/maire/actions/`, `tests/mcp/`, `tests/mcp/external/exactus/`,
  `mcp/external/exactus/`, `tools/district_lite/` (`job log`), `tools/district/`
  (`mcp_*.py`), `js/mcp/`.
- Docs mirror tree needs a `DOCS.md` per leaf.

## 7. Packaging

- Rebuild and install the District-lite pyz; verify SHA-256 against the
  installed file.

## 8. Open decisions and environment

- Permanent URL provider: the only free ngrok domain
  `exactus-mcp.ngrok-free.dev` is bound to port 6100 (Exactus MCP bridge).
- launchd job `com.district.control-plane-web` still runs `--expose pinggy`.
- Stray session `district-c698b1` still exists (kill was denied; do not
  retry). Dead session 41032c is unregistered.
- Codex logs show the Exactus bridge failing with HTTP 403.
- Access links have no live PTY attach (no data plane, see §3); commands run
  as broker jobs.
- Child CPU is Linux-only; RSS is current, not peak.
- Environments use `python:3.13-slim`; image digest pinning
  (`require_pinned`) not applied. Tested on macOS Docker Desktop only.
- macOS image work is paused.
- Cleanup: stop scratch server `serve_mcp_page.py` on port 8799.
- Other writers' uncommitted `mcp/external/exactus/*` and `tools/maire` work:
  leave alone (AGT-005); never blanket-revert.

## Standards reminders

Keyword args everywhere, explicit annotations, no `Any`, no suppression
comments, Google docstrings, `@final Constants` classes, 79 columns.
