# District Activity — process timeline, resource history and shell I/O

**Status:** draft for approval (nothing is built; the HTML mockups are throwaway).
**Date:** 2026-10-25 · **Owner:** District web dashboard · **Scope:** backend sampler + store + API + web UI.
**Builder check:** not run (the author was asked to deliver the document immediately). A fresh reader should
start with §14 (open questions) before planning.

Screenshots in this document are renders of the interactive mockup at
`assets/2026-10-25-district-activity/`. They show the **agreed look and behaviour up to mockup iteration 12**;
the revisions requested after that are listed in §11 and are **not yet drawn**.

---

## 1. Intent

District already launches and supervises shells (Bowman links, pairing, `~/.district`). Today the dashboard
shows one live aggregate per session (CPU and RSS sparklines, 120 samples, memory only, lost on restart).

The user wants something like macOS **Activity Monitor**, but for what District launched:

- **live and historic** metrics for **each process**, not just the session total;
- the **process tree** of every launched shell, with how each process relates to its parent;
- **how much a specific process consumed while it was running**, with the ability to **drill down** into its
  execution tree and timeline;
- the **input and output of the shell** at the moment being inspected.

The page must look like District (existing tokens, radii, Manrope + JetBrains Mono), take structure from
Activity Monitor and ProcessSpy (stat · chart · stat panels, process table, inspector tabs, status bar), and work
on desktop, tablet and phone.

### 1.1 Goals

1. One **Activity** screen: a condensed **foldable Gantt chart + process tree** on a shared time axis.
2. **Four metrics** — CPU, Memory, Disk I/O, Network — selectable from any column header or any widget; the
   selection recolours the Gantt (heat) and highlights exactly one widget.
3. A **timeline cursor** with two gestures and no mode switch: click = cursor, drag = span (movable/resizable).
4. **Widgets** (stat · chart · stat) that describe the **selected row for the time it ran**, narrowed to the span
   when one exists, with the blue cursor shown only when no span exists.
5. A **Shell I/O** panel that follows the timeline (current line at a cursor, highlighted block for a span).
6. **Persistent history** (survives dashboard restarts) with bounded storage and explicit retention.
7. Honest data: unavailable metrics are shown as unavailable, never invented (existing
   `network_bytes_supported` flag already encodes this for network).
8. Pass the repository gates (Ruff, BasedPyright, Exactus lints/docs/coverage, node tests, the CSS token audit).

### 1.2 Non-goals

- Not a system-wide monitor: only processes under District-launched sessions (plus a small **host strip**).
- No process control (kill/renice/suspend) in v1. Read-only.
- No remote/multi-host aggregation in v1 (hosts table exists; each District serves its own Activity).
- No GPU metrics in v1 (ProcessSpy shows them; macOS per-process GPU needs private APIs).
- No alerting/notifications in v1.
- No export format beyond what the API returns (CSV export is a possible follow-up).

### 1.3 Anti-goals (failure even if it "works")

- **Gradients** anywhere (the user rejected them for charts and Gantt: heat is *stepped* solid colour).
- A **mode switch** for pointer/span, or a metric switcher that duplicates the columns/widgets.
- A legend/scale chip under the Gantt or in widget titles.
- Silent data loss: a gap in sampling must render as a gap, not as a flat line.
- Unbounded growth of the SQLite file or of the in-memory history.
- Secrets in the I/O capture leaking to a paired-but-not-owner viewer (§9.6).
- Any CSS declaration that bypasses the token hierarchy in `AGENTS.md`.

---

## 2. What the user sees

### 2.1 Desktop (≥ 1100 px) — cursor placed

Desktop, pointer (local artifact; not included in this release)

Regions, top to bottom:

| Region | Content |
|---|---|
| App chrome | left menu, title row with token pills (processes, shells, running), live indicator and sampling rate |
| Toolbar | scope select (`All shells ▾`), search, window (`Live 15m 1h 24h 7d`), `Panels | Overlay` |
| **Tree + Gantt** | tree on a lighter background; metric columns (CPU·s, Mem, Disk, Net) with an icon header; timeline with quarter-hour ruler |
| Detail header | selected process name plus badges: `PID`, `Ran`, `Duration`, `Cursor` |
| Widgets | four stat · chart · stat panels (2×2); the selected metric is outlined and coloured |
| Shell I/O | timestamped input/output of the selected shell |

### 2.2 Desktop — span selected

Desktop, span (local artifact; not included in this release)

Two vertical lines with a faint band between them replace the cursor. The widgets show only that window
("Span average" instead of "At cursor") and their blue cursor line disappears. Shell I/O highlights every
line inside the span between two edge lines and dims the rest.

### 2.3 Tablet (768–1099 px)

Tablet, span, overlay (local artifact; not included in this release)

Same columns and badges as desktop (the user explicitly wants the multi-column tree with meta information on
tablet). Left menu collapses to an icon rail. `Overlay` shows all four metrics in one chart; the selected
metric is stepped-filled and white-lined, the others are flat translucent areas with their own hue.

### 2.4 Phone (< 768 px)

Phone (local artifact; not included in this release)

Rows keep one shared time axis; indentation applies only to the title line. A bottom sheet (anchored flush above
the tab bar) holds the selected process: icon toggles for the four metrics, one chart, tiles, and a four-line
Shell I/O preview. The cursor is the same line-and-triangle as desktop.

### 2.5 Gantt detail

Gantt detail (local artifact; not included in this release)

### 2.6 Widgets and overlay

Widgets (local artifact; not included in this release)
Overlay chart (local artifact; not included in this release)

### 2.7 Shell I/O in span mode

Shell I/O (local artifact; not included in this release)

---

## 3. Behaviour specification

### 3.1 Selection model

Three independent pieces of state, all client-side and URL-addressable:

```text
selection  : { process: ProcessKey | null }              // a Gantt row
metric     : "cpu" | "mem" | "dsk" | "net"               // drives heat + highlighted widget
timeline   : { kind: "none" }
           | { kind: "cursor", at: epochMs }
           | { kind: "span",   from: epochMs, to: epochMs }
window     : { from: epochMs, to: epochMs | "live" }     // what the Gantt shows
```

`ProcessKey = sessionUuid + ":" + pid + ":" + startedToken` (pid reuse safe, see §6.2).

- **Metric** changes by clicking a column header icon or a widget. There is **no separate metric control**.
  The active column header is tinted strongly; the other three carry a very faint hue wash.
- **Row selection** (click, Enter): the widgets describe that process **for as long as it ran**
  (`first_seen → last_seen`, or → now if running). The row gets a blue tint and a 3 px accent edge.
- **Emphasis fade by tree distance** (§7.4): selected row 1.0; ancestors and descendants fade with distance;
  unrelated rows fade the most. The metric columns' tint also follows tree distance (stronger near the
  selection), not the cell's value.

### 3.2 Cursor and span gestures

| Gesture (on the timeline area) | Result |
|---|---|
| click | place the **cursor** (replaces any span) |
| click + drag | create a **span**; drag finishes on pointer-up |
| drag inside the span band | **move** the span |
| drag a span edge line | **resize** the span (min width = 2 samples) |
| double-click a bar | span snaps to that process's lifetime |
| click outside the span | clear span, place cursor there |
| `Esc` | clear span, keep cursor |

Visuals: a 1.5 px accent line topped by a **9×8 px outlined triangle** sitting on the ruler's bottom edge. A span
is two such lines plus a band at 10 % accent. No flags, no hint text, no duration label on the band (the detail
header badges show `Cursor 16:21:48` or `Span 16:18 → 16:30` and `Duration`).

Keyboard (WCAG 2.1.1): timeline is a `role="slider"` (cursor) / pair of `role="slider"` (span) with
`aria-valuetext` formatted as local time; `←/→` = ±1 sample, `Shift+←/→` = ±1 min, `Home/End` = window bounds,
`Shift` + arrow on a span edge resizes, `Alt` + arrow moves the whole span.

### 3.3 Widgets

Each widget is a three-column **stat · chart · stat** panel (Activity Monitor pattern). Left column header is
"At cursor" or "Span average"; right column is always "While it ran". The title carries the metric icon and a
dropdown (§3.6). The central column has a slightly darker background than the side columns (`--well`).

- The **selected** metric: heat-stepped fill under the curve at ~60 % opacity, light curve line, hue-coloured
  values and border. **Unselected**: flat grey fill tinted very faintly with the metric hue.
- **No time axis labels** on these small charts (the Gantt above is the time reference).
- Series legend (requested, §11): each side-table row that corresponds to a drawn series carries a swatch in the
  same fill/outline as that series (CPU: *Total*= outer area, *System* = inner area; Disk: *Reads/s*, *Writes/s*;
  Network: *In/s*, *Out/s*).

### 3.4 Overlay

All four series in one chart, **sharing one bottom baseline** (mirrored read/write series use only their
upper half, remapped to the shared baseline; see §7.5). Selected metric = stepped fill + white line; others =
10 % flat area + 65 % line in their hue. The toggle chips are **icon-only** (chip, RAM, cylinder, arrows).

### 3.5 Shell I/O

Shell I/O (local artifact; not included in this release)

- Cursor: the line that was **current at that moment** is highlighted (accent tint + 3 px edge); later lines
  are dimmed to 38 %. Input lines are marked `›`.
- Span: lines inside get an accent tint and a left edge; the first and last in-span lines have a 1 px accent
  top/bottom line; outside lines are dimmed.
- Requirements added after the mockup (§11): ANSI colours/bold/dim rendered; panel height bounded with
  internal scroll (never grows the page); tabs for *I/O, Files, Connections, Environment*.

### 3.6 Dropdowns (Activity Monitor pattern)

The chart title is a select with up/down chevrons. Options: **CPU** Load · Threads; **Memory** Resident ·
Footprint · Page-ins; **Disk** I/O (operations) · Data (bytes); **Network** Data · Packets
(packets only where the OS provides them; otherwise the option is absent).

### 3.7 Sorting

Every tree column header is sortable (click toggles ▾/▴; the active column shows the chevron). Sorting
reorders **siblings only**, preserving the tree. Finish-to-start connectors (§7.3) are drawn only when sorted by
start time (default) because they describe temporal order.

### 3.8 Header token pills

Detail header and title row use **label + value badges**: light label, bold mono value on a slightly different
background (`PID` `48213`, `Ran` `16:12 → 16:36`, `Duration` `12m 40s`, `Cursor` `16:21:48`). Title row pills:
`Processes 14`, `Shells 3`, `Running 6`.

---

## 4. Visual system

### 4.1 Tokens (taken from `tools/district/web/css/styles.css`)

| Role | Value |
|---|---|
| page / panel / raised / inset / well | `#0e0e0f` / `#151516` / `#1d1d1f` / `#09090a` / `#111112` |
| text / muted / faint / border | `#dedee1` / `#a0a0a8` / `#6f6f78` / `#2a2a2d` |
| accent / accent-soft | `#69a8ff` / `#17263a` |
| good / warn / bad | `#65d58a` / `#f0b35a` / `#f46f72` |
| radius | control **4 px**, card **6 px**, Gantt rectangle **3 px** |
| fonts | Manrope (UI), JetBrains Mono (data) — already served locally via `fonts.js` |

### 4.2 Metric identity (one colour per metric everywhere)

| Metric | Hue | Heat ramp (low → mid → high) | Icon |
|---|---|---|---|
| CPU | green `#65d58a` | `#3f9c63` → `#f0b35a` → `#f46f72` | processor chip |
| Memory | purple `#c887ff` | `#4a3566` → `#c887ff` → `#ecd3ff` | RAM module |
| Disk I/O | yellow `#f0b35a` | `#6b4d14` → `#f0b35a` → `#ffe3a8` | cylinder |
| Network | blue `#69a8ff` | `#25476f` → `#69a8ff` → `#cfe4ff` | up/down arrows |

Hue appears **very discreetly** on unselected widgets (title and chart tint mixed ~20–25 % into grey) and on the
four tree columns (≈5 % wash, header icon mixed 50 % into muted).

### 4.3 Heat is stepped, never blended

- 8 discrete levels per ramp: `level = min(7, floor(v/vmax * 8))`, colour = ramp sampled at `(level+.5)/8`.
- Steps are **adjacent** solid rectangles, **no gaps**, drawn with `shape-rendering: crispEdges`.
- Gantt bars: rectangles of steps, 3 px radius. Thin tasks (depth ≥ 2) become a **3 px line with 10 px end
  caps** (rounded square, lighter inner square).
- Disabled/collapsed/exited bars: **45° pattern of two equal stripes in two close shades** of the hue
  (an SVG `<pattern>`, not a CSS gradient).
- Running processes: bars use a **distinct live colour** (green live ramp) and extend to "now" (§11).
- Charts: steps are clipped to the **area under the curve** (SVG `clipPath` made of the same area paths), width ≈
  8–11 px per step.

### 4.4 CSS architecture (mandatory — `AGENTS.md`)

All new CSS follows the primary → base → catalog → semantic → component chain already used by
`styles.css`/`console.css`. Concretely:

| Layer | Examples for Activity | Rule |
|---|---|---|
| primary (static literals) | `--primary-color-metric-cpu: #65d58a`, `--primary-measure-step-count: 8`, `--primary-measure-pill-radius-unit: 3px` | literals only, no `var()` |
| runtime | `--runtime-activity-cursor-x`, `--runtime-activity-span-from/-to`, `--runtime-activity-row-opacity` | written by JS, declared as interface |
| catalog (derived) | `--catalog-color-heat-cpu-step-0…7` via `color-mix()` of primary ramp | may use functions |
| semantic (generic specs) | `--semantic-gantt-bar-thin-line`, `--semantic-heat-step-fill` | no component identity |
| component aliases | `--activity-gantt-bar-fill: var(--semantic-heat-step-fill)` | exactly one reference, no literals |
| component CSS | `.gantt-bar { background: var(--activity-gantt-bar-fill) }` | **no** `calc()/min()/max()/clamp()/minmax()/color-mix()/repeat()`; no bare design values |

Heat steps are therefore **8 catalog tokens per metric**, selected by `data-level` (attribute selectors), not
computed in component rules. Dynamic geometry (bar left/width, cursor x) uses **runtime custom properties**
written by JS (`style.setProperty`), consumed via aliases.
`@font-face` stays out of CSS (JS `FontFace`, already implemented).

---

## 5. Data to collect

Per sampled process (names from `tools/district/resources.py::ProcessResource`, extended):

| Field | Source | Notes |
|---|---|---|
| `cpu_percent` | psutil `cpu_percent(interval=None)` | first sample after start is discarded (psutil returns 0.0) |
| `rss_bytes`, `vms_bytes` | `memory_info()` | already collected |
| `read_bytes`, `write_bytes` | `io_counters()` | cumulative; store **deltas ÷ dt** as B/s. Not available on macOS for other users' processes → `NULL` |
| `read_ops`, `write_ops` | `io_counters()` | Linux/Windows; macOS lacks → `NULL` (the "I/O ops" dropdown option is hidden) |
| `net_in_bps`, `net_out_bps` | macOS: `nettop -P -L 1 -J bytes_in,bytes_out`; Linux: `/proc/<pid>/net/dev` is per-namespace (not per-process) → `NULL` | `ResourceSnapshot.network_bytes_supported` gates it |
| `threads`, `fds` | `num_threads()`, `num_fds()` | cheap |
| `connections`, `listening_ports` | already collected | kept for the inspector tab |
| identity | `pid`, `ppid`, `name`, `cmdline`, `create_time` | `started_token = f"{create_time:.3f}"` |

Missing metrics are stored as `NULL`, not 0, and rendered as **gaps**.

Host strip (bottom status bar, idea from ProcessSpy): overall CPU %, RAM %, disk read/write B/s, network
down/up B/s, uptime — one extra `psutil` call per tick, stored in `activity_host_sample`.

---

## 6. Storage

### 6.1 Principles

- Extend the existing `DistrictDatabase` (`tools/district/storage.py`, WAL SQLite under `~/.district`) —
  same connection discipline, same corruption handling ("setting aside unusable files").
- **Explicit transaction boundaries** (`PY-RES-0005`): one transaction per sample batch.
- All integers (no floats) to keep rows small and comparisons exact.
- Idempotent `CREATE TABLE IF NOT EXISTS`, versioned by a `schema_version` row (`PY-IO-0005`).

### 6.2 Schema

```sql
CREATE TABLE IF NOT EXISTS activity_process (
    session_uuid  TEXT    NOT NULL,
    pid           INTEGER NOT NULL,
    started_token TEXT    NOT NULL,                 -- create_time, protects against pid reuse
    parent_pid    INTEGER NOT NULL,
    parent_token  TEXT    NOT NULL DEFAULT '',
    name          TEXT    NOT NULL,
    command       TEXT    NOT NULL,
    first_seen_ms INTEGER NOT NULL,
    last_seen_ms  INTEGER NOT NULL,
    state         TEXT    NOT NULL CHECK (state IN ('running','exited','lost')),
    exit_code     INTEGER,
    PRIMARY KEY (session_uuid, pid, started_token)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS activity_sample (        -- full resolution (hot)
    session_uuid  TEXT    NOT NULL,
    pid           INTEGER NOT NULL,
    started_token TEXT    NOT NULL,
    t_ms          INTEGER NOT NULL,
    cpu_milli     INTEGER,                          -- percent × 10 (94.1 % -> 941)
    rss_kib       INTEGER,
    vms_kib       INTEGER,
    read_bps      INTEGER,
    write_bps     INTEGER,
    net_in_bps    INTEGER,
    net_out_bps   INTEGER,
    threads       INTEGER,
    fds           INTEGER,
    PRIMARY KEY (session_uuid, pid, started_token, t_ms)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS activity_sample_time_idx ON activity_sample (t_ms);

CREATE TABLE IF NOT EXISTS activity_rollup (        -- 1-minute buckets (cold)
    session_uuid  TEXT    NOT NULL,
    pid           INTEGER NOT NULL,
    started_token TEXT    NOT NULL,
    bucket_ms     INTEGER NOT NULL,                 -- start of the minute
    cpu_avg INTEGER, cpu_max INTEGER,
    rss_avg INTEGER, rss_max INTEGER,
    read_bytes INTEGER, write_bytes INTEGER,        -- summed over the bucket
    net_in_bytes INTEGER, net_out_bytes INTEGER,
    samples INTEGER NOT NULL,
    PRIMARY KEY (session_uuid, pid, started_token, bucket_ms)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS activity_host_sample (
    t_ms INTEGER PRIMARY KEY, cpu_milli INTEGER, mem_pct INTEGER,
    disk_read_bps INTEGER, disk_write_bps INTEGER, net_down_bps INTEGER, net_up_bps INTEGER
);

CREATE TABLE IF NOT EXISTS activity_io (            -- shell stdin/stdout/stderr, timestamped
    session_uuid TEXT    NOT NULL,
    seq          INTEGER NOT NULL,                  -- monotonically increasing per session
    t_ms         INTEGER NOT NULL,
    pid          INTEGER NOT NULL DEFAULT 0,        -- foreground process when known
    stream       TEXT    NOT NULL CHECK (stream IN ('in','out','err')),
    data         BLOB    NOT NULL,                  -- raw bytes incl. ANSI, ≤ 4 KiB per row
    PRIMARY KEY (session_uuid, seq)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS activity_io_time_idx ON activity_io (session_uuid, t_ms);
```

`cpu_milli` stores **percent × 10**, so one core at 100 % is 1000 and values above 1000 are valid on multi-core.

### 6.3 Retention and sizing

| Tier | Interval | Retention default | Rows (14 procs) | Approx. size |
|---|---|---|---|---|
| `activity_sample` | 2 s (1 s while a viewer has the page open and the window is *Live*) | **1 h** | 14 × 1800 = 25 200 | ≈ 1.2 MB |
| `activity_rollup` | 1 min | **7 days** | 14 × 10 080 = 141 120 | ≈ 7 MB |
| `activity_io` | per chunk | **last 20 000 rows or 24 h per session** | variable | ≈ 2–10 MB |

Formula: `rows/h = processes × 3600 / interval`. Defaults are **settings** (`district activity retention …`), not
constants. A janitor runs after each rollup pass: roll up samples older than 1 h, delete rolled-up samples,
delete rollups older than 7 d, then `PRAGMA incremental_vacuum`.

### 6.4 Identity and the tree

A process is `(session_uuid, pid, started_token)`. The tree edge is `(parent_pid, parent_token)`; the parent
token is resolved from `activity_process` at first sight (parent seen first because `ProcessInspector.descendants`
walks root-down). Orphans (parent not seen) attach to the session root and are flagged `lost_parent`.

State machine per process: `running → exited` (observed disappearance with exit code if the parent reaped it
through District's hooks) or `running → lost` (sampler was down when it vanished).

---

## 7. Rendering algorithms

### 7.1 Time → x

`x% = (t − window.from) / (window.to − window.from) × 100`. Window `Live` slides with `now`.
Quarter ruler: ticks at 15 min with two minor ticks (every 5 min) **marks only** (no minute numbers); labels are
muted, medium weight.

### 7.2 Bars

A bar is `[first_seen, last_seen or now]`. Per bar, `n = max(4, round(width% / pitch))` buckets are drawn;
bucket value = **max** of samples in the bucket (peaks must stay visible), normalised against the **column max
over the current window** with a square-root curve for the *tree cells* and linear for the *bars*.

### 7.3 Connectors (finish → start)

For consecutive siblings `prev, next` (in current sort order = start time):
`end = prev.end`, `start = next.start`; if `start ≥ end` draw
`M end,y_prev H gx V y_next H start` with `gx = min(end+1.2, (end+start)/2)` (percent units),
else (concurrent) draw nothing. Lines are drawn **behind** bars and under the cursor line.

### 7.4 Emphasis and tint tables

| Distance from selected | Row opacity | Column tint (selected metric / others) |
|---|---|---|
| 0 (selected) | 1.00 | `0x4a` / `0x30` |
| 1 (parent or child) | 0.72 / 0.80 | `0x34` / `0x1e` |
| 2 | 0.58 / 0.64 | `0x24` / `0x14` |
| 3 | 0.44 / 0.48 | `0x18` / `0x0c` |
| unrelated | 0.28 | `0x0c` / `0x06` |

(Tint alpha is appended to the metric hue as `#RRGGBBAA`; in production these are catalog tokens.)

### 7.5 Overlay baseline alignment (requested fix)

Mirrored series (disk, network) are authored around `y = 50`. In the overlay they are **remapped to the shared
bottom baseline** with `translate(0,100) scale(1,2) translate(0,-50)`, applied identically to their area, line
and clip path; a 1 px baseline is drawn at `y = 100`. Strokes use `vector-effect: non-scaling-stroke`.

### 7.6 Shell I/O alignment with the timeline

Cursor `t`: current line = last row with `t_ms ≤ t`. Span `[a,b]`: in-span = rows with `a ≤ t_ms ≤ b`; first and
last in-span rows receive edge lines. Rendering is by **row windowing** (≈ 60 rows around the focus) with
`content-visibility: auto`; ANSI is parsed by the existing `ansi.js` into spans with token classes (§9.5).

---

## 8. Backend design (Python ≥ 3.13, `AGENTS.md` rules apply)

### 8.1 Modules

| New file | Responsibility |
|---|---|
| `tools/district/activity_model.py` | frozen `kw_only` dataclasses: `ProcessKey`, `ProcessIdentity`, `ProcessSample`, `HostSample`, `SeriesPoint`, `ActivityQuery`, enums (`ActivityMetric`, `ProcessState`, `IoStream`) |
| `tools/district/activity_store.py` | `ActivityStore` — schema, batched writes, rollup, retention, range queries; uses `DistrictDatabase`'s connection |
| `tools/district/activity_sampler.py` | `ActivitySampler` — one collection pass, delta math, state machine, `start()/stop()` lifecycle |
| `tools/district/activity_io.py` | `ActivityIoRecorder` — receives timestamped PTY chunks, redacts, chunks, writes |
| `tools/district/activity_api.py` | `ActivityRoutes` (FastAPI handlers, mirrors `web_api.py::ApiRoutes`) |
| `tools/district/web/js/activity/*.js` | front end (§9) |

### 8.2 Key types

```python
@dataclass(frozen=True, slots=True, kw_only=True)
class ProcessKey:
    session_uuid: str
    pid: int
    started_token: str

@dataclass(frozen=True, slots=True, kw_only=True)
class ProcessSample:
    key: ProcessKey
    t_ms: int
    cpu_milli: int | None
    rss_kib: int | None
    vms_kib: int | None
    read_bps: int | None
    write_bps: int | None
    net_in_bps: int | None
    net_out_bps: int | None
    threads: int | None
    fds: int | None

class Clock(Protocol):
    def now_ms(self) -> int: ...
```

`ActivitySampler.__init__(*, collector: ResourceCollector, store: ActivityStore, clock: Clock,
interval_ms: int, network: NetworkProbe | None)` — **all collaborators injected** (`PY-OOP-0004`), so tests use a
fake clock and a fake psutil (`ProcessProtocol` already exists for this).

### 8.3 Sampling loop and threading

- One sampler per District web server (not per browser): it **replaces** the per-consumer
  `WebDashboard._sample_loop`'s history side effect; the loop still serves the live payload, and the new sampler
  runs on its own `asyncio.TaskGroup` child using `asyncio.to_thread` for the blocking psutil/nettop work
  (`PY-ASY-0005`).
- Cadence: `interval_ms` 2000; the sampler **never overlaps itself** (skips a tick and records a gap marker if
  the previous pass is still running).
- Batch write: one `executemany` per pass inside one transaction; failures are logged once at the owner
  (`PY-LOG-0004`) and the pass is retried next tick.
- Cancellation safe: `CancelledError` flushes the in-memory batch then re-raises (`PY-ERR-0008`).
- **Memory bound**: the in-memory ring used for the *Live* window is `deque(maxlen=900)` per process (30 min at
  2 s), owned by the sampler, cleared when the process is marked `exited` + 5 min.
- Network: `NetworkProbe` Protocol. macOS implementation runs `nettop -P -x -L 2 -J bytes_in,bytes_out`
  once per tick for **all** pids (one subprocess, no shell, `PY-SEC-0001`), parses CSV, maps pid → bytes, diffs
  against the previous tick. If the binary is missing or fails twice, `network_bytes_supported = False` and the
  Network column/widget show "not available on this system".

### 8.4 Queries (all bounded — `PY-API-0007`)

- `tree(session_uuids, from_ms, to_ms)` → processes overlapping the window with their lifetime and per-bucket
  heat values (max per bucket) for **all four** metrics so metric switching needs no refetch.
- `series(key, metric, from_ms, to_ms, max_points)` → picks tier by age (`activity_sample` if the window is
  within 1 h, else `activity_rollup`), then **min/max bucket downsampling** (two points per bucket, preserving
  peaks) to ≤ `max_points` (default 600, hard max 2000).
- `at(session_uuid, t_ms)` → every process's values at `t_ms` (nearest sample ≤ t, within 2 intervals else gap).
- `io(session_uuid, from_ms, to_ms, limit)` → rows ordered by `seq`, `limit ≤ 500`, cursor-paginated by `seq`.

### 8.5 Integration points (verified)

- `ResourceCollector.collect(entry=…)` (`resources.py`) already returns `ResourceSnapshot.processes` as
  `ProcessResource` (pid, parent_pid, name, command, cpu, rss, vms, read/write bytes, connections, ports). The
  sampler **reuses it** and adds `num_threads`, `num_fds`, `create_time` through the existing
  `ProcessProtocol` (extend the protocol; keep `partial` semantics).
- `ProcessInspector.descendants(root_pid=…)` (`process_tree.py`) supplies the tree.
- `storage.py` already has `processes(session_uuid, pid, started_token, command_id, observed_at)`: the new
  `activity_process` supersedes it for display but **keeps** it (it links a process to a District command).
  `command_output` (500 rows, untimestamped) stays for the existing transcript; `activity_io` is the
  timestamped replacement used only by Activity.
- `web.py::WebConstants.history_limit` (120) and `_record()` remain for the legacy sparklines until Activity
  ships, then are deleted (`PY-GEN-0006`).

---

## 9. Frontend design (ES modules, class-first — JavaScript standard)

### 9.1 Files

```text
tools/district/web/js/activity/
  activity.js        ActivityView        top-level controller (mount, routes, lifecycle)
  state.js           ActivityState       selection / metric / timeline / window + URL sync
  timeline.js        TimelineController  pointer-events state machine (cursor, span, move, resize, keyboard)
  gantt.js           Gantt               builds rows, bars, connectors; owns the overlay SVG
  tree.js            TreeTable           columns, sorting, fold state, emphasis
  heat.js            HeatScale           value → level (0–7) and level → data-level attribute
  widgets.js         Widgets             four stat·chart·stat panels + dropdown menus
  overlay.js         OverlayChart        combined chart, baseline alignment
  shellio.js         ShellIo             windowed I/O viewer, ANSI via ansi.js
  api.js             ActivityApi         fetch wrappers with AbortController, validation of JSON
  icons.js           MetricIcons         the four metric icons + menu icons (inline SVG strings)
```

All **static** members are arrow-function properties and **no inline event handlers**; one delegated listener
per container (`JS-DOM-0002`). Reads/writes are separated and scheduled in `requestAnimationFrame`
(`JS-BRO-0001/2`). Resize is coalesced (`JS-BRO-0005`). Network calls pass an `AbortSignal` (`JS-ASYNC-0002`);
parallel fetches are limited to a pool of 3 (`JS-ASYNC-0003`). Parsed JSON is validated at the boundary
(`JS-GEN-0064`). Large caches use `WeakMap` keyed by row elements (`JS-MEM-0002`).

### 9.2 Timeline controller (state machine)

```text
IDLE ──pointerdown──▶ PRESSED ──move < 4px──▶ (pointerup) CURSOR
                          └──move ≥ 4px──▶ DRAGGING_NEW ──pointerup──▶ SPAN
SPAN ──pointerdown on band──▶ MOVING ──pointerup──▶ SPAN
SPAN ──pointerdown on edge──▶ RESIZING ──pointerup──▶ SPAN
SPAN ──pointerdown outside──▶ PRESSED
```

Pointer capture on the chart; `touch-action: none` on the timeline strip only; time is derived from
`event.clientX` against a cached `getBoundingClientRect()` (refreshed on resize). Emits `timeline-change`
(debounced to rAF) consumed by `Widgets`, `ShellIo`, `Gantt` (cursor/band) — the only subscribers.

### 9.3 Gantt rendering

- DOM: one `.gt` container; a header; one row per visible process; **one overlay SVG** (gridlines, group lines,
  connectors, cursor/span lines, span band) placed **before** the rows so bars paint above lines.
- Bars: `div.b` with child `svg` of adjacent rects; thin variant `div.b.line` + two cap elements.
  Geometry uses runtime properties `--runtime-bar-left/-width` (JS) → alias tokens → CSS.
- Virtualization threshold: > 200 visible rows → render the window ±20 rows (row height is fixed per depth).
- Sort and fold mutate a view-model; DOM is patched by key (`data-process-key`), never rebuilt.

### 9.4 Widgets

`Widgets.render({process, metric, timeline, series})` is pure on its input; it creates SVG paths with a Catmull–Rom
→ cubic Bézier generator (same as the mockup generator) so curves are smooth; flat translucent fills; the
selected metric adds the stepped `clipPath` fill. Dropdowns are native `<select>`-like menus implemented as
`role="menu"` popovers using the Popover API with `anchor positioning` fallback (see
`modern-web-guidance` guidance when implementing).

### 9.5 ANSI

`ansi.js` already parses SGR for the terminal preview. Shell I/O reuses it and maps SGR to District tokens:
`30–37` → text/good/bad/warn/accent/magenta/cyan/muted; `1` bold; `2` dim; `7` reverse; `0` reset; unknown
sequences are dropped (never injected as HTML — text nodes only, `HTML-SEC-0002`).

### 9.6 Accessibility and security

- Roles: tree = `role="treegrid"` (rows `aria-level`, `aria-expanded`, `aria-selected`), headers
  `role="columnheader" aria-sort`; icons carry `aria-label`; colour is never the only cue (selected row has an
  edge + weight; heat has numbers in the columns).
- `prefers-reduced-motion`: no live-scroll animation; `forced-colors`: system colours for lines, markers, borders.
- Targets ≥ 44 px on touch (phone rows 44 px tall, tab bar icons 22 px).
- I/O capture is **owner-only**: viewers paired with a non-owner link receive process metrics but `/api/activity/io`
  returns 403 (reuse `WebDashboard.require_owner`). The recorder **redacts** known secret patterns
  (`Authorization:`, `*_TOKEN=`, `-----BEGIN … KEY-----`, District pairing tokens) before writing; redaction is
  on by default and documented.

---

## 10. API

All under `/api/activity`, JSON, authenticated by the existing pairing cookie (`require_session`); I/O requires
`require_owner`. Handlers live in `ActivityRoutes` and are registered like `ApiRoutes`.

| Method & path | Query | Returns |
|---|---|---|
| `GET /api/activity/capabilities` | — | `{network:bool, ioOps:bool, nettop:bool, intervalMs, retention:{sampleMs,rollupMs,ioRows}}` |
| `GET /api/activity/tree` | `from,to,shells=…,q` | processes in window + `heat[metric][bucket]` |
| `GET /api/activity/series` | `key,metric,from,to,maxPoints` | `{points:[{t,min,max}], tier, gaps:[[t0,t1]]}` |
| `GET /api/activity/at` | `session,t` | per-process values at `t` |
| `GET /api/activity/io` | `session,from,to,after,limit` | `{rows:[{seq,t,pid,stream,data(base64)}], next}` |
| `GET /api/activity/host` | `from,to` | host strip series |
| `WS /ws/activity` | — | `{"type":"sample","t":…,"processes":[…]}` deltas while a viewer is on *Live* |

Example — `GET /api/activity/series?key=u1:48213:1729872720.318&metric=mem&from=…&to=…&maxPoints=300`

```json
{
  "tier": "sample",
  "unit": "KiB",
  "points": [{"t": 1729872731000, "min": 41200, "max": 41800}],
  "gaps": [[1729872800000, 1729872806000]]
}
```

Contracts: `from/to` clamped to retention; `to − from ≤ 7 d`; `maxPoints ≤ 2000`; every list endpoint is
bounded; responses carry `ETag` for the *tree* endpoint; errors use the existing `HTTPException` mapping.
The WebSocket **never** carries I/O; I/O is pulled on demand (backpressure and owner check).

---

## 11. Revision backlog — requested after the last render, **not yet in the mockups**

Each item is a requirement for implementation and for the next mockup pass.

| # | Requirement |
|---|---|
| R1 | Widget titles show the metric **icon beside the text** (and a dropdown, §3.6) |
| R2 | Tree header **icons horizontally centred** in their columns |
| R3 | All segmented toggles use **equal-width** segments (15m/1h/24h highlight the same width) |
| R4 | Shell I/O panel must **not overflow the parent**: bounded height + internal scroll |
| R5 | Shell I/O renders **ANSI formatting** (colour, bold, dim) |
| R6 | Overlay chart: **shared bottom baseline/axis** for all series (§7.5) |
| R7 | Running processes (e.g. `cargo build`) use a **distinct bar colour** and run to "now" |
| R8 | Lines/band must **never paint over Gantt bars** (span band moves into the overlay SVG) |
| R9 | `claude` / `devin` / `codex` become **metadata pills next to the shell name** in the tree, not labels above bars |
| R10 | **Larger icons** in the left menu, tablet rail and phone tab bar (≥ 18–22 px, real SVG not glyphs) |
| R11 | **Token pills** in the title row (`Processes`, `Shells`, `Running`) and the phone subtitle |
| R12 | **Dropdown** on chart titles (Activity Monitor IO/DATA pattern), shown open on one widget |
| R13 | **Series swatches** in the side tables mapping rows to the two drawn series (§3.3) |
| R14 | Tree **sortable by any measure** (header chevron, siblings only) |
| R15 | Adopt ideas from the ProcessSpy / Activity Monitor screenshots (below) |

### 11.1 Ideas adopted from the reference screenshots

| Reference | Idea | Decision |
|---|---|---|
| ProcessSpy status bar (CPU/COR/GPU/RAM/DSK/NET + uptime) | slim **host strip** at the bottom | adopt (§5 host strip) |
| ProcessSpy inspector (Identity and Time, Process Details, Resource Usage, Hierarchy) | **command line** and "launched by" under the detail header; parent badge | adopt: `Command` row + `Parent` badge |
| ProcessSpy inspector tab icons (file, terminal, folder, network, env…) | tabs on the Shell I/O panel: *I/O · Files · Connections · Environment* (icons) | adopt (data from `ProcessResource.connections` already; files/env phase 2) |
| Process Triage "Top consumers" bars | ranked bars for the selected metric | **defer** (candidate for a second tab); not in v1 |
| Process Triage filter pills (Apple / 3rd party / Unsigned) | filter pills | adopt as `Running`, `Exited` pills in the title row |
| Activity Monitor IO/DATA dropdown | chart variant dropdown | adopt (§3.6) |
| ProcessSpy per-row sparklines | tiny sparkline per row | **reject** (the Gantt heat bar already shows the same time series) |

---

## 12. Testing and gates

| Layer | Tests |
|---|---|
| `activity_model` | construction/validation, `ProcessKey` equality, enum exhaustiveness |
| `activity_store` | schema creation idempotence, batch insert/replace, rollup correctness (property test: sum of rolled-up bytes equals sum of raw), retention janitor, corruption set-aside, PID-reuse (same pid, new token → new row) |
| `activity_sampler` | fake clock + `ProcessProtocol` fakes: delta maths (counter reset, first sample discard), gap marking, state machine (`running → exited/lost`), no-overlap tick, cancellation flush |
| `activity_io` | chunk splitting at 4 KiB, ANSI preserved, redaction patterns (positive and negative fixtures — `PY-TOO-0008` style) |
| `activity_api` | auth (viewer vs owner), bounds (`maxPoints`, window ≤ 7 d), pagination, ETag, 403 on I/O for non-owner |
| Downsampling | property: min/max bucket output always contains the global min and max of the input |
| JS (node `--test` + `sandbox-dom.mjs`) | `HeatScale` levels, `TimelineController` state machine (cursor, span, move, resize, keyboard), connector geometry, emphasis table, sorting stability, ANSI mapping |
| Browser | Playwright at **390 / 1440 / 1728** (also the Better Design dashboard-review captures), keyboard-only pass, forced-colors screenshot, reduced-motion |
| Repo gates | `ruff`, `basedpyright`, `exactus --lints`, `--coverage_tests --fail-under 90 --per-file-minimum 80`, `--docs`, CSS token audit; **no suppressions** |

Better Design MCP is **mandatory** for the UI work (per `~/.claude/CLAUDE.md`): `find-design-system` →
`get-ui-principle` / `get-ux-principle` → build → `get-review-rules`, `check-comprehension`, `inspect-spacing` →
`finalize-dashboard-review` must return VALID at 390/1440/1728.

---

## 13. Delivery plan

| Phase | Deliverable | Exit criteria |
|---|---|---|
| P0 | `activity_model`, `activity_store`, sampler (no UI), retention | store tests green; 1 h run produces ≤ 2 MB; no growth after rollup |
| P1 | API + capabilities + tree/series endpoints | contract tests; bounded queries |
| P2 | Static Activity tab: tree + Gantt (heat, connectors, emphasis, sort, fold) | visual match to §2; a11y tree semantics |
| P3 | Timeline controller (cursor, span) + widgets + overlay | state-machine tests; widgets follow selection |
| P4 | Shell I/O recorder + panel (ANSI, bounded) | redaction tests; owner-only |
| P5 | Host strip, dropdown variants, phone sheet, tablet/phone polish | 390/1440/1728 review VALID |
| P6 | Remove legacy `_record`/120-sample history | no references remain |

---

## 14. Open questions and calls made by the author

**Questions only the user can answer (they change what is built):**

1. **I/O capture and secrets.** Recording shell input/output persistently is sensitive (passwords typed into
   prompts, tokens in output). Defaults proposed: owner-only, redaction on, 24 h/20 000-row retention,
   per-shell opt-out. Confirm or change.
2. **Network per process.** Only macOS (`nettop`) can provide it. On Linux/Windows the column and widget show
   "not available". Acceptable for v1?
3. **Retention defaults.** 1 h at 2 s plus 7 days at 1 min (≈ 8 MB). Longer history (30 d) or a hard size cap?
4. **Span semantics on a running process.** When the span's right edge is "now", does it stay pinned to now
   (live-following) or freeze? Proposed: pinned when dragged to the right edge, frozen otherwise.

**Calls made by the author (not agreed in conversation — veto freely):**

- 2 s sampling, `cpu_milli = percent × 10`, `started_token` from `create_time`.
- Min/max bucket downsampling instead of LTTB (preserves peaks, simpler).
- One new table family instead of extending `processes`.
- `Running`/`Exited` as title-row filter pills; ranked "Top consumers" deferred.
- The sampler lives in the web server process (shared by all viewers), not in the daemon.

## 15. Appendix — artefacts

- Screenshots: `docs/superpowers/specs/assets/2026-10-25-district-activity/` (8 PNGs, mockup iteration 12).
- Mockup generators (throwaway, not in the repo): Python scripts that emit one HTML file; layout/CSS in
  the mockup is **not** production CSS and uses literal values that §4.4 forbids.
- Source files read while preparing this document: `tools/district/resources.py`, `process_tree.py`,
  `monitoring.py`, `storage.py`, `web.py`, `web_api.py`.
