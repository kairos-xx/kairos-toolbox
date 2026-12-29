# Vapour

**Vapour** is a pluggable remote-storage manager for Python 3.13+, distributed on PyPI as `vapour`. A provider-neutral abstract layer owns the vocabulary — `StorageProvider`, `RemoteEntry`, `TransferProgress`, `ProviderConfig`, `ProviderOptions`, `StorageError` — and every backend is an independent module that registers a `StorageProvider` subclass under a short name. The `vapour` command is a thin adapter over the Python API.

TeraBox is the bundled backend, driven through an `rclone-extra` build that contains the unofficial `terabox` rclone backend. New providers do not touch the abstract layer: subclass `StorageProvider`, accept `ProviderConfig`, decorate with `@register_provider`, and `create_provider("<name>")` lazy-imports `vapour.<name>` on first use.

## Highlights

- One abstract `StorageProvider` contract: `check_connection`, `quota`, `ls`, `stat`, `mkdir`, `upload`, `download`, `upload_directory`, `download_directory`, `move`, `copy`, `delete`, `version`.
- Provider registry with decorator registration, sorted `provider_names()`, lazy module loading inside `create_provider()`, and duplicate-name rejection.
- Provider-neutral construction: `ProviderConfig` carries `credential`, `root`, `executable`, shared `ProviderOptions`, and a `parameters` bag for backend-specific settings.
- TeraBox backend parameters: `upload_threads` (default `2`) and `domain`.
- Credential safety: the TeraBox cookie is injected into the child-process environment (`RCLONE_CONFIG_TERABOX_PYTHON_*`) and never written to an rclone config file, logged, or printed.
- Transfer progress callbacks receive `TransferProgress` snapshots parsed from `rclone --use-json-log` stderr, streamed live through an `os.pipe` reader thread. Each snapshot also carries `files`: per-file `FileTransfer` entries decoded from the rclone `transferring` array, so callers can render per-file rows for uploads and downloads alike.
- `vapour.progress` is a backend-neutral progress layer shared with `tools.arach`: `ProgressTrack`/`RenderBoard` describe snapshots, `render_dashboard()`/`AnsiProgressRenderer` draw the fixed-height ANSI dashboard, `LineProgressRenderer` covers non-terminal output, and `ProgressRenderer`/`TransferWorker` are the abstract contracts other tools implement for either transfer direction.
- `vapour` CLI with `--provider`, `--root`, `--credential`, `--executable`, `--param KEY=VALUE`, `--timeout`/`--retries`/`--transfers`/`--checkers`, `--json`, and `--progress`. `--progress` renders the shared per-file dashboard on a terminal and plain progress lines otherwise, using `↑` markers for uploads and `↓` for downloads.

## Installation

```bash
pip install vapour
```

Requires Python 3.13+. The TeraBox backend additionally needs an `rclone-extra` executable on `PATH` (regular rclone lacks the `terabox` backend); point `--executable` at a custom location when needed.

## Python API

```python
from vapour import ProviderConfig, create_provider

provider = create_provider("terabox", config=ProviderConfig())
provider.check_connection()
print(provider.quota())

for entry in provider.ls("backups/", recursive=True):
    print(entry.path, entry.size, entry.modified)

entry = provider.upload("archive.tar", "backups/archive.tar")
local = provider.download("backups/archive.tar", "restore/archive.tar")
provider.delete("backups/old.tar")
```

Transfers stream progress when given a callback:

```python
from vapour import ProviderConfig, TransferProgress, create_provider

def report(update: TransferProgress) -> None:
    print(f"{update.percent:5.1f}%")

provider = create_provider(
    "terabox",
    config=ProviderConfig(credential="<ndus cookie>", root="backups"),
)
provider.upload("image.qcow2", "vms/image.qcow2", progress=report)
```

## CLI

```bash
export TERABOX_COOKIE='<browser ndus cookie>'

vapour providers                       # list registered backends
vapour check                           # verify account access
vapour quota [--json]
vapour ls [PATH] [--recursive] [--json]
vapour stat PATH [--json]
vapour mkdir PATH
vapour upload SRC DEST [--overwrite] [--progress]
vapour download SRC DEST [--overwrite] [--progress]
vapour upload-dir SRC DEST [--progress]
vapour download-dir SRC DEST [--progress]
vapour move SRC DEST
vapour copy SRC DEST
vapour delete PATH [--recursive]
vapour version                         # rclone-extra version

vapour --root backups --param upload_threads=4 quota
vapour --provider terabox --credential "$COOKIE" ls
```

Global flags configure the provider before the command runs:

| Flag | Meaning |
| --- | --- |
| `--provider NAME` | Registered backend (default `terabox`) |
| `--credential VALUE` | Session credential; falls back to provider environment lookup |
| `--root PATH` | Remote directory prefix for all operations |
| `--executable PATH` | Backend helper executable |
| `--param KEY=VALUE` | Provider-specific setting; repeatable |
| `--timeout SECONDS` | Per-operation timeout (default unlimited) |
| `--retries N` | Transfer retries (default 3) |
| `--transfers N` | Concurrent file transfers (default 2) |
| `--checkers N` | Concurrent remote checks (default 4) |
| `--json` | JSON output for `quota`, `ls`, `stat`, `upload` |
| `--progress` | Per-file transfer dashboard on a TTY, plain lines otherwise |

Exit status is `0` on success and `1` on failure; diagnostics go to stderr.

## TeraBox backend notes

- Authentication needs the `ndus` browser cookie: pass `--credential`, `ProviderConfig.credential`, or set `TERABOX_COOKIE`.
- Free accounts are limited to `TeraBoxProvider.FREE_MAX_FILE_SIZE` (4,000,000,000) bytes per upload; `upload` and `upload_directory` reject empty or oversized files before any transfer.
- `upload` refuses to clobber a remote file unless `overwrite=True`; `download` likewise guards existing local files.
- Remote paths are normalized and validated: absolute paths, `..`/`.` segments, and `:` are rejected.
- `--stats 1s --use-json-log` stderr is parsed line-by-line; malformed records are ignored so progress reporting never breaks a transfer.
- `--transfers`/`--checkers` forward to rclone's global concurrency flags, so parallel file movement is handled inside the backend rather than multiplied by callers.

## Shared progress layer

`vapour.progress` hosts the direction-neutral dashboard extracted from `tools.arach` so both projects render identical output. It is stdlib-only and ships inside the `vapour` distribution:

```python
from io import StringIO
from vapour.progress import (
    AnsiProgressRenderer, DashboardStyle, ProgressTrack, RenderBoard,
)

renderer = AnsiProgressRenderer(
    stream=StringIO(),
    style=DashboardStyle(ansi=True),
)
renderer.render(
    board=RenderBoard(
        aggregate_done=50,
        aggregate_total=100,
        instantaneous=10.0,
        average=10.0,
        tracks=(
            ProgressTrack(
                index=0, name="f.bin", size=100, done=50,
                speed=10.0, direction="up",
            ),
        ),
        capacity=1,
        initial=True,
    ),
)
renderer.close()
```

- `ProgressTrack`/`RenderBoard` describe one per-file row and one batch snapshot; `direction="up"` renders `↑`, `"down"` renders `↓`.
- `ProgressRenderer` implementations: `AnsiProgressRenderer` (TTY dashboard) and `LineProgressRenderer` (plain lines for pipes). `render_dashboard()` is the same frame function `tools.arach.core` delegates to; `DashboardStyle` groups the ANSI/glyph/bar-width/clock options both entry points share.
- `TransferWorker`/`TransferJob` formalize the per-job transfer contract for tools implementing their own engines.

## Writing a new provider

```python
from vapour.provider import (
    ProviderConfig, RemoteEntry, StorageProvider, register_provider,
)

@register_provider
class AcmeProvider(StorageProvider):
    name: ClassVar[str] = "acme"

    def __init__(self, *, config: ProviderConfig) -> None:
        super().__init__(config=config)
        self._client = AcmeClient(token=config.credential, root=config.root)

    # implement the abstract methods, returning RemoteEntry /
    # TransferProgress and raising StorageError (or a subclass) on failure
```

Save it as `vapour/acme.py` inside the package (or any importable module that registers on import) and `create_provider("acme")` resolves it. `--param` values arrive untouched in `config.parameters`, so provider-specific settings need no abstract-layer or CLI changes.

## License

MIT.
