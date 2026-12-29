# `tools/`

[`hook_shipyard/`](hook_shipyard/README.md) manages native agent hooks independently of District.

Developer tools: the District Terminal control plane, the Bowman URI trust framework, and the stationer release tool.

The independent [`mcp_shipyard/`](mcp_shipyard/README.md) host supplies protocol, registry,
payload/response and disposable-environment contracts for arbitrary applications.

<!-- exactus:inventory:start -->
## Directory contents

### Files

No direct files besides this README.

### Subdirectories

- [`arach/`](arach/README.md) — Arach is the project-local concurrent HTTP downloader.
- [`bowman/`](bowman/README.md) — `nonces.py` supplies the restart-safe SQLite nonce ledger independently of any MCP application's route handlers. Its schema version is checked before use.
- [`charter/`](charter/README.md) — Public API and CLI for exposing a local TCP port through a managed charter: `ngrok`, `pinggy`, `tunnl`, `runlocal` or `direct` (no charter). The stationer's remote pull workers reuse this package when `--expose` selects a backend.
- [`conjure/`](conjure/README.md) — Public API for host- and guest-agnostic execution backends.
- [`district/`](district/README.md) — Native hook installation and ownership are delegated to \[`hook-shipyard`\](../hook_shipyard/README.md). District's provider modules retain session attribution handlers and their event selections; other tools can register hooks through Hook Shipyard without installing District monitoring. Invalid native documents are now refused instead of silently normalized or discarded.
- [`district_lite/`](district_lite/README.md) — `district-lite` is the standard-library-only receiver shell. It is released as one platform-neutral Python zipapp and has no FastAPI, PySide, tmux, or database dependency.
- [`hook_shipyard/`](hook_shipyard/README.md) — Install the standalone distribution and use its canonical import:
- [`local_access/`](local_access/README.md) — Fail-closed LAN detection. A service that is also reachable through a public tunnel (see `tools.charter`) can tell which clients sit on the same network and send them to the private `ip:port` instead.
- [`maire/`](maire/README.md) — Install, configure and uninstall tools and plugins with reversible steps recorded in a receipt.
- [`mcp_shipyard/`](mcp_shipyard/README.md) — Install the `mcp-shipyard` distribution and import `mcp_shipyard`:
- [`persienne/`](persienne/README.md) — Persienne native QR popup package.
- [`qrpen/`](qrpen/README.md) — **QRpen** is a dependency-free Python 3.13+ QR encoder and renderer designed for embedding in applications, agent prompts, terminals, custom-URI workflows, and file-export pipelines. The Python API is the primary interface; the `qrpen` command is a thin adapter over it.
- [`stationer/`](stationer/README.md) — Cross-platform release builder and publishing control plane.
- [`vapour/`](vapour/README.md) — **Vapour** is a pluggable remote-storage manager for Python 3.13+. A provider-neutral abstract layer defines the contract — `StorageProvider`, `RemoteEntry`, `TransferProgress`, `ProviderConfig`, and `ProviderOptions` — and each backend ships as an independent provider module registered under a short name. The `vapour` command is a thin adapter over the Python API.

<!-- exactus:inventory:end -->

- `bowman/` — reusable local URI trust, validity, tracing, authentication, and native-elevation framework.
- `district/` — cross-platform execution control plane for humans and coding agents.
- `stationer/` — builds `.pyz` archives and native installers for a Python project, and plans and executes versioned monorepo releases.
- `conjure/` — host- and guest-agnostic execution backends.
- `maire/` — installs, configures and uninstalls tools and plugins with reversible steps recorded in a receipt.
- `charter/` — managed public tunnels (ngrok, pinggy, tunnl, runlocal) for a local port.
