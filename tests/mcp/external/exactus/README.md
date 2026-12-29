# `exactus_mcp/`

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Tests for the MCP services.
- [`test_archive.py`](test_archive.py) — Upload extraction: formats, quotas and every unsafe member.
- [`test_backend.py`](test_backend.py) — The Docker backend builds hardened containers; checked with a stand-in.
- [`test_base64_submit.py`](test_base64_submit.py) — Tests for submitting files or zips to exactus through base64 GETs.
- [`test_cli.py`](test_cli.py) — The broker command line: stage, configuration errors and serving.
- [`test_environment_api.py`](test_environment_api.py) — The environment routes and the runtime lifecycle, over a local backend.
- [`test_environments.py`](test_environments.py) — Session environments, end to end over a real local backend.
- [`test_lite_access.py`](test_lite_access.py) — Access links: one URL that opens an environment for an agent.
- [`test_payload.py`](test_payload.py) — The installable payload contains exactly what the broker imports.
- [`test_routes.py`](test_routes.py) — Route advertisement and signed invitations, as units and over HTTP.
- [`test_run_pipeline.py`](test_run_pipeline.py) — Runs from upload to reports, over the real service with fake Docker.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
