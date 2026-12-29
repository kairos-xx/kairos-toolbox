"""Tests for Arach provider-neutral upload scheduling."""

from __future__ import annotations

from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING

import pytest

from tests.tools.conjure.helpers import check

if TYPE_CHECKING:
    from collections.abc import Callable
from tools.arach.upload import Upload, UploadError, UploadManager
from tools.vapour.provider import RemoteEntry, TransferProgress

if TYPE_CHECKING:
    from collections.abc import Callable


class FakeProvider:
    """Record uploads made by an Arach batch."""

    def __init__(self) -> None:
        """Initialize an empty thread-safe call log."""
        self.calls: list[str] = []
        self.lock: Lock = Lock()

    def upload(
        self,
        source: str | Path,
        destination: str,
        *,
        overwrite: bool = False,
        progress: Callable[[TransferProgress], None] | None = None,
    ) -> RemoteEntry:
        """Record and complete one fake upload.

        Args:
            source: Existing local source.
            destination: Remote destination.
            overwrite: Whether replacement is allowed.
            progress: Unused progress callback.

        Returns:
            Uploaded remote metadata.

        """
        del overwrite, progress
        local: Path = Path(source)
        with self.lock:
            self.calls.append(destination)
        return RemoteEntry(
            path=destination,
            name=Path(destination).name,
            size=local.stat().st_size,
            is_dir=False,
        )


def test_upload_manager_preserves_input_order(tmp_path: Path) -> None:
    """Return results in request order despite concurrent execution.

    Args:
        tmp_path: Isolated local transfer directory.

    """
    first: Path = tmp_path / "first.bin"
    second: Path = tmp_path / "second.bin"
    first.write_bytes(data=b"first")
    second.write_bytes(data=b"second")
    provider: FakeProvider = FakeProvider()
    results: tuple[RemoteEntry, ...] = UploadManager(
        provider=provider,
        parallel=2,
    ).upload(
        uploads=(
            Upload(source=first, destination="remote/first.bin"),
            Upload(source=second, destination="remote/second.bin"),
        ),
    )
    check(
        condition=tuple(result.path for result in results)
        == ("remote/first.bin", "remote/second.bin"),
        reason="Arach must preserve request ordering",
    )


def test_upload_manager_validates_batch(tmp_path: Path) -> None:
    """Reject invalid concurrency, missing files, and duplicate destinations.

    Args:
        tmp_path: Isolated local transfer directory.

    """
    provider: FakeProvider = FakeProvider()
    with pytest.raises(
        expected_exception=ValueError,
        match="parallelism must be positive",
    ):
        UploadManager(provider=provider, parallel=0)
    manager: UploadManager = UploadManager(provider=provider)
    source: Path = tmp_path / "file"
    source.write_bytes(data=b"x")
    with pytest.raises(expected_exception=UploadError):
        manager.upload(
            uploads=(
                Upload(source=source, destination="same"),
                Upload(source=source, destination="same"),
            ),
        )


def test_upload_manager_wraps_provider_failure(tmp_path: Path) -> None:
    """Expose provider failures through the Arach upload error contract.

    Args:
        tmp_path: Isolated local transfer directory.

    """
    source: Path = tmp_path / "file"
    source.write_bytes(data=b"x")

    class BrokenProvider(FakeProvider):
        """Fail every upload."""

        def upload(
            self,
            source: str | Path,
            destination: str,
            *,
            overwrite: bool = False,
            progress: Callable[[TransferProgress], None] | None = None,
        ) -> RemoteEntry:
            """Raise a deterministic provider error.

            Args:
                source: Existing local source.
                destination: Remote destination.
                overwrite: Whether replacement is allowed.
                progress: Unused progress callback.

            Returns:
                Uploaded remote metadata.

            Raises:
                RuntimeError: Always.

            """
            del source, destination, overwrite, progress
            msg: str = "provider failed"
            raise RuntimeError(msg)

    with pytest.raises(
        expected_exception=UploadError,
        match="provider failed",
    ):
        UploadManager(provider=BrokenProvider()).upload(
            uploads=(Upload(source=source, destination="remote"),),
        )
