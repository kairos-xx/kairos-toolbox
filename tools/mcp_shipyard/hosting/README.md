# `hosting/`

Compose optional HTTP hosting with injected application behavior.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Compose optional HTTP hosting with injected application behavior.
- [`app.py`](app.py) — FastAPI application for the public application MCP service.
- [`application.py`](application.py) — Define the application boundary of the reusable pipeline host.
- [`archive.py`](archive.py) — Upload archive handling: format sniffing and quota-checked extraction.
- [`backend.py`](backend.py) — The execution-backend contract of session environments.
- [`base64_submit.py`](base64_submit.py) — Submit files or a zip for analysis through base64 ``GET`` requests.
- [`client.py`](client.py) — Describe optional environment clients without choosing a shell product.
- [`context.py`](context.py) — Shared wiring of the service's public surfaces.
- [`environment_jobs.py`](environment_jobs.py) — Jobs: commands run inside a session environment.
- [`environment_target.py`](environment_target.py) — A conjure backend as a maire install target.
- [`environments.py`](environments.py) — Session environments: one long-lived sandbox per agent session.
- [`errors.py`](errors.py) — Typed errors the application MCP service reports to its callers.
- [`hooks.py`](hooks.py) — Webhook hooks: durable subscriptions and event delivery.
- [`lite_access.py`](lite_access.py) — Access links: let an agent drive an environment from a single URL.
- [`managed.py`](managed.py) — Bind approved disposable-environment pipelines to authenticated surfaces.
- [`mcp_http.py`](mcp_http.py) — HTTP transport adapter for the Model Context Protocol.
- [`mcp_server.py`](mcp_server.py) — MCP tool server: JSON-RPC 2.0 over ``POST /mcp``.
- [`models.py`](models.py) — Shared value types of the application MCP service.
- [`monitor.py`](monitor.py) — Durable global monitor: every service access and machine telemetry.
- [`payload.py`](payload.py) — Stage the broker's installable payload.
- [`routes.py`](routes.py) — Where an agent can reach the broker, and signed invitations to do so.
- [`runtime.py`](runtime.py) — Composition root: build, start and stop every service component.
- [`service.py`](service.py) — Run orchestration: upload, queue, inspect and cancel application runs.
- [`settings.py`](settings.py) — Configure shared MCP hosting independently of any application.
- [`submitter.py`](submitter.py) — Run submission shared by the REST and MCP surfaces.
- [`supervisor.py`](supervisor.py) — Supervise the Docker containers that execute runs.
- [`telemetry.py`](telemetry.py) — Machine telemetry: host resources, queue depth and container count.
- [`worker.py`](worker.py) — Embedded job worker: lease queued runs and execute them in Docker.
- [`ws.py`](ws.py) — WebSocket surfaces: per-run progress and the global monitor feed.

### Subdirectories

- [`templates/`](templates/README.md) — This is JSON data, validated at load time. Application identity and usage prompts are supplied by each application adapter.

<!-- exactus:inventory:end -->
