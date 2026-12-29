# `tools_pipelines/`

Project-level declarations that compose reusable toolbox services into
repeatable build and automation pipelines.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Declarative project pipelines backed by reusable toolbox services.

### Subdirectories

- [`conjure/`](conjure/README.md) — Declares the QEMU and Docker images required by this project while delegating all acquisition, provisioning, and worker lifecycle mechanics to Conjure. Provisioned archives are written below `artifacts/tools_pipelines/conjure/images`, split into `vm` and `docker`.

<!-- exactus:inventory:end -->
