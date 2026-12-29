# `conjure/`

Public API for host- and guest-agnostic execution backends.

`mcp_environments.py` provides the approved-template Docker adapter for
`mcp_shipyard.environments`. `bounded_output.py` bounds control-process output and
deadlines. See [the host policy guide](../mcp/README.md) for enforced permissions
and capabilities that are refused. General Conjure VM execution is not
equivalent to an audited MCP sandbox provider.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`QEMU_WORKERS.md`](QEMU_WORKERS.md) — Conjure treats QEMU archives and Docker archives as immutable worker images. Each `run` creates an isolated disposable instance, waits until it can execute commands, and returns connection metadata. Image preparation and worker state live under one images root; the project declaration at `tools_pipelines/conjure/utm_qemu_export.py` defaults that root to `artifacts/tools_pipelines/conjure/images`.
- [`__init__.py`](__init__.py) — Public API for host- and guest-agnostic execution backends.
- [`__main__.py`](__main__.py) — Module entry point for ``python -m tools.conjure``.
- [`archive_chunks.py`](archive_chunks.py) — Partition immutable Conjure archives into verified fixed-size chunks.
- [`attached.py`](attached.py) — Attach to an already-running SSH-capable VM.
- [`bounded_output.py`](bounded_output.py) — Capture a backend control process with output and lifetime bounds.
- [`cli.py`](cli.py) — Command-line interface for conjure backends.
- [`config.py`](config.py) — Immutable execution-backend configuration.
- [`docker.py`](docker.py) — Disposable and attachable Docker execution backend.
- [`docker_inventory.py`](docker_inventory.py) — Docker image and container discovery.
- [`errors.py`](errors.py) — Typed errors shared by every execution backend.
- [`http_control.py`](http_control.py) — Reusable bounded HTTP control-plane handler mechanics.
- [`inventory.py`](inventory.py) — Typed inventory records for Docker and QEMU resources.
- [`job_api.py`](job_api.py) — HTTP interface of the job service.
- [`job_artifacts.py`](job_artifacts.py) — Collect and package a job's output without trusting the container.
- [`job_blobs.py`](job_blobs.py) — Blob storage for job payloads and artifacts, local or S3-compatible.
- [`job_client.py`](job_client.py) — Typed client for the job service's REST interface.
- [`job_json.py`](job_json.py) — JSON value type shared by the job service and its client.
- [`job_ops.py`](job_ops.py) — Operational support for the job service.
- [`job_sandbox.py`](job_sandbox.py) — Build the locked-down ``docker run`` command for an untrusted job.
- [`job_security.py`](job_security.py) — Credential-scoped authorization and image-pinning policy for jobs.
- [`job_store.py`](job_store.py) — Durable job queue with leases, fencing tokens and absolute log cursors.
- [`job_worker.py`](job_worker.py) — Run queued jobs: lease, sandbox, stream logs, collect artifacts, report.
- [`job_zip.py`](job_zip.py) — Validate a submitted ZIP before any of it is extracted.
- [`local.py`](local.py) — Execution directly on the current host operating system.
- [`macos_account.py`](macos_account.py) — Create the first macOS account offline, from Recovery's Terminal.
- [`macos_boot.py`](macos_boot.py) — Assemble the OpenCore EFI that boots Intel macOS under QEMU.
- [`macos_recovery.py`](macos_recovery.py) — Acquire and verify Apple macOS recovery images without third parties.
- [`mcp_environments.py`](mcp_environments.py) — Provide hardened disposable Docker workers to the generic MCP pipeline.
- [`mcp_guest.py`](mcp_guest.py) — Build fixed guest programs for offline installs and HTTP resource relays.
- [`mcp_guest_ops.py`](mcp_guest_ops.py) — Share broker-controlled guest operations across Docker and VM workers.
- [`mcp_terminal.py`](mcp_terminal.py) — Own a raw terminal control process without allocating a host shell.
- [`mcp_vm.py`](mcp_vm.py) — Run disposable MCP workers over prepared Conjure QEMU overlays.
- [`mcp_vm_guest.py`](mcp_vm_guest.py) — Render fixed VM programs with data-only command arguments.
- [`models.py`](models.py) — Typed values returned by qemu-runner.
- [`network.py`](network.py) — Loopback networking helpers for automatic QEMU forwarding.
- [`process.py`](process.py) — Ownership of a detached QEMU system process.
- [`qemu_cli.py`](qemu_cli.py) — Batch CLI for standalone-QEMU images and container-like workers.
- [`qemu_console.py`](qemu_console.py) — Drive a QEMU guest's keyboard, pointer and screen through QMP.
- [`qemu_images.py`](qemu_images.py) — Standalone-QEMU image building: download, extract, export, docker.
- [`qemu_inventory.py`](qemu_inventory.py) — QEMU disk-image and running-process discovery.
- [`qemu_snapshot.py`](qemu_snapshot.py) — QEMU qcow2 and QMP snapshot management.
- [`qemu_workers.py`](qemu_workers.py) — Container-like worker lifecycle over QEMU VMs and Docker containers.
- [`registry.py`](registry.py) — Persistent named QEMU VM definitions.
- [`script_server.py`](script_server.py) — Hand generated scripts to a QEMU guest over loopback HTTP.
- [`settings.py`](settings.py) — Layered settings: defaults < user file < ``pyproject.toml`` < CLI.
- [`ssh_installer.py`](ssh_installer.py) — Provision OpenSSH through any existing Conjure execution channel.
- [`transport.py`](transport.py) — OpenSSH transport for Windows guests.
- [`utm.py`](utm.py) — Discover UTM-managed QEMU VMs and derive standalone QEMU commands.
- [`utm_runner.py`](utm_runner.py) — Run commands in a UTM guest through ``utmctl`` and the guest agent.
- [`vm.py`](vm.py) — Host- and guest-agnostic QEMU VM orchestration.
- [`vz_helper.py`](vz_helper.py) — Build and drive the Virtualization.framework helper for arm64 macOS.
- [`windows_images.py`](windows_images.py) — Build unattended, SSH-ready Windows QEMU worker images from ISOs.
- [`worker_bowman.py`](worker_bowman.py) — Bowman-signed machine references and Conjure worker actions.
- [`worker_project.py`](worker_project.py) — Declarative image acquisition, provisioning and archive production.

### Subdirectories

- [`images/`](images/README.md) — No direct files besides this README.
- [`templates/`](templates/README.md) — External deployment assets used by Conjure image builders and provisioners.
- [`vz/`](vz/README.md) — Provide conjure vz swift content.

<!-- exactus:inventory:end -->
