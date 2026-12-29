# `tests/tools_pipelines/conjure/`

Tests the project-specific Conjure declaration and its CLI boundary.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Tests for Conjure project pipeline declarations.
- [`test_benchmark_provisioned_workers.py`](test_benchmark_provisioned_workers.py) — Tests for the provisioned Conjure worker benchmark pipeline.
- [`test_district_qualification.py`](test_district_qualification.py) — Verify qualification evidence and Conjure failure propagation.
- [`test_provision_utm_worker.py`](test_provision_utm_worker.py) — Tests for the UTM guest-agent SSH provisioner.
- [`test_utm_qemu_export.py`](test_utm_qemu_export.py) — Tests for the declarative Conjure image pipeline.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
# District qualification

`test_district_qualification.py` checks Conjure command routing, evidence,
failure propagation, and invalid timeout rejection.
