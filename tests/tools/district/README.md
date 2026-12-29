# `tests/`

Point pytest at the workspace source root for package imports.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Tests for the District Terminal control plane.
- [`helpers.py`](helpers.py) — Assertion helpers and the shared HTTP response contract for tests.
- [`test_activity.py`](test_activity.py) — Tests for durable District Activity sensor data.
- [`test_activity_routes.py`](test_activity_routes.py) — Tests for the authenticated District Activity query routes.
- [`test_activity_sampler.py`](test_activity_sampler.py) — District Activity sampler locking and batch tests.
- [`test_agent_identity.py`](test_agent_identity.py) — Tests for provider-neutral agent identity resolution.
- [`test_attribution.py`](test_attribution.py) — Tests for deterministic attribution evidence resolution.
- [`test_bowman_api.py`](test_bowman_api.py) — District Terminal Bowman adapter tests.
- [`test_build_backend.py`](test_build_backend.py) — Verify packaged District integrations use canonical staging roots.
- [`test_cli_coverage.py`](test_cli_coverage.py) — Exercise the public CLI surface for coverage evidence.
- [`test_core.py`](test_core.py) — Tests for the shared-session service and repository.
- [`test_core_conpty.py`](test_core_conpty.py) — Cover ConPTY-backed session paths and daemon-control branches.
- [`test_daemon.py`](test_daemon.py) — Tests for the long-lived local control-plane daemon.
- [`test_district_commands.py`](test_district_commands.py) — Tests for the district command layer behind the web command palette.
- [`test_exposure.py`](test_exposure.py) — Tests for optional public exposure of the web dashboard.
- [`test_exposure_watch.py`](test_exposure_watch.py) — Tests for the watchdog that keeps the public route advertisement true.
- [`test_foundation.py`](test_foundation.py) — Tests for identity, buffers, privacy, process, and detection helpers.
- [`test_gate_coverage.py`](test_gate_coverage.py) — Close the aggregate Python coverage gate through public behavior.
- [`test_helpers.py`](test_helpers.py) — Tests for the assertion helpers' failure paths.
- [`test_host_info.py`](test_host_info.py) — Tests for the host facts shown on the dashboard overview.
- [`test_idle_cleanup.py`](test_idle_cleanup.py) — Test unattended cleanup, presence leases, and canonical read URLs.
- [`test_idle_policy.py`](test_idle_policy.py) — Idle-policy configuration loading, merging and validation tests.
- [`test_installer.py`](test_installer.py) — Tests for the District Terminal control-plane installer.
- [`test_installer_pyz.py`](test_installer_pyz.py) — Tests for the self-contained ``pyz`` install mode.
- [`test_integration_harness.py`](test_integration_harness.py) — Tests for District Terminal's integration qualification harness.
- [`test_integration_probe.py`](test_integration_probe.py) — Tests for the deterministic integration probe workload.
- [`test_invitation.py`](test_invitation.py) — Named shell invitations over the existing URI policy implementation.
- [`test_invitation_cli.py`](test_invitation_cli.py) — Invitation policy validation and ``--invite`` CLI tests.
- [`test_ipc.py`](test_ipc.py) — Tests for the authenticated local IPC layer.
- [`test_keys.py`](test_keys.py) — Tests for the key grammar behind keystroke-level input.
- [`test_lan_first_routes.py`](test_lan_first_routes.py) — Test that invitations prefer the host's local address when it is nearby.
- [`test_links.py`](test_links.py) — Tests for District's Bowman pairing-link integration.
- [`test_lite.py`](test_lite.py) — District lite archive, shell, and host-token contract tests.
- [`test_lite_jobs.py`](test_lite_jobs.py) — District lite detached-job tests, run against real processes.
- [`test_lite_remote.py`](test_lite_remote.py) — District lite host-token validation and receiver tunnel tests.
- [`test_native_build.py`](test_native_build.py) — Tests for building native installers with ``tools.stationer``.
- [`test_network_origin.py`](test_network_origin.py) — Test public-address discovery and the tunnel's client address.
- [`test_observer_authorization.py`](test_observer_authorization.py) — Observer authorization persistence tests.
- [`test_package_main.py`](test_package_main.py) — Cover the package ``__main__`` dispatch entry point.
- [`test_pairing.py`](test_pairing.py) — Tests for device pairing: signed tokens, the key file and LAN peers.
- [`test_passkeys.py`](test_passkeys.py) — Test WebAuthn ceremony state used by District mobile pairing.
- [`test_platform_identity.py`](test_platform_identity.py) — Tests for editor, surface and agent detection from native variables.
- [`test_portable_installer.py`](test_portable_installer.py) — Portable installer orchestration tests.
- [`test_process_tree.py`](test_process_tree.py) — Tests for portable process-tree inspection.
- [`test_public_link.py`](test_public_link.py) — Public link persistence and shortener tests.
- [`test_pyz_build.py`](test_pyz_build.py) — Tests for the single-source version and the ``.pyz`` build.
- [`test_qr.py`](test_qr.py) — Tests for the terminal QR code and the banner that carries the link.
- [`test_release.py`](test_release.py) — Tests for ``district --make-release``, a front end over stationer.
- [`test_remote_client.py`](test_remote_client.py) — Receiver-side host descriptor and persistent tunnel client tests.
- [`test_remote_pairing.py`](test_remote_pairing.py) — Test six-digit reverse approval for off-LAN mobile viewers.
- [`test_remote_pairing_api.py`](test_remote_pairing_api.py) — Test the local approval-code API used by native and future recognizers.
- [`test_selftest.py`](test_selftest.py) — Tests for the structured ``district --test`` self-check.
- [`test_settings_cli.py`](test_settings_cli.py) — Tests for ``--settings``, ``--version`` and update CLI wiring.
- [`test_small_coverage_gates.py`](test_small_coverage_gates.py) — Close small per-file coverage gates with public behavior.
- [`test_terminal_open.py`](test_terminal_open.py) — System-terminal launch selection tests.
- [`test_tui.py`](test_tui.py) — Tests for the dependency-free terminal dashboard.
- [`test_update.py`](test_update.py) — Tests for version checks, self-update, and update notices.
- [`test_uri_handler_command.py`](test_uri_handler_command.py) — Tests for how the OS URI handler invokes District Terminal.
- [`test_uri_registry.py`](test_uri_registry.py) — Tests for issuing, listing, revoking and redeeming district URIs.
- [`test_url_handler.py`](test_url_handler.py) — District Terminal URI handler tests.
- [`test_web_api.py`](test_web_api.py) — Tests for the command, host and URI endpoints of the web console.
- [`test_web_assets.py`](test_web_assets.py) — Tests of how the dashboard serves its static console assets.
- [`test_web_coverage.py`](test_web_coverage.py) — Exercise the public web-dashboard surface for coverage evidence.
- [`test_web_lan_first.py`](test_web_lan_first.py) — Test that a tunnelled browser on the host's network is moved onto it.
- [`test_web_pairing.py`](test_web_pairing.py) — End-to-end tests of device pairing in the web dashboard.
- [`test_web_remote_pairing.py`](test_web_remote_pairing.py) — Test public QR routing between LAN and reverse approval.
- [`test_web_static_helpers.py`](test_web_static_helpers.py) — Focused coverage for deterministic web and API helpers.
- [`test_web_takeover.py`](test_web_takeover.py) — Tests for replacing a previous District web server.

### Subdirectories

- [`integration/`](integration/README.md) — No direct files besides this README.
- [`js/`](js/README.md) — Tests for the small client that talks to the dashboard's API.

<!-- exactus:inventory:end -->
