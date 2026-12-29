"""Verify the generic MCP launcher's actual module and application loading."""

from __future__ import annotations

from importlib import import_module
from io import BytesIO, TextIOWrapper
from runpy import run_module
from typing import TYPE_CHECKING

import pytest
from mcp_shipyard.cli import main

from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from types import ModuleType


def test_module_launcher_loads_an_unrelated_application(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Run the real module entry point against the independent example.

    Args:
        monkeypatch: Temporarily supplies controlled streams and argv.

    """
    cli: ModuleType = import_module(name="mcp_shipyard.cli")
    runtime: ModuleType = import_module(name="sys")
    reader: TextIOWrapper = TextIOWrapper(
        buffer=BytesIO(
            initial_bytes=(
                b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n'
            ),
        ),
    )
    output: BytesIO = BytesIO()
    writer: TextIOWrapper = TextIOWrapper(buffer=output)
    monkeypatch.setattr(target=cli, name="stdin", value=reader)
    monkeypatch.setattr(target=cli, name="stdout", value=writer)
    monkeypatch.setattr(
        target=runtime,
        name="argv",
        value=[
            "shipyard",
            "serve",
            "--application",
            "examples.tools.mcp_shipyard.echo:create",
            "--principal",
            "example-user",
        ],
    )
    with pytest.raises(expected_exception=SystemExit) as captured:
        _ = run_module(mod_name="mcp_shipyard", run_name="__main__")
    expect(actual=captured.value.code, expected=0)
    check(
        condition=b'"echo"' in output.getvalue(),
        reason="independent application did not start",
    )


def test_launcher_rejects_code_in_place_of_a_module() -> None:
    """Agent-like executable expressions are never evaluated as factories."""
    with pytest.raises(expected_exception=SystemExit) as captured:
        _ = main(
            arguments=[
                "serve",
                "--application",
                "os.system('bad')",
                "--principal",
                "example-user",
            ],
        )
    expect(actual=captured.value.code, expected=2)
