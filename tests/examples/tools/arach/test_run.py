# Copyright (c) 2026 Project contributors.
"""Tests for the runnable Arach example's CLI path."""

from __future__ import annotations

from io import StringIO
from typing import TYPE_CHECKING, Final, final

from examples.tools.arach import run
from tests.tools.stationer.helpers import check
from tools.arach.core import HttpRequest, HttpSession

if TYPE_CHECKING:
    from pathlib import Path

    from _pytest.monkeypatch import MonkeyPatch


def test_generated_server_supports_head_and_ranges() -> None:
    """Serve generated content without source files and honor byte ranges.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    config: run.ServerConfig = run.ServerConfig(
        label="test",
        delay_seconds=0.0,
        files={"generated.bin": 1024},
    )
    server, thread = run.start_server(config=config)
    try:
        port: int = server.server_address[1]
        url: str = f"http://127.0.0.1:{port}/generated.bin"
        request: HttpRequest = HttpRequest(
            url=url,
            method="GET",
            headers={"Range": "bytes=100-199"},
        )
        with HttpSession(request=request, timeout=2.0) as response:
            check(
                condition=response.status == Constants.http_partial,
                reason="expected 206 partial content",
            )
            check(
                condition=len(response.read()) == Constants.range_bytes,
                reason="expected exactly the requested range",
            )
            check(
                condition=response.headers["Content-Range"]
                == "bytes 100-199/1024",
                reason="unexpected Content-Range header",
            )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2.0)


def test_main_drives_the_cli_path_with_shell_flag(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    """Run the example through ``--shell`` and verify downloaded files.

    Args:
        tmp_path: Private directory standing in for artifacts.
        monkeypatch: Shrinks example files, passes ``--shell``, captures
            output.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    original: type[run.ServerConfig] = run.ServerConfig

    def small_config(
        *,
        label: str,
        delay_seconds: float,
        files: dict[str, int],
    ) -> run.ServerConfig:
        """Build a reduced deterministic example configuration.

        Args:
            label: Server label.
            delay_seconds: Requested server delay.
            files: Requested generated files.

        Returns:
            Reduced generated-content server configuration.

        """
        return original(
            label=label,
            delay_seconds=delay_seconds * 0.0,
            files=dict.fromkeys(files, Constants.file_bytes),
        )

    monkeypatch.setattr(target=run, name="ServerConfig", value=small_config)
    monkeypatch.setattr(target=run, name="argv", value=["run.py", "--shell"])
    # Isolate the download directory per worker — parallel shards must
    # not share the example's real artifacts/ tree.
    monkeypatch.setattr(target=run.Constants, name="artifacts", value=tmp_path)
    monkeypatch.setattr(target=run, name="stdout", value=StringIO())
    run.main()
    output: Path = run.Constants.artifacts
    check(
        condition=(output / "report.json").exists(),
        reason="report.json missing",
    )
    check(
        condition={path.name for path in output.iterdir()}
        >= {
            "fast-linux.iso",
            "fast-sdk.tar",
            "slow-windows.iso",
            "slow-tools.tar",
        },
        reason="downloaded files missing",
    )


def test_example_main_downloads_all_generated_files(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    """Run the complete two-server example with smaller generated resources.

    Args:
        tmp_path: Private directory standing in for artifacts.
        monkeypatch: Monkeypatch.

    Raises:
        AssertionError: If the operation cannot complete.

    """
    original: type[run.ServerConfig] = run.ServerConfig

    def small_config(
        *,
        label: str,
        delay_seconds: float,
        files: dict[str, int],
    ) -> run.ServerConfig:
        """Build a reduced deterministic example configuration.

        Args:
            label: Server label.
            delay_seconds: Requested server delay.
            files: Requested generated files.

        Returns:
            Reduced generated-content server configuration.

        """
        return original(
            label=label,
            delay_seconds=delay_seconds * 0.0,
            files=dict.fromkeys(files, Constants.file_bytes),
        )

    monkeypatch.setattr(target=run, name="ServerConfig", value=small_config)
    # Isolate the download directory per worker — parallel shards must
    # not share the example's real artifacts/ tree.
    monkeypatch.setattr(target=run.Constants, name="artifacts", value=tmp_path)
    monkeypatch.setattr(target=run, name="stdout", value=StringIO())
    run.main()
    output: Path = run.Constants.artifacts
    check(
        condition=(output / "report.json").exists(),
        reason="report.json missing",
    )
    check(
        condition=(output / "@activity.json").exists(),
        reason="@activity.json missing",
    )
    check(
        condition={path.name for path in output.iterdir()}
        >= {
            "fast-linux.iso",
            "fast-sdk.tar",
            "slow-windows.iso",
            "slow-tools.tar",
        },
        reason="downloaded files missing",
    )


@final
class Constants:
    """Group module-level constants.

    Attributes:
        file_bytes: Grouped module constant.
        http_partial: Grouped module constant.
        range_bytes: Grouped module constant.

    """

    file_bytes: Final[int] = 64 * 1024
    http_partial: Final[int] = 206
    range_bytes: Final[int] = 100
