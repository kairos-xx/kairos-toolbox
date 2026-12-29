"""Exercise native schemas, ownership, recovery and non-monitoring hooks."""

from __future__ import annotations

from json import dumps, loads
from typing import TYPE_CHECKING, cast

import pytest
from hook_shipyard import HookManager, HookSpec, provider

from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path

    from hook_shipyard.models import JsonObject, JsonValue


@pytest.mark.parametrize(
    ("name", "event"),
    [
        ("claude-code", "PreToolUse"),
        ("codex", "PreToolUse"),
        ("cursor", "preToolUse"),
        ("devin", "PreToolUse"),
        ("vscode", "preToolUse"),
    ],
)
def test_independent_owners_and_native_commands(
    tmp_path: Path,
    name: str,
    event: str,
) -> None:
    """Two tools can independently manage hooks without enabling monitoring.

    Args:
        tmp_path: Isolated settings root.
        name: Native host identifier.
        event: Host-native pre-tool event.

    """
    formatter: HookManager = HookManager(
        provider=provider(name=name),
        root=tmp_path,
        owner="formatter",
    )
    guard: HookManager = HookManager(
        provider=provider(name=name),
        root=tmp_path,
        owner="guard",
    )
    spec: HookSpec = HookSpec(
        event=event,
        command="python format.py",
        timeout=5,
    )
    _ = formatter.install(specs=[spec])
    _ = formatter.install(specs=[spec])
    _ = guard.install(specs=[HookSpec(event=event, command="python guard.py")])
    text: str = formatter.path.read_text(encoding="utf-8")
    expect(actual=text.count("python format.py"), expected=1)
    check(condition="district" not in text.lower(), reason="monitoring leaked")
    formatter.uninstall()
    text = formatter.path.read_text(encoding="utf-8")
    check(
        condition="guard.py" in text and "format.py" not in text,
        reason="wrong owner removed",
    )
    guard.uninstall()
    expect(actual=guard.inspect()["registrations"], expected=[])


def test_mixed_group_and_foreign_metadata_survive(tmp_path: Path) -> None:
    """Migration removes a command rather than its foreign siblings.

    Args:
        tmp_path: Isolated native configuration root.

    """
    manager: HookManager = HookManager(
        provider=provider(name="claude-code"),
        root=tmp_path,
        owner="district",
        legacy_flag="--claude-hook",
    )
    manager.path.parent.mkdir(parents=True)
    foreign: JsonObject = {
        "type": "command",
        "command": "echo --claude-hook is text",
    }
    manager.path.write_text(
        data=dumps(
            obj={
                "permissions": {"deny": ["x"]},
                "hooks": {
                    "PreToolUse": [
                        {
                            "matcher": "Bash",
                            "extra": "keep",
                            "hooks": [
                                {
                                    "type": "command",
                                    "command": "district --claude-hook",
                                },
                                foreign,
                            ],
                        },
                    ],
                },
            },
        ),
        encoding="utf-8",
    )
    manager.uninstall()
    data: JsonObject = loads(s=manager.path.read_text(encoding="utf-8"))
    expect(actual=data["permissions"], expected={"deny": ["x"]})
    check(
        condition="extra" in str(object=data)
        and "is text" in str(object=data),
        reason="foreign group destroyed",
    )


@pytest.mark.parametrize(
    "text",
    [
        "{",
        "[]",
        '{"hooks": []}',
        '{"hooks": {"PreToolUse": [1]}}',
        '{"hooks": {"PreToolUse": [{"hooks": 1}]}}',
    ],
)
def test_invalid_configuration_is_never_overwritten(
    tmp_path: Path,
    text: str,
) -> None:
    """Malformed native files stay byte-identical after a refused install.

    Args:
        tmp_path: Isolated root.
        text: Invalid native document.

    """
    manager: HookManager = HookManager(
        provider=provider(name="codex"),
        root=tmp_path,
        owner="guard",
    )
    manager.path.parent.mkdir(parents=True)
    manager.path.write_text(data=text, encoding="utf-8")
    with pytest.raises(expected_exception=(ValueError, TypeError)):
        _ = manager.install(
            specs=[HookSpec(event="PreToolUse", command="guard")],
        )
    expect(actual=manager.path.read_text(encoding="utf-8"), expected=text)


def test_failure_policy_is_not_silently_dropped(tmp_path: Path) -> None:
    """Only providers with the native option accept explicit fail-closed.

    Args:
        tmp_path: Isolated native configuration root.

    """
    cursor: HookManager = HookManager(
        provider=provider(name="cursor"),
        root=tmp_path,
        owner="guard",
    )
    _ = cursor.install(
        specs=[
            HookSpec(
                event="beforeShellExecution",
                command="guard",
                fail_closed=True,
            ),
        ],
    )
    check(
        condition='"failClosed": true'
        in cursor.path.read_text(encoding="utf-8"),
        reason="failure policy missing",
    )
    for name in ("claude-code", "codex", "devin", "vscode"):
        manager: HookManager = HookManager(
            provider=provider(name=name),
            root=tmp_path,
            owner="guard",
        )
        with pytest.raises(
            expected_exception=ValueError,
            match="cannot honor",
        ):
            _ = manager.install(
                specs=[
                    HookSpec(
                        event="PreToolUse",
                        command="guard",
                        fail_closed=True,
                    ),
                ],
            )
        check(
            condition=not manager.path.exists(),
            reason="unsupported policy wrote configuration",
        )


def test_migrated_command_with_new_foreign_sibling_survives_uninstall(
    tmp_path: Path,
) -> None:
    """A host or editor may add a new command inside an owned group.

    Args:
        tmp_path: Isolated native configuration root.

    """
    manager: HookManager = HookManager(
        provider=provider(name="codex"),
        root=tmp_path,
        owner="guard",
    )
    _ = manager.install(
        specs=[HookSpec(event="PreToolUse", command="guard", matcher="Bash")],
    )
    data: JsonObject = loads(s=manager.path.read_text(encoding="utf-8"))
    hooks: JsonObject = cast(typ="JsonObject", val=data["hooks"])
    entries: list[JsonValue] = cast(
        typ="list[JsonValue]",
        val=hooks["PreToolUse"],
    )
    group: JsonObject = cast(typ="JsonObject", val=entries[0])
    commands: list[JsonValue] = cast(typ="list[JsonValue]", val=group["hooks"])
    commands.append(
        {"type": "command", "command": "foreign"},
    )
    manager.path.write_text(data=dumps(obj=data), encoding="utf-8")
    manager.uninstall()
    text: str = manager.path.read_text(encoding="utf-8")
    check(
        condition="foreign" in text and '"guard"' not in text,
        reason="mixed group lost",
    )
