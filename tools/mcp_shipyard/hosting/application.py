"""Define the application boundary of the reusable pipeline host."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from pathlib import Path

    from mcp_shipyard.models import ServerIdentity

    from .models import JsonObject, Submission


class Progress(Protocol):
    """Describe progress without prescribing a producer's report format."""

    @property
    def signature(self) -> str:
        """Return the current revision fingerprint.

        Returns:
            Stable fingerprint until progress changes.

        """
        ...

    @property
    def overall_fraction(self) -> float:
        """Return completion as a fraction.

        Returns:
            Completion in the interval from zero to one.

        """
        ...

    @property
    def alive(self) -> bool:
        """Return producer liveness.

        Returns:
            Whether the application reports a live producer.

        """
        ...

    @property
    def stalled(self) -> bool:
        """Return producer stall detection.

        Returns:
            Whether progress exceeded the application's silence budget.

        """
        ...

    def payload(self) -> JsonObject:
        """Return application-defined structured progress.

        Returns:
            Public progress data.

        """
        ...


class RunApplication(Protocol):
    """Supply only application commands, identity, progress and reports."""

    @property
    def identity(self) -> ServerIdentity:
        """Identify the application independently of its hosting service.

        Returns:
            MCP application identity and instructions.

        """
        ...

    def command(self, *, submission: Submission) -> tuple[str, ...]:
        """Translate approved application options to exact guest argv.

        Args:
            submission: Validated upload and application options.

        Returns:
            Guest command arguments for the registered pipeline.

        """
        ...

    def activity(self, *, run_dir: Path, stale_seconds: float) -> Progress:
        """Read application progress without exposing its format to hosting.

        Args:
            run_dir: Owned run workspace.
            stale_seconds: Configured stall budget.

        Returns:
            Producer-specific progress implementing the shared contract.

        """
        ...

    def reports(self, *, run_dir: Path) -> tuple[JsonObject, ...]:
        """List application reports.

        Args:
            run_dir: Owned run workspace.

        Returns:
            Application-defined report metadata.

        """
        ...

    def report(self, *, run_dir: Path, path: str, max_bytes: int) -> str:
        """Read one validated application report.

        Args:
            run_dir: Owned run workspace.
            path: Application-relative report path.
            max_bytes: Maximum returned bytes.

        Returns:
            Bounded report content.

        """
        ...

    def archive(self, *, run_dir: Path) -> bytes:
        """Package the application's reports.

        Args:
            run_dir: Owned run workspace.

        Returns:
            Application archive bytes.

        """
        ...
