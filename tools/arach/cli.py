# Copyright (c) 2026 Project contributors.
"""Command-line interface for the Arach parallel HTTP downloader."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from sys import argv

from tools.arach.core import DownloadManager, DownloadOptions


def main() -> None:
    """Run the command-line downloader."""
    parser: ArgumentParser = ArgumentParser(
        description="Parallel HTTP downloader.",
    )
    parser.add_argument("url", nargs="+", help="HTTP/HTTPS URL to download.")
    parser.add_argument(
        "-o",
        "--output-dir",
        default=".",
        help="Destination directory.",
    )
    parser.add_argument(
        "-j",
        "--parallel",
        type=int,
        default=5,
        help="Maximum simultaneously active files.",
    )
    parser.add_argument(
        "-c",
        "--max-connections",
        type=int,
        default=5,
        help="Maximum global HTTP transfer connections.",
    )
    parser.add_argument(
        "--report",
        nargs="?",
        const="download-report.json",
        default=None,
        help="Write the final JSON report; optionally specify its path.",
    )
    parser.add_argument(
        "--activity",
        action="store_true",
        help="Maintain <output-dir>/@activity.json while downloading.",
    )
    args: Namespace = parser.parse_args(args=argv[1:])
    manager: DownloadManager = DownloadManager(
        output_dir=args.output_dir,
        parallel=args.parallel,
        max_connections=args.max_connections,
        options=DownloadOptions(activity=args.activity, report=args.report),
    )
    manager.download(links=tuple(args.url))
    if args.report is None:
        return
