# FTP Transfer for District Terminal — Implementation Plan

**Status:** proposed · **Scope:** `tools/district` · **Type:** feature plan

Enable FTP (RFC 959) file transfer against District Terminal so that any
FTP client — `ftp`, `lftp`, FileZilla, `curl`, Finder/Explorer network
locations, phone apps — can upload files to, or download files from, a
per-shell **sandbox destination folder**. The sandbox root is optional and
configured per district shell (session); a shell without one is simply not
reachable over FTP.

---

## 1. Goal and non-goals

### 1.1 Goal

> A user (or an agent acting through the CLI, web console, or MCP) can mark
> any live district shell with a sandbox destination folder. While the
> district FTP server runs, connecting with the shell's transfer token drops
> the client into exactly that folder — jailed, with no way to escape it —
> for uploads and/or downloads.

### 1.2 Concrete user stories

1. `district 7f3a9c --sandbox ~/inbound` — shell `7f3a9c` now accepts FTP
   transfers jailed to `~/inbound`.
2. Inside a district shell, `district --sandbox "$PWD/drop"` — the shell
   registers its own drop folder without knowing its session id.
3. `district --ftp start` — starts the embedded FTP server;
   `lftp -u district,<token> -p 8021 localhost` lands in that shell's
   sandbox.
4. Web console palette → "Sandbox" command sets or clears a shell's folder;
   "FTP" command starts/stops the server and shows the endpoint.
5. `district --settings` and `--doctor` report FTP state alongside updates,
   privacy, and storage.

### 1.3 Non-goals (explicit)

- **SFTP/SSH.** SFTP is an SSH subsystem, not FTP. It would require an SSH
  stack (paramiko or equivalent). Out of scope; noted under Future work.
- **Active-mode (PORT) data connections.** Passive-only (`PASV`/`EPSV`).
  Active mode is a firewall problem and a security liability.
- **Anonymous access, multi-user accounts, virtual user databases.** One
  user name; one token per sandboxed shell.
- **Serving the whole filesystem.** Only explicitly sandboxed shells are
  reachable. There is deliberately no "share cwd by default" in v1.
- **FTP client.** District acts as a server only; it does not push files
  out to external FTP servers.

---

## 2. Terminology mapping

| Concept in this plan | Existing District concept |
| --- | --- |
| district shell | One live `SessionEntry` (`models.py`): a tmux or ConPTY session registered in `~/.district/district.db` |
| sandbox destination folder | New per-shell `sandbox_roots.root` row — an absolute host path the FTP session is jailed to |
| transfer token | Random 128-bit credential minted when a sandbox is set; doubles as the "which shell" selector |
| FTP server process | Detached `python -m district --ftp-serve` process tracked by a `ftp_server` singleton row — the same model `web_server` uses |
| control plane | Existing CLI dispatch, `DistrictCommands` palette, daemon IPC, MCP server |

---

## 3. Architecture

```text
            control plane (configuration)              data plane (transfer)
┌──────────────────────────────────────────┐   ┌────────────────────────────┐
│  district <id> --sandbox PATH            │   │  lftp / curl / FileZilla   │
│  district --sandbox PATH   (in-shell)    │   │         │                  │
│  web palette: sandbox / ftp commands     │   │         ▼ TCP :8021        │
│  MCP: district_sandbox / district_ftp    │   │  FtpServer (ftp.py)        │
└───────────────┬──────────────────────────┘   │   USER district            │
                ▼                              │   PASS <token> ─┐          │
     ┌──────────────────────┐                  │                 ▼          │
     │ district.db (v8)     │◀──── login ──────│  token → sandbox_roots row │
     │  sandbox_roots       │   resolves       │  → jailed root Path        │
     │  ftp_server (single) │                  │  → PASV data conns only    │
     │  events (FTP_*)      │◀──── records ────│  RETR/STOR/LIST/…          │
     └──────────────────────┘                  └────────────────────────────┘
                ▲
     ┌──────────┴───────────┐
     │ FtpControl           │  spawn/stop/status of `district --ftp-serve`
     │ (ftp_control.py)     │  mirrors DaemonControl / web_server pattern
     └──────────────────────┘
```

Key structural decisions and why:

### 3.1 Stdlib-only, hand-rolled FTP server

**Decision:** implement the FTP server in a new `tools/district/ftp.py`
using only the standard library (`socketserver`/`socket`, `threading`,
`ssl`, `pathlib`, `ftplib` for tests).

**Why:** the project deliberately avoids new runtime dependencies — it
hand-implements a full QR encoder (`qr.py`, ~1460 lines) rather than taking
`qrcode`, and ships its own MCP server and IPC layer. The dependency list
(`fastapi`, `uvicorn`, `websockets`, `bowman`, `psutil`) is minimal and
each entry is load-bearing. `pyftpdlib` is mature but adds a supply-chain
surface the project has so far refused, and its authorizer/filesystem
abstractions would be bent hard to express "token selects per-shell jailed
root from SQLite." A focused ~700–900 LOC implementation is in line with
existing module sizes (`conpty.py` 1044, `qr.py` 1461, `storage.py` 1160).

**Alternative rejected:** `pyftpdlib`. Recorded here so the decision does
not get relitigated; revisit only if maintenance burden of the protocol
subset proves real.

### 3.2 Server lifecycle = detached process + singleton DB row

**Decision:** the FTP server runs as a detached child process
(`python -m district --ftp-serve`), managed by a new `FtpControl` class
(`ftp_control.py`) that mirrors `daemon_control.py`, and registered in a
new `ftp_server` singleton table that mirrors `web_server`
(`storage.py:740-797`).

**Why:** every existing long-running district service follows this shape —
the daemon (`DaemonControl` + pid file + IPC ping) and the web dashboard
(`web_server` row: `singleton`, `pid`, `started_token`, `host`, `port`,
`url`, `updated_at`). It gives single-instance semantics, makes the server
discoverable and stoppable from any CLI/console process, survives callers
exiting, and keeps the session daemon untouched.

**Alternative rejected:** running the FTP listener inside `DistrictDaemon`.
The daemon's `EventServer` is a `multiprocessing.connection` Listener, not
a socket server; folding a public-facing protocol parser into the daemon
raises its attack surface and restart blast radius. Detached process keeps
failure isolation.

### 3.3 Sandbox root storage = new table, schema v8

**Decision:** per-shell sandbox roots live in a new `sandbox_roots` table
inside `district.db`; the FTP server is tracked in a new `ftp_server`
table. `Constants.schema_version` goes 7 → 8.

**Why:** the README states a hard invariant — *"SQLite is the only
persistent session/control-plane database. There is no JSON session
registry or state mirror."* Sandbox roots are per-session control-plane
state, so a JSON sidecar (the `JsonConfig` pattern used for `privacy.json`
and `update.json`) would violate it. Server-wide FTP *policy* is different
— see §3.5.

**Critical caveat — first real migration.** `_migrate()`
(`storage.py:1123-1160`) today only supports two outcomes: `version < 1` →
build current schema; `version < schema_version` → raise `DatabaseError`,
which makes `__init__` set the file aside as `.corrupt-*` and recreate an
empty database. This plan therefore introduces the project's **first
incremental migration**: an additive, transactional `v7 → v8` step
(`CREATE TABLE IF NOT EXISTS sandbox_roots …; CREATE TABLE IF NOT EXISTS
ftp_server …`) so existing users keep sessions/commands/events/hosts. This
sets the precedent for all future schema work — the migration branch must
be a loop/map of `version → callable`, not a one-off `if`, so v9+ slots in
cleanly. This must be called out in code review and tests.

### 3.4 Token-authenticated, token-selects-root login

**Decision:** FTP login is `USER district` + `PASS <transfer-token>`. Each
`sandbox_roots` row stores a salted SHA-256 hash of a token minted with
`secrets.token_urlsafe(24)` (≈192 bits). On `PASS`, the server hashes the
presented token and looks up the matching row → resolves `session_id` +
`root` + `writable` in one step. Successful match → session is jailed to
that root.

**Why:**

- No separate credential database; the token *is* the capability.
- Uploads can't be misrouted: the credential and the destination are the
  same row, so there is no "logged in as X but browsing Y's folder" state.
- Tokens are shown exactly once (at `… --sandbox` time, or via a later
  `… --sandbox --token` re-mint). Only the hash persists — consistent with
  `secure_private_file`/`Redactor` posture of never storing secrets in
  recoverable form.
- Revocation = clearing the row or re-minting the token; both already need
  to exist for management.

**User name** is fixed to `district` (configurable via `ftp.json`) purely
to satisfy RFC 959's two-step login; it carries no identity.

### 3.5 Two-layer configuration, matching existing precedent

| Layer | Mechanism (precedent) | Contents |
| --- | --- | --- |
| Server policy | `~/.district/ftp.json` via `FtpPolicy.load()` (mirrors `PrivacyPolicy.load` in `privacy.py`) | `enabled`, `host`, `port`, `passive_ports`, `max_connections`, `idle_seconds`, `max_file_bytes`, `writable_default`, `user`, `tls` (optional) |
| Per-shell destination | `sandbox_roots` table via `SandboxRegistry` (`sandbox.py`) | `session_id`, `session_uuid`, `root`, `writable`, `token_hash`, `created_at`, `updated_at` |
| Project defaults | `[tool.district.ftp]` in nearest `pyproject.toml` (mirrors `[tool.charter]` in `exposure.py`) | same keys as `ftp.json`, overridden by the JSON file and CLI flags |
| Environment | presence-only reporting in `settings.py` | `DISTRICT_FTP_PORT`, `DISTRICT_FTP_HOST`, `DISTRICT_FTP_TLS_CERT` |

The `ftp.json` file is created `0600` via `secure_private_file`
(`product.py`) since it may reference TLS key paths and controls network
exposure.

### 3.6 Jailing model

The FTP virtual filesystem is **flat and single-root**: every authenticated
session sees `/` == the sandbox root. No cross-shell browsing, no virtual
tree of all shells. Path handling rules (implemented in `FtpPaths`):

1. Client paths are POSIX-style relative to `/`; `CWD`, `RETR`, `STOR`,
   `LIST`, `NLST`, `DELE`, `MKD`, `RMD`, `RNFR`, `RNTO`, `SIZE`, `MDTM`,
   `APPE`, `STOU` all resolve through one `resolve(virtual) -> Path`.
2. `resolve()` joins root + normalized virtual path, calls
   `Path.resolve(strict=False)` (or `os.path.realpath`), and rejects unless
   `resolved == root or root in resolved.parents`. This kills `..`
   escapes **and** symlink escapes (a symlink inside the root pointing
   outside resolves out-of-jail → `550`).
3. Absolute client paths (`CWD /etc`) are reinterpreted relative to root,
   never the host — RFC says `/` is *their* root.
4. On Windows (`ConPty` backend): no `chroot` anywhere anyway; the check is
   purely lexical+`realpath`, which works identically. Drive-letter and
   UNC roots are validated at `--sandbox` time, not per command.
5. Dotfiles are allowed; a `hide_glob` policy key (default empty) can mask
   patterns from `LIST`/`NLST` and deny access.
6. Names are decoded as UTF-8 (`OPTS UTF8 ON` is default and required by
   RFC 2640); undecodable names are refused with `501`.

### 3.7 Events and privacy

New `EventTypes` (`events.py`), persisted through `EventRecorder`
(`recorder.py`) so they get redaction + daemon publication + notification
rules for free:

- `FTP_SERVER_STARTED` / `FTP_SERVER_STOPPED` — payload: host, port, pid.
- `FTP_LOGIN` — payload: session_id, client address; emitted once per
  control connection, success and failure (`state` field).
- `FTP_TRANSFER_STARTED` / `FTP_TRANSFER_FINISHED` — payload: session_id,
  direction (`upload`/`download`), *root-relative* path, bytes, duration,
  status. Absolute paths are **never** persisted — only root-relative, and
  they still pass through `Redactor.redact` like every other payload.

Failed-logins and session lifecycle are covered by existing retention
(`PrivacyPolicy.event_days`); `DistrictDatabase.purge` is extended to drop
`sandbox_roots` rows whose `session_id` no longer exists in `sessions`.

### 3.8 Shell-side awareness (optional nicety, cheap)

When a shell is sandboxed, running `district --sandbox` inside it (managed
mode, `DISTRICT_SESSION_ID` is already exported — `cli.py:1097`) prints
the root so scripts can do `cp artifact "$(district --sandbox)/"`.
Setting from inside is equally natural: `district --sandbox PATH`. No
environment injection into tmux/ConPTY is required for v1 — keeping the
spawn path untouched. (An opt-in `-e DISTRICT_SANDBOX_DIR=…` at spawn is
noted under Future work, since roots are usually assigned *after* spawn.)

---

## 4. Configuration reference

### 4.1 `~/.district/ftp.json` (`FtpPolicy`)

```json
{
  "enabled": true,
  "host": "127.0.0.1",
  "port": 8021,
  "passive_ports": [42000, 42099],
  "user": "district",
  "writable_default": true,
  "max_connections": 8,
  "idle_seconds": 300,
  "max_file_bytes": 1073741824,
  "hide_glob": [],
  "tls": { "cert": "", "key": "" }
}
```

Normalization mirrors `PrivacyPolicy`: wrong types → defaults; `port`
clamped to `1024–65535`; `enabled:false` means the server refuses to start.
`tls.cert`/`tls.key` empty → plain FTP; both set → `AUTH TLS` required
before `PASS` (explicit FTPS). Never generate a self-signed cert silently.

### 4.2 `sandbox_roots` row shape

| column | type | notes |
| --- | --- | --- |
| `session_id` | TEXT PRIMARY KEY | public session id (e.g. `7f3a9c`) |
| `session_uuid` | TEXT NOT NULL | must match live `sessions.session_uuid` at login |
| `root` | TEXT NOT NULL | absolute, canonicalized at write time |
| `writable` | INTEGER NOT NULL | 1 = STOR/DELE/MKD/RMD/RNTO allowed |
| `token_hash` | TEXT NOT NULL | `sha256(salt16.hex + token)` hex |
| `created_at` / `updated_at` | TEXT NOT NULL | ISO-8601 UTC |

`session_uuid` is stored and re-validated at login: short session ids are
only unique among *live* sessions, so a dead-and-recycled id must not
resurrect an old sandbox. Stale rows (id missing **or** uuid mismatch) are
skipped by the server and reaped by `purge`.

### 4.3 `ftp_server` row shape (singleton)

Identical contract to `web_server`: `singleton INTEGER PRIMARY KEY
CHECK(singleton = 1)`, `pid`, `started_token` (boot-token to detect pid
reuse, same trick as `ProcessInspector`), `host`, `port`, `updated_at`.

### 4.4 CLI surface

```text
district <id> --sandbox PATH            # set root, mint+print token once
district <id> --sandbox --off           # clear root + revoke token
district <id> --sandbox --readonly PATH # writable=0 (downloads only)
district <id> --sandbox --token         # re-mint token, print once
district --sandbox [PATH|--off]         # same, inside a district shell
district --ftp                          # status (probe singleton row)
district --ftp start|stop|status        # detached server via FtpControl
district --ftp-serve                    # run server in foreground (dev /
                                        # internal detached entrypoint)
```

Dispatch note: all FTP verbs live under the `--ftp`/`--ftp-serve` option
prefixes deliberately. `dispatch()` (`cli.py:1203`) routes any argument
that is not a known flag and not a session id into
`service.create(initial_command=args)` — so a bare `district ftp start`
would spawn a *shell* running `ftp start`, not reach the control plane.
The `_option()`/`early_control` prefix path is the correct extension
point; `by_id()` gains `<id> --sandbox` and `managed()` gains `--sandbox`
alongside the existing `--exec`/`--send`/`--status` handling.

`--sandbox` with no `PATH` inside a shell prints the current root (exit 1
if none). All mutating forms print the token once to stderr/stdout and
never again.

### 4.5 Web console commands (`DistrictCommands.catalog()`)

| name | group | danger | params |
| --- | --- | --- | --- |
| `sandbox` | `act` | `change` | `session` (required), `path` (empty = clear), `writable` flag |
| `ftp` | `system` | `safe` (status) / `change` (start/stop) | `action` choice: `status`/`start`/`stop` |

Results use existing widgets: `Facts` for status (endpoint, pid, sandboxed
shells), `Notice`+`Console` for token minting (token shown once, tone
`warning` "store it now"), `Table` for per-shell roots.

### 4.6 MCP tools (`mcp_server.py`)

`district_sandbox` (session_id, path, writable) and `district_ftp`
(action). Both join `mutating_tools` so read-only mode refuses them. Token
is returned in the tool result — agents need it to hand to clients.

---

## 5. Protocol subset

Control connection: UTF-8, `\r\n` replies, one command per line, thread
per connection (`socketserver.ThreadingMixIn`), `max_connections`
semaphore, `idle_seconds` socket timeout.

| Command | Support | Notes |
| --- | --- | --- |
| `USER` `PASS` `QUIT` `NOOP` `SYST` `FEAT` `OPTS` `HELP` | yes | FEAT advertises UTF8, MDTM, SIZE, EPSV |
| `PWD` `CWD` `CDUP` | yes | jailed resolution §3.6 |
| `PASV` `EPSV` | yes | only data mode; ports from `passive_ports` range |
| `TYPE` | yes | `A`/`I` only; others → `504` |
| `LIST` `NLST` `RETR` `SIZE` `MDTM` | yes | read path; `LIST` emits simple `-rw…` lines |
| `STOR` `STOU` `APPE` `DELE` `MKD` `RMD` `RNFR` `RNTO` | gated | `550` unless row `writable=1`; `APPE` allowed; `RNFR` validated then held for `RNTO` |
| `REST` | v1: `502` | restart offsets — Future work |
| `AUTH TLS` + `PBSZ`/`PROT` | only when `tls` configured | otherwise `502` |
| `PORT` `EPRT` `MODE` `STRU` `SITE` `ACCT` `SMNT` `REIN` `ABOR` | `502`/`202` | refused or benign no-op per RFC |

Data connections bind the passive range, accept exactly one inbound
connection, verify peer address equals control peer, stream via
`shutil.copyfileobj` in 64 KiB chunks with `max_file_bytes` enforcement on
uploads (abort + truncate on exceed → `552`), then `226`/`426`.

Login throttling: ≥1 s delay on failed `PASS`, and a per-IP failure
counter that `421`-disconnects after 10 consecutive failures.

---

## 6. File-by-file work breakdown

### 6.1 New modules

| file | contents |
| --- | --- |
| `tools/district/sandbox.py` | `SandboxRegistry` — set/get/clear/list sandbox rows through `DistrictDatabase`; canonicalize+validate roots (must be absolute; `mkdir -p` only when `create=True` passed by owner flows); `mint_token()`/`hash_token()`; `resolve_token(hash) -> SandboxGrant(session_id, root, writable)`; `reap_stale()` used by `purge` and by the server at startup |
| `tools/district/ftp.py` | `FtpConstants`, `FtpPolicy.load`/`as_json` (mirrors `PrivacyPolicy`), `FtpPaths` jail resolver, `FtpSession` protocol handler (per-connection state machine), `FtpServer` (ThreadingTCPServer subclass + lifecycle), `main()` entry for `python -m district --ftp-serve`; emits events via `EventRecorder` |
| `tools/district/ftp_control.py` | `FtpControl` — `start(home) -> bool`, `stop(home)`, `status(home) -> FtpServerStatus \| None`, `spawn()`; mirrors `daemon_control.py` detachment flags (Windows `DETACHED_PROCESS`, POSIX `start_new_session`); health = `ftplib.FTP().connect(host,port); quit()` probe |
| `tests/tools/district/test_ftp.py` | protocol + jail + transfer tests via stdlib `ftplib` over loopback |
| `tests/tools/district/test_sandbox.py` | registry, token, canonicalization, stale-row reaping |
| `tests/tools/district/test_ftp_control.py` | lifecycle, singleton row, status |
| `tests/tools/district/test_ftp_storage.py` | v7→v8 migration on a fixture DB, `purge`, `row_counts` |

### 6.2 Modified modules

| file | change |
| --- | --- |
| `tools/district/storage.py` | `schema_version` 7→8; `_create_current_schema` adds `sandbox_roots` + `ftp_server`; `_migrate` gains the first incremental branch (`v7 → v8` additive `CREATE TABLE`, structured so v9+ is a dict entry); accessors `set_sandbox/clear_sandbox/sandbox_row/sandbox_rows`, `set_ftp_server/ftp_server/clear_ftp_server`; `purge` reaps stale `sandbox_roots`; `row_counts` gains the two tables |
| `tools/district/events.py` | `EventTypes`: `ftp_server_started`, `ftp_server_stopped`, `ftp_login`, `ftp_transfer_started`, `ftp_transfer_finished` |
| `tools/district/cli.py` | `by_id()`: `<id> --sandbox …`; `managed()`: `--sandbox …`; `_option()`/`early_control`: `--ftp [start\|stop\|status]` + internal `--ftp-serve` entrypoint; `_doctor` gains an FTP row (policy loadable, port free/listening, stale roots) |
| `tools/district/settings.py` | new `"ftp"` section (policy values, `running` from `ftp_server` row, config-file path); `SettingsConstants.environment` gains `DISTRICT_FTP_PORT`, `DISTRICT_FTP_HOST`, `DISTRICT_FTP_TLS_CERT` |
| `tools/district/district_commands.py` | `CommandSpec`s `sandbox` + `ftp`, `_table` entries, `_run_sandbox`/`_run_ftp` handlers |
| `tools/district/mcp_server.py` | `district_sandbox` + `district_ftp` tool descriptors + handlers; add both to `mutating_tools` |
| `tools/district/web.py` | optional: include `ftp` status block in `_server_payload` so the dashboard header shows the endpoint (small, low-risk; may defer to phase 2) |
| `tools/district/uri_registry.py` | optional phase-2: allow `ftp` ticket so a URI/QR can carry `ftp://district:<token>@host:port/` for phone apps — reuses the exact `view`-ticket mechanics |

### 6.3 Documentation

| file | change |
| --- | --- |
| `docs/tools/district/DOCS.md` | new "FTP transfer" chapter: concepts, `ftp.json`, sandbox lifecycle, security model, protocol subset, troubleshooting |
| `tools/district/README.md` | capability-table row + quick-start snippet |
| `tools/district/SECURITY.md` | threat-model addition: network listener, tokens, jail guarantees, failure modes |
| `tools/district/PLATFORMS.md` | platform notes (Windows drive paths, no active mode, macOS firewall prompt on first listen) |
| `docs/tools/district/README.md` | one-line pointer if DOCS grows |

---

## 7. Edge cases and failure modes

| Case | Behavior |
| --- | --- |
| Shell exits while sandboxed | row goes stale; next login → `530` "sandbox no longer available"; `purge`/reconcile reaps it |
| Session id reused for a new shell | `session_uuid` mismatch → rejected + stale row reaped (§4.2) |
| Root deleted/moved after being set | `resolve()` fails `is_dir()` → `550`; status commands surface "missing" |
| Root is a file, not a dir | rejected at `--sandbox` time (`400`/`2`) |
| Port already in use | `FtpControl.start` health-probes first; `status` explains; `--ftp` exits `1` with stderr |
| Two servers racing | singleton row + `started_token` pid-reuse check mirrors `web_server` |
| Upload exceeds `max_file_bytes` | abort data conn, delete partial file, `552`, `FTP_TRANSFER_FINISHED` with `state=aborted` |
| Client lists `/..` / symlink escapes | jail resolver rejects → `550` (§3.6) |
| Token brute force | fixed delay + per-IP counter + `421` disconnect (§5) |
| `--sandbox` inside a non-district terminal | `Not inside a district terminal.` exit 1 (existing managed-mode guard) |
| FTP server dies unexpectedly | `status` detects dead pid via `started_token`, clears row, reports `stopped` |
| tmux backend unavailable (process-only sessions) | sandboxing still works — it keys off `sessions` rows, not the backend |

---

## 8. Security model (feeds `SECURITY.md`)

- **Exposure:** default bind `127.0.0.1`; LAN/internet requires explicit
  `host` change in `ftp.json` — same loopback-default posture as
  `WebConstants.default_host`. Charter exposure of the FTP port is
  *possible* later but deliberately not wired in v1 (FTP plaintext over a
  public tunnel without TLS is a foot-gun; requires the `tls` block first).
- **Auth:** no anonymous; fixed user; 192-bit token per sandbox; only
  salted SHA-256 stored; shown once at mint; re-mintable; revocable by
  clearing the row.
- **Jail:** lexical + `realpath` containment on every command; writes only
  when `writable`; `hide_glob` masks; uploads size-capped.
- **DoS:** connection cap, idle timeout, passive port range bound, per-IP
  login-failure disconnect, upload byte cap.
- **Privacy:** events carry root-relative paths only, redacted via
  `Redactor`; tokens never logged — `FTP_LOGIN` records the session_id,
  never the password.
- **Permissions:** `ftp.json` written `0600` (`secure_private_file`);
  sandbox dirs created `0700` when district creates them.
- **Plaintext protocol risk is documented, not hidden:** v1 is
  loopback-only by default precisely because credentials transit in clear
  text. FTPS (`tls` block) is the designed-in mitigation and the only
  sanctioned path to non-loopback binds.

---

## 9. Testing plan

Exactus runs `coverage_tests` with per-file gates — new modules must land
with tests in the same change.

1. **Unit — `sandbox.py`:** canonicalization (`~`, `..`, relative →
   rejected), token mint/hash/resolve round-trip, wrong-token → `None`,
   stale session → reaped, overwrite root keeps `created_at` refreshes
   `updated_at`.
2. **Unit — `FtpPaths`:** table-driven jail tests: `/`, `a/b`, `..`,
   `a/../../etc`, absolute `/etc`, symlink-inside→outside (tmp
   `os.symlink`), Windows-path strings (skip `symlink` where unsupported).
3. **Integration — real server on loopback:** spawn `FtpServer` on port 0,
   drive `ftplib.FTP`: login good/bad token, `cwd`+`nlst`+`retr`+`storbinary`,
   `dele`/`mkd`/`rmd`/`rename` under writable and read-only, escape
   attempts (`cwd ..` then `nlst`, `retr ../../etc/passwd`), oversized
   upload → partial file removed, `EPSV`+`PASV` both.
4. **Storage migration:** build a v7 fixture DB (script the v7 DDL),
   open `DistrictDatabase`, assert version 8, both new tables exist, prior
   `sessions`/`events`/`hosts` rows intact — the first migration test in
   the suite, establishes the pattern.
5. **Control:** `FtpControl.start` → `status` healthy → `stop` → row
   cleared; double-start idempotent; stale-pid row recovery.
6. **CLI/console/MCP:** extend `test_district_commands.py` (catalog,
   danger confirmation, handler output) and `test_mcp_server.py`
   (mutating-tools gating). CLI dispatch tests for `--sandbox`/`ftp`.
7. **Events:** `FTP_TRANSFER_FINISHED` row persisted with relative path
   and redaction applied.
8. **JS:** only if `web/js/*` changes (phase 2 dashboard status) — then
   extend `tests/tools/district/js/` per convention.

Run: `pytest tests/tools/district -q`, node tests, then full `exactus`
(lints incl. Ruff + BasedPyright, coverage_tests, docs, kwargs_typehints,
readme, performance) — all gates green, matching `AGENTS.md`.

---

## 10. Style and compliance checklist (per `AGENTS.md`)

- Python ≥3.13; `from __future__ import annotations`; frozen, `slots=True`,
  `kw_only=True` dataclasses; kwargs-only call sites; constants grouped in
  `*Constants` classes; every public method fully docstringed
  (summary/Args/Returns/Raises) in the house style.
- No new third-party dependencies.
- No `noqa`/`type: ignore` suppressions; root causes fixed.
- SQLite remains the only session/control-plane store.
- Events flow through `EventRecorder` → redaction, retention, daemon
  publication unchanged.

---

## 11. Rollout phases

**Phase 1 — core (required):**
`sandbox.py`, `ftp.py`, `ftp_control.py`, schema v8 + migration, event
types, CLI surface (`--sandbox`, `ftp`, `--ftp`), settings/`--doctor`
sections, phase-1 tests, DOCS.md/SECURITY.md updates.

**Phase 2 — surfaces:**
Web console `sandbox`/`ftp` commands, MCP tools, optional dashboard status
block + `ftp://` URI/QR ticket for phone clients, JS tests if touched.

**Phase 3 — hardening options (separate PRs):**
FTPS via configured cert, `REST` restart, per-shell bandwidth caps,
charter exposure (TLS-gated only), `DISTRICT_SANDBOX_DIR` injection at
spawn time, `APPE`→audit toggle.

---

## 12. Open questions for review

1. Should an *un-sandboxed* shell be reachable at all? Current plan: no —
   explicit opt-in. Alternative: read-only jail at the session's recorded
   `cwd`. Recommend keeping opt-in; cwd sharing can be added later as a
   policy key without breaking anything.
2. Default `writable_default`: `true` (matches "destination folder"
   framing — uploads are the point) vs `false` (read-most-secure). Plan
   defaults to `true` but every set-call can pass `--readonly`.
3. Token UX: print once + `… --sandbox --token` to re-mint — acceptable,
   or do we also want `district --ftp ticket <id>` minting a `ftp://…` URI
   for QR hand-off in phase 1 instead of phase 2?
4. `hide_glob` default: empty, or conservative (`*.pem`, `.env`, `*.key`)
   applied on top of redaction? Slight preference for empty-but-documented
   since the user chose the folder explicitly.
