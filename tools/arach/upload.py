# Copyright (c) 2026 Project contributors.
"""Concurrent provider-neutral upload orchestration for Arach."""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from threading import Lock
from time import monotonic
from typing import TYPE_CHECKING, Protocol

from tools.vapour.provider import RemoteEntry, TransferProgress

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path


class UploadProvider(Protocol):
    """Describe the storage operation required by the upload scheduler."""

    def upload(
        self,
        source: str | Path,
        destination: str,
        *,
        overwrite: bool = False,
        progress: Callable[[TransferProgress], None] | None = None,
    ) -> RemoteEntry:
        """Upload one file and return its remote metadata.

        Args:
            source: Existing local file.
            destination: Provider-relative remote filename.
            overwrite: Whether an existing destination may be replaced.
            progress: Optional provider progress callback.

        Returns:
            Uploaded remote entry metadata.

        """
        ...


@dataclass(frozen=True, slots=True, kw_only=True)
class Upload:
    """Describe one local file upload.

    Attributes:
        source: Existing local file.
        destination: Provider-relative remote filename.
        overwrite: Whether the destination may be replaced.

    """

    source: Path
    destination: str
    overwrite: bool = False


class UploadError(RuntimeError):
    """Indicate that an Arach upload batch could not complete."""


class UploadManager:
    """Upload files concurrently through one Vapour-compatible provider."""

    def __init__(self, *, provider: UploadProvider, parallel: int = 5) -> None:
        """Initialize the upload scheduler.

        Args:
            provider: Destination storage provider.
            parallel: Maximum concurrently active files.

        Raises:
            ValueError: If concurrency is not positive.

        """
        if parallel < 1:
            msg: str = "Upload parallelism must be positive"
            raise ValueError(msg)
        self._provider: UploadProvider = provider
        self._parallel: int = parallel

    def upload(
        self,
        *,
        uploads: Sequence[Upload],
        progress: Callable[[TransferProgress], None] | None = None,
    ) -> tuple[RemoteEntry, ...]:
        """Upload a batch while aggregating provider progress snapshots.

        Args:
            uploads: Ordered upload descriptions.
            progress: Optional aggregate batch progress callback.

        Returns:
            Remote entries in input order.

        Raises:
            UploadError: If destinations repeat or a provider transfer fails.

        """
        if not uploads:
            return ()
        self._validate(uploads=uploads)
        sizes: tuple[int, ...] = tuple(
            upload.source.stat().st_size if upload.source.is_file() else 0
            for upload in uploads
        )
        completed: list[int] = [0 for _ in uploads]
        speeds: list[float] = [0.0 for _ in uploads]
        lock: Lock = Lock()
        started: float = monotonic()

        def callback(*, index: int) -> Callable[[TransferProgress], None]:
            """Create one file-scoped aggregate callback.

            Args:
                index: Upload position in the batch.

            Returns:
                Provider progress callback for one upload.

            """

            def update(snapshot: TransferProgress) -> None:
                """Merge one provider snapshot into batch progress.

                Args:
                    snapshot: Latest provider progress sample.

                """
                with lock:
                    if len(uploads) == 1 and progress is not None:
                        progress(snapshot)
                        return
                    completed[index] = min(sizes[index], snapshot.transferred)
                    speeds[index] = snapshot.speed
                    if progress is not None:
                        progress(
                            TransferProgress(
                                transferred=sum(completed),
                                total=sum(sizes),
                                speed=sum(speeds),
                                elapsed=max(0.0, monotonic() - started),
                                errors=snapshot.errors,
                                transferring=sum(
                                    value < sizes[position]
                                    for position, value in enumerate(
                                        iterable=completed,
                                    )
                                ),
                            ),
                        )

            return update

        results: list[RemoteEntry | None] = [None for _ in uploads]
        with ThreadPoolExecutor(
            max_workers=min(self._parallel, len(uploads)),
            thread_name_prefix="arach-upload",
        ) as executor:
            pending: dict[Future[RemoteEntry], int] = {
                executor.submit(
                    self._provider.upload,
                    upload.source,
                    upload.destination,
                    overwrite=upload.overwrite,
                    progress=callback(index=index),
                ): index
                for index, upload in enumerate(iterable=uploads)
            }
            try:
                for future in as_completed(fs=pending):
                    index: int = pending[future]
                    results[index] = future.result()
                    with lock:
                        completed[index] = sizes[index]
                        speeds[index] = 0.0
            except Exception as error:
                for future in pending:
                    future.cancel()
                msg: str = f"Arach upload failed: {error}"
                raise UploadError(msg) from error
        if any(result is None for result in results):
            msg = "Arach upload completed without every result"
            raise UploadError(msg)
        return tuple(result for result in results if result is not None)

    @staticmethod
    def _validate(*, uploads: Sequence[Upload]) -> None:
        """Validate batch destinations and local sources.

        Args:
            uploads: Upload descriptions to validate.

        Raises:
            UploadError: If destinations repeat.

        """
        destinations: tuple[str, ...] = tuple(
            upload.destination for upload in uploads
        )
        if len(set(destinations)) != len(destinations):
            msg: str = "Upload destinations must be unique within a batch"
            raise UploadError(msg)
