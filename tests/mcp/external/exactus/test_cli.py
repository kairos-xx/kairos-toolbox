# Copyright (c) 2026 Project contributors.
"""The broker command line: stage, configuration errors and serving."""

from __future__ import annotations

from json import loads
from runpy import run_module
from typing import TYPE_CHECKING, Final, final

import pytest
from mcp_shipyard.hosting.mcp_http import McpHttp

from mcp.external.exactus import cli
from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path


@final
class Constants:
    """Fixed values of the CLI tests.

    Attributes:
        min_files: Fewest source files a real payload holds.

    """

    min_files: Final[int] = 50


def _config(*, base: Path, body: str) -> str:
    """Write a settings file.

    Args:
        base: Directory to write it in.
        body: Content of the ``[tool.exactus_mcp]`` table.

    Returns:
        Its path as text.

    """
    path: Path = base / "settings.toml"
    _ = path.write_text(
        data=f"[tool.exactus_mcp]\n{body}\n",
        encoding="utf-8",
    )
    return str(object=path)


def test_stage_needs_a_destination_and_reports_what_it_staged(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """``stage`` without ``--dest`` is a usage error; with it, JSON.

    Args:
        tmp_path: Per-test directory.
        capfd: Captures what the command writes.

    """
    expect(actual=cli.main(argv=["stage"]), expected=2)
    check(
        condition="stage needs --dest" in capfd.readouterr().err,
        reason="the usage error must say what is missing",
    )
    expect(
        actual=cli.main(
            argv=["stage", "--dest", str(object=tmp_path / "out")],
        ),
        expected=0,
    )
    report: dict[str, object] = loads(s=capfd.readouterr().out)
    check(
        condition=isinstance(report["files"], int)
        and report["files"] > Constants.min_files,
        reason=f"the payload looks empty: {report}",
    )
    check(
        condition=(tmp_path / "out" / "requirements.txt").is_file(),
        reason="requirements.txt must be written",
    )


def test_bad_configuration_is_a_usage_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No credentials, or an unknown setting, exits with status 2.

    Args:
        tmp_path: Per-test directory.
        monkeypatch: Isolates the per-user settings file.

    """
    monkeypatch.setenv(name="HOME", value=str(object=tmp_path))
    data: str = f'data_root = "{tmp_path / "data"}"'
    expect(
        actual=cli.main(argv=["--config", _config(base=tmp_path, body=data)]),
        expected=2,
    )
    expect(
        actual=cli.main(
            argv=[
                "--config",
                _config(base=tmp_path, body=f"{data}\nnonsense = 1"),
            ],
        ),
        expected=2,
    )


def test_serve_builds_the_runtime_and_stops_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``serve`` hands the app to the server with the configured address.

    Args:
        tmp_path: Per-test directory.
        monkeypatch: Isolates settings and replaces the HTTP server.

    """
    monkeypatch.setenv(name="HOME", value=str(object=tmp_path))
    seen: dict[str, object] = {}

    def fake_server(**kwargs: object) -> None:
        """Record how the server would have been started.

        Args:
            **kwargs: The server arguments.

        """
        seen.update(kwargs)

    monkeypatch.setattr(target=cli, name="run_server", value=fake_server)
    body: str = (
        f'data_root = "{tmp_path / "data"}"\n'
        'api_keys = ["alice|read|alice-alice-alice-alice"]'
    )
    expect(
        actual=cli.main(
            argv=[
                "--config",
                _config(base=tmp_path, body=body),
                "--port",
                "9123",
                "--host",
                "127.0.0.1",
            ],
        ),
        expected=0,
    )
    expect(actual=seen["port"], expected=9123)
    expect(actual=seen["host"], expected="127.0.0.1")


def test_the_module_launcher_and_the_mcp_protocol_load(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Run the relocated module launcher and import its MCP protocol.

    Args:
        monkeypatch: Supplies the launcher's command line.

    """
    monkeypatch.setattr(target="sys.argv", name=["exactus-mcp", "stage"])
    with pytest.raises(expected_exception=SystemExit) as raised:
        _ = run_module(mod_name="mcp.external.exactus", run_name="__main__")
    expect(actual=raised.value.code, expected=2)
    check(
        condition=hasattr(McpHttp, "handle"),
        reason="the MCP HTTP protocol must declare handle",
    )
