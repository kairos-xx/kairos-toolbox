"""Arach-backed Conjure image acquisition tests."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

from tools.conjure import qemu_images
from tools.conjure.qemu_images import BatchArchiveOptions, DownloadSpec, batch

from .helpers import expect

if TYPE_CHECKING:
    from pathlib import Path

    from tools.arach import Download


def test_batch_submits_all_downloads_to_one_arach_run(tmp_path: Path) -> None:
    """Conjure delegates the pending image set to Arach concurrently.

    Args:
        tmp_path: Isolated image workspace.

    """
    downloads: Path = tmp_path / "downloads"
    first: Path = downloads / "linux-arm64.download"
    second: Path = downloads / "linux-amd64.download"
    downloads.mkdir(parents=True)
    first.write_bytes(data=b"arm64")
    second.write_bytes(data=b"amd64")
    manager: MagicMock = MagicMock()
    manager.download.return_value = (first, second)
    archives: Path = tmp_path / "vm"
    with (
        patch.object(
            target=qemu_images,
            attribute="DownloadManager",
            return_value=manager,
        ) as manager_type,
        patch.object(
            target=qemu_images,
            attribute="extract_artifact",
            side_effect=(tmp_path / "arm-bundle", tmp_path / "amd-bundle"),
        ),
        patch.object(
            target=qemu_images,
            attribute="detect_identity",
            side_effect=(("linux", "arm64"), ("linux", "amd64")),
        ),
        patch.object(target=qemu_images, attribute="export") as exporter,
    ):
        batch(
            specs=(
                DownloadSpec(
                    name="linux-arm64",
                    url="https://example.invalid/arm64",
                ),
                DownloadSpec(
                    name="linux-amd64",
                    url="https://example.invalid/amd64",
                ),
            ),
            destination=tmp_path,
            qemu_img="qemu-img",
            keep_work=True,
            archive_options=BatchArchiveOptions(directory=archives),
        )
    manager_type.assert_called_once_with(output_dir=downloads)
    expect(actual=manager.download.call_count, expected=1)
    links: list[Download] = manager.download.call_args.kwargs["links"]
    expect(actual=len(links), expected=2)
    expect(actual=links[0].filename, expected="linux-arm64.download")
    expect(actual=links[1].filename, expected="linux-amd64.download")
    expect(actual=exporter.call_count, expected=2)
    expect(
        actual=exporter.call_args_list[0].kwargs["job"].archive,
        expected=archives / "linux-arm64-qemu.tar.xz",
    )
    expect(
        actual=exporter.call_args_list[1].kwargs["job"].archive,
        expected=archives / "linux-amd64-qemu.tar.xz",
    )
