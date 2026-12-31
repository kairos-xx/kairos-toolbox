# `tools/`

Technical documentation for the companion tools.

<!-- exactus:inventory:start -->
## Directory contents

### Files

No direct files besides this README.

### Subdirectories

- [`arach/`](arach/README.md) — `tools/arach/core.py` is a dependency-free Python 3.13 HTTP downloader designed for concurrent batch transfers, range-based multi-connection downloads, terminal dashboards, machine-readable live activity, and final reports.
- [`bowman/`](bowman/README.md) — Bowman is the reusable URI security/trust layer under `tools/bowman`. District Terminal consumes Bowman through its own `bowman_api.py` adapter.
- [`agentbridge/`](agentbridge/README.md) — Review and readiness documentation for the owner-mediated local message bridge.
- [`charter/`](charter/README.md) — `tools.charter` exposes a local TCP port through a managed public endpoint — `ngrok`, `pinggy`, `tunnl`, `runlocal` or `direct` — with one layered settings system (`\[tool.charter\]`), a keep-alive/TTL lifecycle model and anonymous URL shortening. District Terminal and the stationer's remote workers consume it.
- [`conjure/`](conjure/README.md) — `conjure` is a host/guest-agnostic job execution layer for local hosts, QEMU virtual machines, and Docker containers.
- [`district/`](district/README.md) — Complete architecture, configuration and Python API reference for the District Terminal control plane.
- [`hook_shipyard/`](hook_shipyard/README.md) — The \[tool guide\](../../../tools/hook_shipyard/README.md) documents the CLI, Python API, provider contracts and local state. `ADR-0001-HOOK-OWNERSHIP.md` records the extraction from District and its security boundaries. `VALIDATION.json` records test scope, commands, artifact integrity and limits.
- [`local_access/`](local_access/README.md) — Documentation for `tools/local_access`: fail-closed LAN detection so tunnelled services can send local clients to a private `ip:port`.
- [`maire/`](maire/README.md) — `maire` installs, configures and uninstalls tools and plugins with reversible steps recorded in a receipt. See \[DOCS.md\](DOCS.md).
- [`mcp_shipyard/`](mcp_shipyard/README.md) — See \[the host guide\](../../../tools/mcp_shipyard/README.md) for the runnable example, public contracts and current provider limitations.
- [`persienne/`](persienne/README.md) — `tools/persienne/core.py` displays a compact desktop popup containing an internal title, QR image, message, two clickable links, and one **Close** button. It prefers the operating system's native UI stack and uses Tkinter only as the final fallback.
- [`qrpen/`](qrpen/README.md) — **QRpen** is a dependency-free Python 3.13+ QR encoder and renderer designed for embedding in applications, agent prompts, terminals, custom-URI workflows, and file-export pipelines. The Python API is the primary interface; the `qrpen` command is a thin adapter over it.
- [`stationer/`](stationer/README.md) — `tools.stationer` merges the release builder and the release control plane:
- [`vapour/`](vapour/README.md) — **Vapour** is a pluggable remote-storage manager for Python 3.13+, distributed on PyPI as `vapour`. A provider-neutral abstract layer defines the `StorageProvider` contract; each backend registers as an independent module. The bundled `terabox` backend runs through the unofficial `rclone-extra` build.

<!-- exactus:inventory:end -->
