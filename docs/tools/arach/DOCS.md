# Download Manager

`tools/arach/core.py` is a dependency-free Python 3.13 HTTP downloader designed for concurrent batch transfers, range-based multi-connection downloads, terminal dashboards, machine-readable live activity, and final reports.

## Contents

```text
tools/arach/
├── __init__.py
├── __main__.py
├── README.md
└── core.py

examples/tools/arach/
├── __init__.py
├── __main__.py
├── example.py
└── README.md

tests/tools/arach/
├── __init__.py
├── test_arach.py
├── test_arach_example.py
└── README.md

docs/tools/arach/
└── DOCS.md
```

## Core model

There are two independent concurrency controls:

- `parallel` is the maximum number of files that may be active simultaneously.
- `max_connections` is the maximum number of HTTP transfer connections available globally.

The effective active-file ceiling is therefore:

```text
min(parallel, max_connections, remaining_files)
```

Each active file receives at least one connection. Spare connections can be assigned as additional byte-range transfers when the server supports ranges and the file is large enough to benefit.

### Example

With:

```text
parallel = 5
max_connections = 10
```

up to five files may be active. Five connections are initially needed to give every file one stream. The remaining five connections are distributed according to predicted ETA reduction.

With:

```text
parallel = 10
max_connections = 5
```

only five files can transfer at once because each active file requires at least one connection and only five connections exist globally.

## ETA-oriented connection allocation

The allocator does not simply give the largest file the largest number of connections.

For every candidate extra connection it estimates:

```text
current_eta = remaining_bytes / predicted_throughput(current_connections)
next_eta    = remaining_bytes / predicted_throughput(current_connections + 1)
eta_gain    = current_eta - next_eta
```

The next available connection goes to the file with the largest positive predicted ETA reduction, subject to the minimum useful range size.

This matters because HTTP servers and CDNs scale differently. One server may nearly double throughput with two connections; another may provide almost no gain beyond one connection.

## Runtime domain weights

Throughput observations are learned per normalized hostname and connection count.

Conceptually the runtime model is:

```text
domain -> connection_count -> {
    bytes_per_second,
    samples
}
```

Measurements use an exponential moving average controlled by `speed_alpha`. Learned values immediately influence later connection-allocation decisions in the same `DownloadManager` instance.

When no direct measurement exists, the scheduler uses a conservative diminishing-return cold-start model. Once observations are available, the nearest known connection count is used to predict unobserved counts.

The live activity document exposes the learned model under `domain_weights`.

## Redirects

Every request, whether the metadata `HEAD`, a ranged `GET`, or a single-stream `GET`, follows `301`, `302`, `303`, `307`, and `308` responses to their `Location` (absolute or relative), so the bytes written are always those of the final resource and never a redirect page. The rules are deliberately strict:

- At most 10 hops are followed; a longer chain or a loop raises `DownloadError` ("Too many redirects").
- Only `http` and `https` targets are accepted. A redirect to any other scheme raises "Unsupported or invalid URL".
- The `Range` header and request method are preserved across hops, and an `Authorization` header is dropped when a hop changes host.
- Any other `3xx` response, or a redirect without a `Location`, raises `DownloadError` ("HTTP <status>"). A `3xx` is never reported as a successful download.

The requested URL, not the redirect target, supplies the default output filename, so `https://example.invalid/latest` saved through a redirect keeps the name `latest` unless `Download.filename` is set.

## Multi-range downloads

A range-capable server advertises:

```http
Accept-Ranges: bytes
```

A multi-connection file is divided into non-overlapping inclusive byte intervals. Workers request intervals with:

```http
Range: bytes=<start>-<end>
```

Each worker writes directly to its correct offset in the temporary destination. Writes are synchronized, ranges are validated, and the completed intervals are merged before the temporary file is atomically promoted to the final path.

A segmented progress bar represents actual downloaded byte intervals. It can therefore look like:

```text
ubuntu.iso  [###----------------------------]
ubuntu.iso  [###------#######---------------]
ubuntu.iso  [###------##########--------##--]
```

Those islands correspond to real byte ranges, not decorative animation.

If range support is unavailable, the file falls back to one sequential connection.

## Dashboard

The terminal display contains:

1. a `TOTAL` aggregate progress row;
2. a dedicated `SPEED` row with instantaneous and average aggregate throughput;
3. active file rows.

Active file rows are sorted by completion percentage from highest to lowest.

Completed files disappear from the active rows. Newly scheduled files enter the available worker area. The number of reserved file rows is:

```text
min(parallel, max_connections, total_file_count)
```

If fewer files are active than the reserved capacity, the remaining rows are blank.

Column widths are stable within a frame and the layout is recalculated from the current terminal width, allowing the dashboard to react to terminal resizing.

ANSI styling is enabled only for an interactive terminal and respects `NO_COLOR` and `TERM=dumb`.

The dashboard internals live in the shared `vapour.progress` module: `DownloadManager` translates its `WorkerView` rows into `ProgressTrack` snapshots and delegates each frame to `render_dashboard()`. The same module provides the `ProgressRenderer`/`TransferWorker` abstractions other tools (such as `vapour`) reuse for uploads and downloads.

## Progress semantics

Known-size downloads use determinate progress.

Range downloads expose their completed intervals to the renderer, so the bar can contain multiple separated completed regions.

The renderer tracks:

- filename;
- expected bytes;
- downloaded bytes;
- percentage;
- instantaneous speed;
- ETA;
- phase;
- downloaded intervals.

Aggregate speed is shown independently as both instantaneous and run-average throughput.

## Public API

`tools.arach` exports `Download`, `DownloadError`, `DownloadManager`, and `main`, and re-exports the shared `vapour.progress` contracts — `ProgressRenderer`, `ProgressTrack`, `RenderBoard`, `TransferJob`, `TransferWorker` — so downstream tools can drive the same dashboard abstractions without depending on Arach internals.

### `Download`

```python
Download(
    url="https://example.invalid/archive.iso",
    filename="custom.iso",
)
```

`filename` is optional. If omitted, the final path component of the URL is used.

Unsafe names containing path separators, NUL, `.` or `..` are rejected.

`headers` is an optional tuple of `(name, value)` pairs sent with every request for that download (metadata `HEAD`, size probe, ranged and single-stream `GET`). They override Arach's defaults, so a caller can set a `User-Agent`, and they suit per-asset tokens and cookies:

```python
Download(
    url="http://cdn.example.invalid/BaseSystem.dmg",
    headers=(("Cookie", "AssetToken=..."), ("User-Agent", "InternetRecovery/1.0")),
)
```

### `DownloadManager`

Typical construction:

```python
manager = DownloadManager(
    output_dir="downloads",
    parallel=5,
    max_connections=10,
    chunk_size=256 * 1024,
    timeout=30.0,
    bar_width=30,
    refresh_interval=0.10,
    speed_alpha=0.25,
    activity=True,
    report="downloads/report.json",
)
```

Important constructor arguments:

| Argument | Meaning |
| --- | --- |
| `output_dir` | Destination directory |
| `parallel` | Maximum simultaneously active files |
| `max_connections` | Global HTTP transfer-connection ceiling |
| `chunk_size` | Bytes read from a response per local read |
| `timeout` | HTTP operation timeout |
| `bar_width` | Preferred progress-bar width before responsive adjustment |
| `refresh_interval` | Minimum progress-event/render sampling interval |
| `speed_alpha` | EMA weight for recent speed measurements |
| `activity` | Maintain `@activity.json` |
| `report` | Optional final report path |

Download:

```python
paths = manager.download(
    links=(
        "https://example.invalid/a.iso",
        Download(
            url="https://example.invalid/b.tar",
            filename="sdk.tar",
        ),
    ),
)
```

The returned tuple preserves input order.

### `.json`

After a completed run:

```python
report_text = manager.json
```

The property contains the same final report representation written by `report=`.

## Final report

The final report uses schema:

```text
arach-report/v1
```

Global fields include:

- start and finish timestamps;
- elapsed seconds;
- file count;
- total downloaded bytes;
- average throughput;
- configured `parallel`;
- configured `max_connections`;
- resolved output directory.

Each file includes:

- source URL;
- destination filename;
- final path;
- bytes;
- elapsed seconds;
- average bytes per second.

Example:

```json
{
  "schema": "arach-report/v1",
  "files": 2,
  "bytes": 10485760,
  "parallel": 5,
  "max_connections": 10,
  "downloads": []
}
```

## Activity heartbeat

Set:

```python
DownloadManager(..., activity=True)
```

or use the CLI `--activity` switch.

The manager atomically maintains:

```text
<output_dir>/@activity.json
```

Its schema is:

```text
arach-activity/v1
```

It contains:

- heartbeat timestamp;
- process ID;
- status;
- elapsed time;
- concurrency configuration;
- connection allocation policy;
- runtime domain throughput weights;
- instantaneous and average aggregate speed;
- global counts and byte totals;
- per-file phase, bytes, percentage, speed, and downloaded ranges.

Writes use a temporary file followed by atomic replacement, preventing readers from observing a partially serialized heartbeat.

The current policy identifier is:

```text
one-per-active-file-then-greedy-predicted-eta-reduction
```

## CLI

Basic use:

```bash
python -m tools.arach URL [URL ...]
```

Destination:

```bash
python -m tools.arach \
  -o downloads \
  URL1 URL2 URL3
```

Concurrency:

```bash
python -m tools.arach \
  --parallel 5 \
  --max-connections 10 \
  URL1 URL2 URL3
```

Short forms:

```bash
python -m tools.arach -j 5 -c 10 URL1 URL2
```

Activity heartbeat:

```bash
python -m tools.arach --activity URL1 URL2
```

Final report using the default filename:

```bash
python -m tools.arach --report URL1 URL2
```

Explicit report path:

```bash
python -m tools.arach --report reports/download.json URL1 URL2
```

Combined:

```bash
python -m tools.arach \
  -o downloads \
  -j 5 \
  -c 10 \
  --activity \
  --report downloads/report.json \
  URL1 URL2 URL3
```

## Demo

`examples/tools/arach/example.py` runs two independent loopback HTTP servers on dynamically selected ports.

No source files are created. Every response is generated from its requested byte offset.

The fast server uses the loopback hostname `127.0.0.1`; the deliberately throttled server is addressed as `localhost`. Both resolve locally but are distinct domain keys, allowing the runtime model to learn different throughput characteristics.

Run:

```bash
python -m examples.tools.arach
```

The demo downloads four synthetic resources:

- two from the fast server;
- two from the slow server.

It uses:

```text
parallel=4
max_connections=8
activity=True
```

and writes downloaded outputs plus:

```text
demo-downloads/
├── @activity.json
├── report.json
├── fast-linux.iso
├── fast-sdk.tar
├── slow-windows.iso
└── slow-tools.tar
```

The servers are always shut down in `finally`, including after download errors.

## Testing

The test suite uses only local loopback HTTP servers. It does not contact external services.

Run:

```bash
python -m pytest -q
```

Coverage gate:

```bash
python -m coverage erase
python -m coverage run --branch -m pytest -q
python -m coverage report -m --fail-under=90
```

The included configuration also permits:

```bash
python -m pytest
```

with coverage configuration stored in `pyproject.toml`.

At delivery time the measured result is:

```text
23 passed
tools/arach/core.py: 95%
overall:             95%
```

Coverage is branch-aware.

The tests cover:

- constructor validation;
- empty batches;
- URL and filename validation;
- HEAD metadata;
- ranged metadata fallback;
- missing-size failure;
- interval merge/split/coverage math;
- byte/speed/ETA formatting;
- runtime domain learning;
- ETA-driven allocation;
- progress-event draining;
- sequential transfers;
- multi-range reconstruction;
- final reports;
- activity heartbeat;
- duplicate destination rejection;
- malformed range-server behavior;
- partial-file cleanup;
- responsive rendering;
- sorted active rows;
- segmented bars;
- ANSI and indeterminate bars;
- atomic text replacement;
- CLI execution;
- unexpected HTTP metadata failures.

## `pyproject.toml`

The bundle contains a minimal test configuration with:

- Python 3.13 requirement;
- `pytest`;
- `coverage`;
- branch coverage;
- source restricted to `tools/arach/core.py`;
- `fail_under = 90`.

The downloader itself has no third-party runtime dependency.

## Failure behavior

The manager raises `DownloadError` for downloader-domain failures such as:

- invalid URL schemes;
- missing hostnames;
- unsafe destination filenames;
- duplicate destination filenames;
- unavailable size metadata;
- incomplete transfers;
- servers that advertise but fail to honor expected range semantics;
- an HTTP error status (`400` and above) on the size probe or on the download itself.

An error response is never saved as the file: a `403` from a CDN that rejects a missing token raises `DownloadError` ("HTTP 403") instead of leaving a small HTML page under the requested name.

Network-layer `urllib` errors are preserved where appropriate.

Temporary `.part` files are removed when a transfer fails through handled download/network/filesystem failure paths.

## Filesystem behavior

Completed data is written into `output_dir`.

Range transfers write to:

```text
.<filename>.part
```

and replace the final destination only after validation.

JSON state files use their own temporary file and atomic replacement.

## Threading and ownership

The caller thread owns:

- scheduling;
- progress arrays;
- visible worker state;
- rendering;
- final report generation.

Worker threads own blocking network operations.

Progress crosses the worker boundary through `queue.Queue` immutable `ProgressEvent` instances.

Multi-range writes use explicit locks. Executors are context-managed so shutdown is deterministic.

## Security notes

The implementation:

- accepts only HTTP and HTTPS URLs;
- validates destination basenames;
- does not allow URL-derived path traversal;
- does not execute downloaded content;
- does not shell out;
- does not require credentials or elevated privileges;
- writes only beneath the configured destination unless an explicit report path points elsewhere.

As with any downloader, the caller remains responsible for trusting the source and validating downloaded content authenticity when that matters.

## Performance considerations

Increasing `max_connections` does not guarantee higher throughput. Servers may throttle per client, per IP, per domain, or per object. More connections can also increase latency, server load, and local resource consumption.

The runtime domain model exists specifically to avoid assuming linear scaling.

`MIN_RANGE_SIZE` prevents connections from being spent on very small byte ranges.

For large local-network or high-bandwidth/high-latency transfers, increasing both `chunk_size` and `max_connections` may help. For constrained servers, the learned model should reduce the attractiveness of additional connections as observations accumulate.

## Limitations

The current implementation learns domain weights only during the lifetime of one `DownloadManager` instance; it does not persist historical domain performance between processes.

Connection allocation is recalculated when scheduling files. Existing in-flight range tasks are not preempted and repartitioned merely because a later sample changes the predicted optimum. This avoids cancellation/rewrite complexity and preserves deterministic byte ownership.

HTTP redirects follow `urllib` behavior. The learned domain key is derived from the configured resource URL hostname rather than a redirect chain's final hostname.

Authentication, resumable cross-process partial downloads, checksum manifests, retries/backoff, proxy configuration, and persistent performance history are outside the current contract.
