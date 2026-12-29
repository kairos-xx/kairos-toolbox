# Copyright (c) 2026 Project contributors.
"""Concurrent ETA-optimized HTTP downloader.

Re-exports the direction-neutral transfer abstractions from
``vapour.progress`` — ``ProgressTrack``, ``RenderBoard``, and the
``ProgressRenderer``/``TransferWorker`` contracts — so other tools can
drive the shared ANSI dashboard and implement transfer workers in either
direction.
"""

from tools.arach.cli import main
from tools.arach.core import Download, DownloadError, DownloadManager
from tools.arach.upload import (
    Upload,
    UploadError,
    UploadManager,
    UploadProvider,
)
from tools.vapour.progress import (
    DashboardStyle,
    ProgressRenderer,
    ProgressTrack,
    RenderBoard,
    TransferJob,
    TransferWorker,
)

__all__: tuple[str, ...] = (
    "DashboardStyle",
    "Download",
    "DownloadError",
    "DownloadManager",
    "ProgressRenderer",
    "ProgressTrack",
    "RenderBoard",
    "TransferJob",
    "TransferWorker",
    "Upload",
    "UploadError",
    "UploadManager",
    "UploadProvider",
    "main",
)
