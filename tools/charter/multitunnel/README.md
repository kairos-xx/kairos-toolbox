# `multitunnel/`

Cross-platform multi-provider public tunnel manager and authenticated reverse proxy.

## Client address for upstream services

Each gateway listens on loopback only, so every request reaches it from the
provider's tunnel client. The gateway discards any `Forwarded`,
`X-Forwarded-*` and `X-Real-IP` the caller sent, then forwards one trusted
`X-Forwarded-For` value and `X-Forwarded-Proto: https`:

* Cloudflare services use `CF-Connecting-IP`, which Cloudflare's edge sets.
* Every other provider uses the last `X-Forwarded-For` hop, which is the one
  the provider's own edge appended; earlier entries are caller-controlled and
  are never read.
* A value that is not an IP address is dropped.

Upstreams such as District use this to tell whether a visitor shares the
host's network and can be sent to its local address instead of the tunnel.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Cross-platform multi-provider public tunnel manager.
- [`__main__.py`](__main__.py) — Run the multi-provider tunnel manager as a Python module.
- [`admin.py`](admin.py) — Administrator CLI for scoped credentials.
- [`advanced.py`](advanced.py) — Scoped multi-machine control.
- [`agent.py`](agent.py) — Outbound-only enrolled fleet agent with allowlisted remote operations.
- [`auth.py`](auth.py) — Provider-verified OAuth/OIDC login.
- [`cli.py`](cli.py) — Command-line entrypoint for provider login.
- [`config.py`](config.py) — Strict immutable TOML configuration for independently protected services.
- [`control.py`](control.py) — Authenticated fleet control API.
- [`credentials.py`](credentials.py) — Fail-closed OS credential storage with an environment-variable fallback.
- [`deployment.py`](deployment.py) — Validated staged configuration transactions and deterministic rollback.
- [`discovery.py`](discovery.py) — Opt-in local Docker inventory without executing discovered workloads.
- [`failover.py`](failover.py) — Health-hysteresis Cloudflare CNAME failover.
- [`gateway.py`](gateway.py) — Fail-closed ASGI HTTP streaming/WebSocket reverse proxy + OAuth gateway.
- [`gateway_runner.py`](gateway_runner.py) — Start one HTTP/WebSocket gateway on the loopback interface only.
- [`health.py`](health.py) — Independent upstream, local gateway and public HTTPS probes.
- [`native.py`](native.py) — Restrict native service-manager and inventory subprocess execution.
- [`operations.py`](operations.py) — Persistent audit events, bounded metrics, redaction and rate limiting.
- [`policy.py`](policy.py) — Per-route HTTP and WebSocket access rules layered over service policy.
- [`providers.py`](providers.py) — Provider-specific registration.
- [`recovery.py`](recovery.py) — SQLite online backup, schema migrations, recovery.
- [`registry.py`](registry.py) — Declarative logical-service endpoints.
- [`startup.py`](startup.py) — User-scoped launchd, systemd and Windows scheduled-start installers.
- [`supervisor.py`](supervisor.py) — Supervise gateways and tunnel client processes.
- [`telemetry.py`](telemetry.py) — Bounded OpenTelemetry-compatible trace contexts.
- [`trust.py`](trust.py) — Durable scoped operator credentials.
- [`tunnels.example.toml`](tunnels.example.toml) — Provide tunnels.example toml content.
- [`updater_agent.py`](updater_agent.py) — Opt-in automatic signed release polling.
- [`updates.py`](updates.py) — Signed release archive validation.

### Subdirectories

- [`web/`](web/README.md) — Secure, dependency-free operator dashboard.

<!-- exactus:inventory:end -->
