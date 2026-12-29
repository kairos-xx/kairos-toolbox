# `tools/`

One runnable example per tool. Each subdirectory is an importable
package whose `run.py` exercises the real `tools.<name>` API end to end
with commented, self-contained code.

`mcp_shipyard/` supplies the `examples.tools.mcp_shipyard.echo:create` factory
for the shared stdio launcher; its README documents the interactive invocation.

## Running

```bash
python examples/tools              # every tool example
python examples/tools arach bowman # only the named examples
python -m examples.tools.arach     # a single example by module path
```

Each example runs in its own interpreter (`python -m
examples.tools.<name>`), so per-tool import quirks and `argv` parsing
cannot leak between examples. Unknown names exit with status 2 and list
the choices.

The same selection also works through the parent runner:

```bash
python examples tools arach bowman
```

## Outputs

Examples write generated files under
`artifacts/examples/tools/<tool>/` at the repository root; several only
print to stdout. See each tool's README for what its example does and
produces.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — One runnable example per tool, plus the shared ``--demo`` dispatcher.
- [`__main__.py`](__main__.py) — Run all (or selected) tool examples as ``python examples/tools``.

### Subdirectories

- [`arach/`](arach/README.md) — Two loopback HTTP servers exercise the real downloader: a fast one on ``127.0.0.1`` and a deliberately delayed one on ``localhost``, so Arach's runtime domain weights learn the two hosts independently. Both servers synthesize file bytes on the fly (no source files exist) and honor HTTP ``Range`` requests.
- [`bowman/`](bowman/README.md) — Issues a capability-scoped ``DelegationGrant``, validates it back into a live token, then revokes it — while a hash-chained ``audit.jsonl`` records every operation. After the run, the example re-reads the chain and verifies link integrity, printing ``chain intact: True``.
- [`charter/`](charter/README.md) — Registers two ``CharterRecord`` tunnels in the JSON registry: one bound to this process (guaranteed alive) and one bound to an already-exited child (guaranteed dead). ``records()`` probes each stored pid and silently prunes dead entries — the listing printed before and after shows the self-healing behavior.
- [`conjure/`](conjure/README.md) — Runs the real ``JobApi`` on a loopback ``http.server``: ``Credentials`` authenticates an API key to a principal with ``submit``/``read`` scopes, ``SqlJobStore`` keeps the queue in in-memory SQLite, and ``serve`` binds it to an OS-chosen port. The example then submits a pinned-image job, reads it back, fetches metrics, and shows the 401/403 refusals the API returns for missing or under-scoped keys.
- [`district/`](district/README.md) — Writes synthetic ``ProcessSample`` rows (per-app CPU/memory/network snapshots) into the SQLite ``ActivityStore``, then queries them back through the same tree and series APIs the dashboard uses — printing the aggregated per-app totals and a CPU timeline.
- [`district_lite/`](district_lite/README.md) — Builds a self-contained ``client.pyz`` archive embedding a ``preset.json`` (environment id, bearer token, broker routes, expiry), then runs the real ``client_main`` against a scripted broker transport — no network. It submits a ``run -- echo example`` job, streams its logs, propagates the job exit status, and finally calls ``info`` to print the preset the archive actually carried.
- [`local_access/`](local_access/README.md) — Exercises the deterministic core of the local-access policy: ``LanPolicy.from_values`` parses CIDR networks, vouched listeners and excluded peers, then ``classify`` decides each request from two untrusted facts alone — the socket peer and the listener an adapter vouched for. Forwarding headers are deliberately never consulted; every case prints its ``LanDecision`` and machine-readable reason.
- [`maire/`](maire/README.md) — Stages the smallest legal maire package — a payload file plus an ``install.json`` manifest — inside the example's artifact tree, then runs ``installer_main`` with ``--dry-run``. Maire prints the planned actions (``PlacePayload``, ``CreateAlias`` …) with per-example ``--root``/``--bin-dir``/``--receipts`` targets, so nothing outside the staged tree would be touched even without the dry run.
- [`mcp_shipyard/`](mcp_shipyard/README.md) — `echo.py` defines a safe example application using `mcp_shipyard` only. `__init__.py` identifies the example package.
- [`persienne/`](persienne/README.md) — Runs the full argument-to-config pipeline — ``build_parser()`` + ``config_from_args()`` on the built-in ``--demo`` document — exactly as the CLI does, then prints the resulting ``PopupConfig`` (title, geometry, corner, timeout, topmost/borderless flags) and the bundled native helper templates persienne could delegate the window to on each platform. No display is required, so it runs anywhere.
- [`qrpen/`](qrpen/README.md) — Encodes a payload with ``QrApi.create`` (smallest QR version that fits), renders it through ``QrApi.render_terminal`` with a frame, and reports the rendered size via ``QrApi.text_size``. The terminal output is a scannable QR code.
- [`stationer/`](stationer/README.md) — Feeds a TOML build manifest through ``ManifestLoader`` against a throwaway project tree staged under the artifact directory — the loader validates required keys, resolvable paths and per-platform matrices into a ``BuildConfiguration``. Only ``macos`` and ``linux`` are selected; the ``windows`` section would need a real SSH identity file.
- [`vapour/`](vapour/README.md) — Plays a three-file transfer through the shared progress UI: three ``RenderBoard`` snapshots (starting, mid-flight, finished) rendered via ``render_dashboard`` — the same function the real loop calls per refresh — plus the standalone ``format_bytes``/``format_speed``/``format_duration`` helpers the CLI uses for summaries. Each snapshot is drawn as a full frame so every stage stays legible in non-TTY output.

<!-- exactus:inventory:end -->
