# Copyright (c) 2026 Project contributors.
"""Idle-policy configuration loading, merging and validation tests."""

from __future__ import annotations

from textwrap import dedent
from typing import TYPE_CHECKING

from district.idle_policy import IdlePolicy, IdlePolicyError
from district.product import state_directory

from .helpers import check, expect

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


def _raised(*, action: Callable[[], object]) -> bool:
    """Return whether calling ``action`` reports an invalid policy.

    Args:
        action: Zero-argument callable under test.

    Returns:
        Whether an ``IdlePolicyError`` was raised.

    """
    try:
        _ = action()
    except IdlePolicyError:
        return True
    return False


def _write(*, home: Path, content: str) -> None:
    """Persist one per-user idle policy file.

    Args:
        home: District home directory.
        content: JSON file content.

    """
    path: Path = state_directory(home=home) / IdlePolicy.config_name
    _ = path.write_text(data=content, encoding="utf-8")


def test_idle_policy_loads_defaults_and_saves_overrides(
    tmp_path: Path,
) -> None:
    """Defaults apply without files and saves round-trip.

    Args:
        tmp_path: Scratch home directory.

    """
    project: Path = tmp_path / "project"
    project.mkdir()
    policy: IdlePolicy = IdlePolicy.load(home=tmp_path, cwd=project)
    expect(actual=policy.enabled, expected=True)
    expect(actual=policy.timeout_seconds, expected=12.0 * 3600.0)
    expect(actual=policy.observer_lease_seconds, expected=15.0)
    custom: IdlePolicy = IdlePolicy(
        enabled=False,
        timeout_hours=2.0,
        observer_lease_seconds=30.0,
    )
    written: Path = custom.save(home=tmp_path)
    check(condition=written.is_file(), reason="the overrides are written")
    loaded: IdlePolicy = IdlePolicy.load(home=tmp_path, cwd=project)
    expect(actual=loaded.enabled, expected=False)
    expect(actual=loaded.timeout_hours, expected=2.0)
    expect(actual=loaded.observer_lease_seconds, expected=30.0)


def test_idle_policy_rejects_invalid_user_files(tmp_path: Path) -> None:
    """Malformed, non-object and wrong-typed files are rejected.

    Args:
        tmp_path: Scratch home directory.

    """
    _write(home=tmp_path, content="not json")
    check(
        condition=_raised(action=lambda: IdlePolicy.load(home=tmp_path)),
        reason="malformed JSON is rejected",
    )
    _write(home=tmp_path, content="[1, 2]")
    check(
        condition=_raised(action=lambda: IdlePolicy.load(home=tmp_path)),
        reason="non-objects are rejected",
    )
    _write(home=tmp_path, content='{"surprise": true}')
    check(
        condition=_raised(action=lambda: IdlePolicy.load(home=tmp_path)),
        reason="unknown settings are rejected",
    )
    _write(home=tmp_path, content='{"enabled": "yes"}')
    check(
        condition=_raised(action=lambda: IdlePolicy.load(home=tmp_path)),
        reason="enabled must be boolean",
    )
    _write(home=tmp_path, content='{"timeout_hours": true}')
    check(
        condition=_raised(action=lambda: IdlePolicy.load(home=tmp_path)),
        reason="timeout must be a number, not a bool",
    )
    _write(home=tmp_path, content='{"observer_lease_seconds": "15"}')
    check(
        condition=_raised(action=lambda: IdlePolicy.load(home=tmp_path)),
        reason="the lease must be a number",
    )
    _write(home=tmp_path, content='{"timeout_hours": 0}')
    check(
        condition=_raised(action=lambda: IdlePolicy.load(home=tmp_path)),
        reason="durations must be positive",
    )


def test_idle_policy_reads_project_overrides(tmp_path: Path) -> None:
    """``[tool.district.lifecycle]`` merges below per-user settings.

    Args:
        tmp_path: Scratch home directory.

    """
    project: Path = tmp_path / "src" / "pkg"
    project.mkdir(parents=True)
    _ = (tmp_path / "src" / "pyproject.toml").write_text(
        data=(
            dedent(
                text="""\
    [tool.district.lifecycle]
    timeout_hours = 4
    observer_lease_seconds = 20
    """,
            )
        ),
        encoding="utf-8",
    )
    policy: IdlePolicy = IdlePolicy.load(home=tmp_path / "home", cwd=project)
    expect(actual=policy.timeout_hours, expected=4.0)
    expect(actual=policy.observer_lease_seconds, expected=20.0)
    _ = (tmp_path / "src" / "pyproject.toml").write_text(
        data="[tool.district]\nlifecycle = 1\n",
        encoding="utf-8",
    )
    check(
        condition=_raised(
            action=lambda: IdlePolicy.load(
                home=tmp_path / "home",
                cwd=project,
            ),
        ),
        reason="non-table lifecycle settings are rejected",
    )
    _ = (tmp_path / "src" / "pyproject.toml").write_text(
        data="not toml [=",
        encoding="utf-8",
    )
    check(
        condition=_raised(
            action=lambda: IdlePolicy.load(
                home=tmp_path / "home",
                cwd=project,
            ),
        ),
        reason="unreadable project files are rejected",
    )
