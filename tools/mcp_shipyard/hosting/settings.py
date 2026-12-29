"""Configure shared MCP hosting independently of any application."""

from __future__ import annotations

from pathlib import Path
from platform import machine
from typing import ClassVar, Final, final

from pydantic import BaseModel, ConfigDict


@final
class Constants:
    """Define shared hosting defaults.

    Attributes:
        default_image: Operator-overridable Python image.
        upload_dir_mode: Private worker workspace mode.
        version: Shared hosting version.

    """

    default_image: Final[str] = "python:3.13-slim"
    upload_dir_mode: Final[int] = 0o777
    version: Final[str] = "0.2.0.dev0"


class HostingSettings(BaseModel):
    """Resolved configuration of one service instance.

    Attributes:
        uri_scheme: Application URI scheme.
        uri_issuer: Signed invitation issuer.
        uri_audience: Signed invitation audience.
        environment_prefix: Owned environment name prefix.
        environment_label: Container ownership label.
        webhook_signature_header: Application webhook signature header.
        api_keys: Credential entries ``owner|scope,scope|secret``.
        admin_key: Standalone administrator key, empty for none.
        image_name: Docker image reference jobs run.
        data_root: Directory holding uploads, artifacts and databases.
        host: Interface the HTTP server binds.
        port: TCP port the HTTP server binds.
        docker_executable: Docker CLI name or path.
        cpus: CPU share granted to one run.
        memory_mb: Memory in MiB granted to one run.
        pids: Process ceiling granted to one run.
        arch: Architecture the worker advertises.
        run_timeout_seconds: Longest one run may take.
        lease_seconds: Worker lease length.
        job_max_attempts: Most leases before a run fails for good.
        upload_max_bytes: Largest accepted upload archive.
        upload_max_files: Most members accepted in one archive.
        require_pinned: Whether the image must be digest-pinned.
        charter_backend: Public exposure backend or ``direct``.
        ws_poll_seconds: WebSocket polling interval.
        activity_stale_seconds: Silence after which a run looks stalled.
        telemetry_seconds: Seconds between telemetry samples.
        monitor_max_accesses: Access rows kept before trimming.
        monitor_max_telemetry: Telemetry rows kept before trimming.
        hook_poll_seconds: Seconds between webhook dispatcher sweeps.
        webhook_attempts: Most webhook deliveries to try.
        webhook_timeout_seconds: Per-attempt webhook socket timeout.
        webhook_progress_seconds: Minimum spacing of ``job.progress``
            deliveries; zero disables them.
        webhook_allow_insecure: Skip the public-HTTPS target policy.
        report_max_bytes: Largest single report the API returns.
        environment_image: Image session environments run; it must ship
            ``python3`` because the District lite shell is a zipapp.
        environment_idle_seconds: Idle time after which an environment is
            reaped; zero keeps environments until destroyed.
        environment_log_bytes: Most output bytes one log read returns.
        lite_archive: Prebuilt ``district-lite.pyz``; empty builds one
            from the repository sources on first use.
        public_url: Public base URL of the broker (for example a Charter
            tunnel); empty offers no public route.
        invitation_seconds: Lifetime of a signed invitation.
        trust_forwarded: Whether ``X-Forwarded-For`` names the caller;
            enable only behind a proxy that sets it.
        model_config: Pydantic settings: frozen, unknown keys rejected.

    """

    model_config: ClassVar[ConfigDict] = ConfigDict(
        frozen=True,
        extra="forbid",
    )
    uri_scheme: str = "shipyard"
    uri_issuer: str = "mcp-shipyard"
    uri_audience: str = "mcp-agent"
    environment_prefix: str = "mcp"
    environment_label: str = "mcp.environment"
    webhook_signature_header: str = "X-Shipyard-Signature"
    api_keys: tuple[str, ...] = ()
    admin_key: str = ""
    image_name: str = Constants.default_image
    data_root: str = "~/.mcp-shipyard"
    host: str = "127.0.0.1"
    port: int = 8730
    docker_executable: str = "docker"
    cpus: float = 2.0
    memory_mb: int = 2048
    pids: int = 256
    arch: str = machine()
    run_timeout_seconds: float = 900.0
    lease_seconds: float = 60.0
    job_max_attempts: int = 2
    upload_max_bytes: int = 268435456
    upload_max_files: int = 20000
    require_pinned: bool = True
    charter_backend: str = "direct"
    ws_poll_seconds: float = 0.5
    activity_stale_seconds: float = 5.0
    telemetry_seconds: float = 10.0
    monitor_max_accesses: int = 100000
    monitor_max_telemetry: int = 8640
    hook_poll_seconds: float = 0.5
    webhook_attempts: int = 3
    webhook_timeout_seconds: float = 10.0
    webhook_progress_seconds: float = 30.0
    webhook_allow_insecure: bool = False
    report_max_bytes: int = 33554432
    environment_image: str = "python:3.13-slim"
    environment_idle_seconds: float = 0.0
    environment_log_bytes: int = 65536
    lite_archive: str = ""
    public_url: str = ""
    invitation_seconds: float = 120.0
    trust_forwarded: bool = False

    @property
    def root(self: HostingSettings) -> Path:
        """Return the expanded data root.

        Returns:
            The data root as an absolute-capable path.

        """
        return Path(self.data_root).expanduser()

    @property
    def uploads_root(self: HostingSettings) -> Path:
        """Return the directory per-run workspaces live in.

        Returns:
            ``<data_root>/uploads``.

        """
        return self.root / "uploads"

    @property
    def artifacts_root(self: HostingSettings) -> Path:
        """Return the directory collected artifacts live in.

        Returns:
            ``<data_root>/artifacts``.

        """
        return self.root / "artifacts"

    @property
    def jobs_db(self: HostingSettings) -> Path:
        """Return the job queue database path.

        Returns:
            ``<data_root>/jobs.sqlite``.

        """
        return self.root / "jobs.sqlite"

    @property
    def hooks_db(self: HostingSettings) -> Path:
        """Return the webhook registry database path.

        Returns:
            ``<data_root>/hooks.sqlite``.

        """
        return self.root / "hooks.sqlite"

    @property
    def monitor_db(self: HostingSettings) -> Path:
        """Return the monitor database path.

        Returns:
            ``<data_root>/monitor.sqlite``.

        """
        return self.root / "monitor.sqlite"

    @property
    def environments_db(self: HostingSettings) -> Path:
        """Return the environment registry database path.

        Returns:
            ``<data_root>/environments.sqlite``.

        """
        return self.root / "environments.sqlite"

    @property
    def environments_root(self: HostingSettings) -> Path:
        """Return the directory holding environment workspaces.

        Returns:
            ``<data_root>/environments``.

        """
        return self.root / "environments"
