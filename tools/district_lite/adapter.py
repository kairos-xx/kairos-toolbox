"""Supply District-lite as an optional client of the neutral MCP host."""

from mcp_shipyard.hosting.client import ShellClient

from .archive import build_lite_archive
from .bootstrap import build_client, build_script, client_digest
from .jobs import Constants


def shell_client() -> ShellClient:
    """Describe District-lite without making the host depend on it.

    Returns:
        Explicit optional client integration.

    """
    return ShellClient(
        name="district-lite",
        jobs_dir=Constants.jobs_dir,
        artifacts_dir=Constants.artifacts_dir,
        id_pattern=Constants.id_pattern,
        archive=build_lite_archive,
        build_client=build_client,
        build_script=build_script,
        digest=client_digest,
    )
