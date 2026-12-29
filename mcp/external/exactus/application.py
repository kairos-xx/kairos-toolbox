"""Adapt Exactus commands and report formats to the reusable MCP host."""

from __future__ import annotations

from importlib.resources import files
from typing import TYPE_CHECKING

from mcp_shipyard.models import ServerIdentity

from .activity import read_activity
from .reports import build_reports_zip, list_reports, read_report
from .settings import Constants

if TYPE_CHECKING:
    from pathlib import Path

    from mcp_shipyard.hosting.application import Progress
    from mcp_shipyard.hosting.models import JsonObject, Submission


class ExactusApplication:
    """Implement the application boundary; hosting owns all infrastructure."""

    @property
    def identity(self) -> ServerIdentity:
        """Return Exactus identity and packaged usage instructions.

        Returns:
            Application MCP identity.

        """
        return ServerIdentity(
            name="exactus-mcp",
            version=Constants.version,
            instructions=files(anchor="mcp.external.exactus")
            .joinpath(
                "templates",
                "instructions.tmd",
            )
            .read_text(encoding="utf-8")
            .strip(),
            authentication_error="Missing or invalid API key",
        )

    @staticmethod
    def command(*, submission: Submission) -> tuple[str, ...]:
        """Map Exactus's options without owning worker or transport behavior.

        Args:
            submission: Approved run options.

        Returns:
            Arguments interpreted by the prepared Exactus image entry point.

        """
        arguments: list[str] = []
        if submission.pipeline:
            arguments.extend(["--pipeline", submission.pipeline])
        elif submission.tools:
            arguments.extend(["--tools", *submission.tools])
        for pattern in submission.includes:
            arguments.extend(["--include", pattern])
        for pattern in submission.excludes:
            arguments.extend(["--exclude", pattern])
        return tuple(arguments)

    @staticmethod
    def activity(*, run_dir: Path, stale_seconds: float) -> Progress:
        """Read Exactus's activity format behind the shared progress port.

        Args:
            run_dir: Owned run workspace.
            stale_seconds: Producer silence budget.

        Returns:
            Consolidated Exactus progress.

        """
        return read_activity(run_dir=run_dir, stale_seconds=stale_seconds)

    @staticmethod
    def reports(*, run_dir: Path) -> tuple[JsonObject, ...]:
        """List Exactus report artifacts.

        Args:
            run_dir: Owned workspace.

        Returns:
            Exactus report metadata.

        """
        return tuple(
            entry.payload() for entry in list_reports(run_dir=run_dir)
        )

    @staticmethod
    def report(*, run_dir: Path, path: str, max_bytes: int) -> str:
        """Read an Exactus report with its traversal and size checks.

        Args:
            run_dir: Owned workspace.
            path: Report path relative to Exactus results.
            max_bytes: Read budget.

        Returns:
            Bounded report content.

        """
        return read_report(run_dir=run_dir, name=path, max_bytes=max_bytes)

    @staticmethod
    def archive(*, run_dir: Path) -> bytes:
        """Package only Exactus report artifacts.

        Args:
            run_dir: Owned workspace.

        Returns:
            Report ZIP bytes.

        """
        return build_reports_zip(run_dir=run_dir)
