# `tools_pipelines/conjure/`

Declares the QEMU and Docker images required by this project while delegating
all acquisition, provisioning, and worker lifecycle mechanics to Conjure.
Provisioned archives are written below
`artifacts/tools_pipelines/conjure/images`, split into `vm` and `docker`.

`district_qualification.py` runs District's synthetic provider qualification
through Conjure's native runner on Linux, Windows, and macOS:
`python -m tools_pipelines.conjure.district_qualification`.
It needs installed District dependencies and emits a JSON evidence report.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Project-specific declarations for Conjure worker images.
- [`benchmark_payload.py`](benchmark_payload.py) — Generate one portable text result inside a benchmark worker.
- [`benchmark_provisioned_workers.py`](benchmark_provisioned_workers.py) — Benchmark the complete Conjure workflow for every provisioned worker.
- [`district_qualification.py`](district_qualification.py) — Qualify District on the current OS through Conjure native execution.
- [`provision_utm_worker.py`](provision_utm_worker.py) — Provision SSH inside a registered UTM guest through its guest agent.
- [`utm_qemu_export.py`](utm_qemu_export.py) — Declarative image pipeline for Conjure QEMU and Docker workers.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
