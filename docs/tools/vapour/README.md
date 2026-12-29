# `vapour/`

**Vapour** is a pluggable remote-storage manager for Python 3.13+, distributed on PyPI as `vapour`. A provider-neutral abstract layer defines the `StorageProvider` contract; each backend registers as an independent module. The bundled `terabox` backend runs through the unofficial `rclone-extra` build.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`DOCS.md`](DOCS.md) — **Vapour** is a pluggable remote-storage manager for Python 3.13+, distributed on PyPI as `vapour`. A provider-neutral abstract layer owns the vocabulary — `StorageProvider`, `RemoteEntry`, `TransferProgress`, `ProviderConfig`, `ProviderOptions`, `StorageError` — and every backend is an independent module that registers a `StorageProvider` subclass under a short name. The `vapour` command is a thin adapter over the Python API.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
