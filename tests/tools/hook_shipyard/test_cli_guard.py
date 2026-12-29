"""Verify real CLI routing and native non-monitoring policy responses."""

from __future__ import annotations

from importlib import import_module
from io import BytesIO, StringIO, TextIOWrapper
from json import loads
from runpy import run_module
from typing import TYPE_CHECKING

import pytest
from hook_shipyard import event_name, provider
from hook_shipyard.cli import main
from hook_shipyard.guard import check_tool

from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path
    from types import ModuleType

    from hook_shipyard.models import JsonObject


def test_module_entry_point(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The renamed module exposes the same usable standalone CLI.

    Args:
        tmp_path: Isolated configuration root.
        monkeypatch: Supplies a noninteractive list command.

    """
    system: ModuleType = import_module(name="sys")
    cli: ModuleType = import_module(name="hook_shipyard.cli")
    output: StringIO = StringIO()
    monkeypatch.setattr(target=cli, name="stdout", value=output)
    monkeypatch.setattr(
        target=system,
        name="argv",
        value=[
            "hook_shipyard",
            "list",
            "--provider",
            "codex",
            "--root",
            str(object=tmp_path),
            "--owner",
            "example",
        ],
    )
    with pytest.raises(expected_exception=SystemExit) as captured:
        _ = run_module(
            mod_name="hook_shipyard",
            run_name="__main__",
            alter_sys=True,
        )
    expect(actual=captured.value.code, expected=0)
    check(condition="codex" in output.getvalue(), reason="renamed CLI failed")


@pytest.mark.parametrize(
    "name",
    ["claude-code", "codex", "cursor", "devin", "vscode"],
)
def test_non_monitoring_guard_native_contract(name: str) -> None:
    """All hosts can receive a policy decision without District.

    Args:
        name: Native host identifier.

    """
    field: str = "toolName" if name == "vscode" else "tool_name"
    denied: JsonObject = check_tool(
        host=provider(name=name),
        payload={field: "blocked"},
        blocked=frozenset({"blocked"}),
    )
    check(
        condition="deny" in str(object=denied)
        or "block" in str(object=denied),
        reason="denial missing",
    )
    expect(
        actual=check_tool(
            host=provider(name=name),
            payload={field: "safe"},
            blocked=frozenset({"blocked"}),
        ),
        expected={},
    )
    expect(
        actual=event_name(host=provider(name=name), phase="before_tool"),
        expected="preToolUse"
        if name in {"cursor", "vscode"}
        else "PreToolUse",
    )


def test_cli_install_list_uninstall(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The standalone manager creates native configuration and removes it.

    Args:
        tmp_path: Isolated configuration root.
        monkeypatch: Redirects stdout without changing real host settings.

    """
    module: ModuleType = import_module(name="hook_shipyard.cli")
    output: StringIO = StringIO()
    monkeypatch.setattr(target=module, name="stdout", value=output)
    base: list[str] = [
        "--provider",
        "vscode",
        "--project",
        "--root",
        str(object=tmp_path),
        "--owner",
        "formatter",
    ]
    expect(
        actual=main(
            arguments=[
                "install",
                *base,
                "--phase",
                "after_tool",
                "--command",
                "python format.py",
            ],
        ),
        expected=0,
    )
    check(
        condition=(tmp_path / ".github/hooks/kairos.json").is_file(),
        reason="native file missing",
    )
    expect(actual=main(arguments=["list", *base]), expected=0)
    expect(actual=main(arguments=["uninstall", *base]), expected=0)
    with pytest.raises(expected_exception=SystemExit):
        _ = main(arguments=["install", *base])
    with pytest.raises(expected_exception=SystemExit):
        _ = main(
            arguments=[
                "install",
                *base,
                "--phase",
                "unsupported",
                "--command",
                "guard",
            ],
        )


@pytest.mark.parametrize("raw", [b'{"tool_name":"Bash"}', b"[]", b"{}", b"{"])
def test_guard_cli_reads_bounded_json(
    raw: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The actual guard entry point emits JSON or a nonzero input error.

    Args:
        raw: Controlled stdin fixture.
        monkeypatch: Replaces caller-owned streams.

    """
    module: ModuleType = import_module(name="hook_shipyard.guard")
    reader: TextIOWrapper = TextIOWrapper(buffer=BytesIO(initial_bytes=raw))
    output: StringIO = StringIO()
    monkeypatch.setattr(target=module, name="stdin", value=reader)
    monkeypatch.setattr(target=module, name="stdout", value=output)
    if raw.startswith(b'{"tool_name"'):
        expect(
            actual=module.main(
                arguments=["--provider", "codex", "--deny-tool", "Bash"],
            ),
            expected=0,
        )
        result: JsonObject = loads(s=output.getvalue())
        check(
            condition="deny" in str(object=result),
            reason="guard allowed blocked tool",
        )
    else:
        with pytest.raises(expected_exception=SystemExit):
            _ = module.main(
                arguments=["--provider", "codex", "--deny-tool", "Bash"],
            )
