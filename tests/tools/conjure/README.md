# `conjure/`

Additional AttachedVm coverage.

`test_bounded_output.py` exercises control-process output budgets and deadlines.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Tests for the conjure execution backends.
- [`helpers.py`](helpers.py) — Assertion helpers that avoid ``assert`` in test sources.
- [`test_archive_chunks.py`](test_archive_chunks.py) — Tests for native Conjure archive partitioning and reconstruction.
- [`test_attached_extra.py`](test_attached_extra.py) — Additional AttachedVm coverage.
- [`test_bounded_output.py`](test_bounded_output.py) — Exercise output limits and control-process cancellation without Docker.
- [`test_cli.py`](test_cli.py) — CLI coverage for conjure.
- [`test_config.py`](test_config.py) — Tests for immutable configuration validation.
- [`test_coverage_gates.py`](test_coverage_gates.py) — Target remaining backend lifecycle branches for coverage gates.
- [`test_docker.py`](test_docker.py) — Tests for the Docker execution backend.
- [`test_helpers.py`](test_helpers.py) — Coverage for the shared expectation helpers.
- [`test_inventory.py`](test_inventory.py) — Tests for resource discovery and attachment.
- [`test_job_api.py`](test_job_api.py) — Tests for the job HTTP interface.
- [`test_job_artifacts.py`](test_job_artifacts.py) — Tests for bounded collection and packaging of job artifacts.
- [`test_job_blobs.py`](test_job_blobs.py) — Tests for local and S3-compatible blob storage.
- [`test_job_client.py`](test_job_client.py) — Tests for the typed job client.
- [`test_job_ops.py`](test_job_ops.py) — Tests for metrics, tracing, webhooks and backups.
- [`test_job_sandbox.py`](test_job_sandbox.py) — Tests for the locked-down container command builder.
- [`test_job_security.py`](test_job_security.py) — Tests for the job credential model and image-pinning policy.
- [`test_job_store.py`](test_job_store.py) — Tests for the job queue, leases and log cursors.
- [`test_job_worker.py`](test_job_worker.py) — Tests for the job worker loop.
- [`test_job_zip.py`](test_job_zip.py) — Tests for submission ZIP validation.
- [`test_lifecycle.py`](test_lifecycle.py) — Lifecycle tests for the high-level QEMU controller.
- [`test_local.py`](test_local.py) — Tests for direct host execution.
- [`test_macos_account.py`](test_macos_account.py) — Tests for the offline first-account script run from macOS Recovery.
- [`test_macos_boot.py`](test_macos_boot.py) — Tests for the OpenCore EFI assembly used by the macOS image.
- [`test_macos_recovery.py`](test_macos_recovery.py) — Tests for the in-house Apple macOS recovery acquisition.
- [`test_main.py`](test_main.py) — Module entry-point coverage.
- [`test_mcp_environments.py`](test_mcp_environments.py) — Verify disposable Docker profiles reject unsupported or unknown inputs.
- [`test_mcp_guest_ops.py`](test_mcp_guest_ops.py) — Enforce package, shell and resource grants at the guest boundary.
- [`test_mcp_terminal.py`](test_mcp_terminal.py) — Verify bounded terminal frames and complete transport writes.
- [`test_mcp_vm.py`](test_mcp_vm.py) — Verify VM ownership and provisioning failure cleanup without live guests.
- [`test_more.py`](test_more.py) — Additional branch tests for process and transport behavior.
- [`test_network.py`](test_network.py) — Tests for automatic QEMU networking.
- [`test_process.py`](test_process.py) — Tests for QEMU subprocess ownership.
- [`test_qemu_console.py`](test_qemu_console.py) — Tests for driving a guest's keyboard, pointer and screen over QMP.
- [`test_qemu_image_acquisition.py`](test_qemu_image_acquisition.py) — Arach-backed Conjure image acquisition tests.
- [`test_qemu_images_legacy.py`](test_qemu_images_legacy.py) — Regression tests for Conjure QEMU image-building mechanics.
- [`test_qemu_snapshot.py`](test_qemu_snapshot.py) — Tests for qcow2 disk and QMP snapshot management.
- [`test_qemu_worker_actions.py`](test_qemu_worker_actions.py) — Regression tests for native Conjure worker actions.
- [`test_qemu_workers_legacy.py`](test_qemu_workers_legacy.py) — Regression tests for Conjure QEMU and Docker worker mechanics.
- [`test_qemu_workers_runtime.py`](test_qemu_workers_runtime.py) — Container-like QEMU worker runtime contract tests.
- [`test_registry.py`](test_registry.py) — Tests for persistent named VM definitions.
- [`test_script_server.py`](test_script_server.py) — Tests for the loopback script server used to feed a guest.
- [`test_settings.py`](test_settings.py) — Tests for layered conjure settings.
- [`test_ssh_installer.py`](test_ssh_installer.py) — Test transport-agnostic OpenSSH provisioning.
- [`test_transport.py`](test_transport.py) — Tests for SSH command construction and result handling.
- [`test_utm.py`](test_utm.py) — Tests for UTM QEMU VM discovery and standalone command derivation.
- [`test_utm_runner.py`](test_utm_runner.py) — Tests for the UTM guest-agent runner.
- [`test_vz_helper.py`](test_vz_helper.py) — Tests for building and driving the Virtualization.framework helper.
- [`test_vz_project.py`](test_vz_project.py) — Tests for Apple Silicon image declarations and the host-support rule.
- [`test_windows_images.py`](test_windows_images.py) — Windows ISO image-builder contract tests.
- [`test_worker_bowman.py`](test_worker_bowman.py) — Bowman machine-reference and Conjure action boundary tests.
- [`test_worker_project.py`](test_worker_project.py) — Declarative Conjure image-project orchestration tests.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
