# District lite

`district-lite` is the standard-library-only receiver shell. It is released as
one platform-neutral Python zipapp and has no FastAPI, PySide, tmux, or database
dependency.

`archive.py` builds deterministic client archives atomically. `bootstrap.py`
builds prepointed broker clients and POSIX download scripts with private scratch,
HTTPS validation and optional SHA-256 checks. Exactus broker routes supply the
checksum. These helpers do not grant guest network access or install a Windows
shell; a network-isolated guest requires artifact staging and a scoped control
channel. Never publish the preset or token-bearing client URL.

GitHub releases publish both a versioned archive and the stable
`district-lite.pyz` asset. `SHA256SUMS.txt` covers both names so receiver-side
launchers can verify the download before execution.

```bash
python district-lite-VERSION.pyz                 # create a six-character shell
python district-lite-VERSION.pyz 45a264          # enter a known shell
python district-lite-VERSION.pyz --host TOKEN 45a264
python district-lite-VERSION.pyz --encode-host 203.0.113.8 443 \
  --meta transport=reserved --meta name=sandbox
```

The `dlh1.` token is compressed and URL-safe, not encrypted or signed. It
contains a validated IP address, port, and bounded text metadata. Version 1
records the route in the child environment and deliberately marks tunnelling
as reserved. A later authenticated resolver can consume the same contract.

When full District is installed, lite delegates to `district ID`. Otherwise it
opens the platform shell with `DISTRICT_ID`, `DISTRICT_LITE=1`, and optional
`DISTRICT_HOST` environment variables.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Dependency-free District lite shell.
- [`__main__.py`](__main__.py) — Module entry point for the District lite shell and host-token codec.
- [`access.py`](access.py) — Preset client for a broker-managed environment, built from an access link.
- [`adapter.py`](adapter.py) — Supply District-lite as an optional client of the neutral MCP host.
- [`archive.py`](archive.py) — Build the ``district-lite.pyz`` zipapp environments run jobs through.
- [`bootstrap.py`](bootstrap.py) — Build prepointed District clients independently of their broker's tools.
- [`cli.py`](cli.py) — CLI logic for the dependency-free District lite shell and token codec.
- [`jobs.py`](jobs.py) — Detached jobs for the dependency-free District lite shell.
- [`pyproject.toml`](pyproject.toml) — Provide pyproject toml content.
- [`remote.py`](remote.py) — Standard-library receiver tunnel client used by the lite archive.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
