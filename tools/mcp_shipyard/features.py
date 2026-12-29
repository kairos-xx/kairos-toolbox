"""Describe optional guest operations without depending on a VM backend."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, runtime_checkable

from .environments import DisposableEnvironment

if TYPE_CHECKING:
    from pathlib import Path

    from .environments import EnvironmentCommandResult
    from .models import JsonObject


class TerminalChannel(Protocol):
    """Own a bounded terminal stream until the environment is destroyed."""

    def read(self, *, maximum: int = 65536) -> bytes:
        """Read one bounded chunk, returning empty bytes at EOF.

        Args:
            maximum: Maximum bytes returned by one read.

        Returns:
            Terminal output bytes.

        """
        ...

    def write(self, *, data: bytes) -> None:
        """Write bounded terminal input without interpreting it on the host.

        Args:
            data: Raw input for the guest terminal.

        """
        ...

    def close(self) -> None:
        """Stop and reap the owned control process."""
        ...


@runtime_checkable
class ExtendedEnvironment(DisposableEnvironment, Protocol):
    """Provide optional operations within the same isolation boundary."""

    def open_terminal(self) -> TerminalChannel:
        """Open a guest terminal without enabling guest Internet access.

        Returns:
            Owned byte stream; closing its lease destroys all guest children.

        """
        ...

    def install_packages(
        self,
        *,
        wheels: tuple[Path, ...],
        system: bool,
    ) -> EnvironmentCommandResult:
        """Install only staged, approved wheel artifacts without index access.

        Args:
            wheels: Verified local wheel copies selected by the broker.
            system: Whether an explicit guest system-package grant applies.

        Returns:
            Actual offline pip outcome.

        """
        ...

    def request_resource(
        self,
        *,
        port: int,
        method: str,
        path: str,
        body: bytes,
        content_type: str,
    ) -> JsonObject:
        """Relay bounded HTTP to guest loopback without opening a host port.

        Args:
            port: Operator-approved guest service port.
            method: Allowed HTTP method.
            path: Relative HTTP request target.
            body: Bounded request body.
            content_type: Validated request media type.

        Returns:
            Bounded response status, headers and base64 content.

        """
        ...


@runtime_checkable
class SuspendableEnvironment(DisposableEnvironment, Protocol):
    """Retain a prepared worker's memory until its first tenant claims it."""

    def pause(self) -> None:
        """Suspend the owned guest without issuing any agent capability."""
        ...

    def resume(self) -> None:
        """Resume the same owned guest under its unchanged approved policy."""
        ...
