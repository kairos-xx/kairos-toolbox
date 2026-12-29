# Copyright (c) 2026
"""Offline local CLI exercises with synthetic credentials only."""

from datetime import UTC, datetime, timedelta
from io import StringIO
from json import dumps
from pathlib import Path
from secrets import token_urlsafe

import pytest

from tools.agentbridge import (
    Enrollment,
    Provider,
    RoutineAction,
    RoutineGrant,
    RoutinePolicy,
    cli,
)
from tools.agentbridge.store import PersistentMailbox


def _check(*, condition: bool) -> None:
    """Raise an explicit test assertion.

    Args:
        condition: Required test condition.

    Raises:
        AssertionError: If condition fails.

    """
    if not condition:
        msg: str = "CLI fixture assertion failed"
        raise AssertionError(msg)


def _call(
    *,
    path: Path,
    command: str,
    data: dict[str, str],
) -> tuple[int, str]:
    """Call one local CLI transaction with fixture input.

    Args:
        path: Fixture mailbox directory.
        command: Fixed operation.
        data: Fixture fields.

    Returns:
        Exit code and output.

    """
    output: StringIO = StringIO()
    result: int = cli.run(
        directory=path,
        command=command,
        source=StringIO(initial_value=dumps(obj=data)),
        output=output,
    )
    return result, output.getvalue()


def test_sender_and_owner(tmp_path: Path) -> None:
    """Exercise exact text review, scoped access and revocation.

    Args:
        tmp_path: Isolated temporary fixture directory.

    """
    owner: str = token_urlsafe(nbytes=32)
    store: PersistentMailbox = PersistentMailbox.create(
        directory=tmp_path / "bridge",
        owner=owner,
    )
    path: Path = tmp_path / "bridge"
    enrolled: Enrollment = store.enroll(
        owner=owner,
        provider=Provider.CLAUDE,
        native_id="fixture",
    )
    sender: dict[str, str] = {
        "capability": enrolled.sender,
        "session": enrolled.identifier,
        "request": "fixture",
    }
    decision: dict[str, str] = {"capability": owner, "request": "fixture"}
    code, output = _call(
        path=path,
        command="send",
        data={**sender, "message": "Fixture only"},
    )
    _check(condition=code == 0 and "awaiting-owner-approval" in output)
    _check(condition=enrolled.sender not in output)
    code, _ = _call(
        path=path,
        command="approve",
        data={
            **decision,
            "capability": enrolled.sender,
        },
    )
    _check(condition=code == 1)
    code, output = _call(
        path=path,
        command="review",
        data={
            "capability": owner,
        },
    )
    _check(condition=code == 0 and "Fixture only" in output)
    code, output = _call(path=path, command="approve", data=decision)
    _check(condition=code == 0 and "queued" in output)
    code, output = _call(path=path, command="read", data=sender)
    _check(condition=code == 0 and "queued" in output)
    code, _ = _call(path=path, command="read", data={**sender, "extra": "no"})
    _check(condition=code == 1)
    code, _ = _call(
        path=path,
        command="revoke",
        data={
            "capability": owner,
            "session": enrolled.identifier,
        },
    )
    _check(condition=code == 0)
    code, _ = _call(path=path, command="read", data=sender)
    _check(condition=code == 1)


def test_cli_routine_and_reject(tmp_path: Path) -> None:
    """Exercise fixed routine and negative owner decisions.

    Args:
        tmp_path: Isolated temporary fixture directory.

    """
    owner: str = token_urlsafe(nbytes=32)
    path: Path = tmp_path / "bridge"
    store: PersistentMailbox = PersistentMailbox.create(
        directory=path, owner=owner,
    )
    enrolled: Enrollment = store.enroll(
        owner=owner,
        provider=Provider.CODEX,
        native_id="fixture",
    )
    grant: RoutineGrant = store.grant_routine(
        owner=owner,
        session_id=enrolled.identifier,
        policy=RoutinePolicy(
            source_principal="fixture-source",
            action=RoutineAction.STATUS,
            count=1,
            expires_at=datetime.now(tz=UTC) + timedelta(seconds=30),
        ),
    )
    sender: dict[str, str] = {
        "capability": enrolled.sender,
        "session": enrolled.identifier,
        "request": "fixture",
    }
    code, _ = _call(
        path=path,
        command="send",
        data={
            **sender,
            "message": "Fixture only",
        },
    )
    _check(condition=code == 0)
    code, output = _call(
        path=path,
        command="reject",
        data={
            "capability": owner,
            "request": "fixture",
        },
    )
    _check(condition=code == 0 and "rejected" in output)
    code, output = _call(
        path=path,
        command="routine",
        data={
            **sender,
            "request": "status",
            "grant": grant.identifier,
        },
    )
    _check(condition=code == 0 and "queued" in output)
    code, _ = _call(path=path, command="review", data={"unwanted": "fixture"})
    _check(condition=code == 1)


def test_cli_input_refusals(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Refuse invalid operations and oversized or malformed stdin.

    Args:
        monkeypatch: Pytest fixture for scoped replacement.
        tmp_path: Isolated temporary fixture directory.

    """
    output: StringIO = StringIO()
    for raw, command in (
        ("[]", "read"),
        ("{}", "unknown"),
        ("a" * (cli.MAX_INPUT + 1), "read"),
    ):
        result: int = cli.run(
            directory=tmp_path,
            command=command,
            source=StringIO(initial_value=raw),
            output=output,
        )
        _check(condition=result == 1)
    monkeypatch.setattr(target=cli, name="argv", value=["fixture"])
    monkeypatch.setattr(target=cli, name="stdout", value=output)
    invalid_usage: int = 2
    _check(condition=cli.main() == invalid_usage)
    monkeypatch.setattr(
        target=cli,
        name="argv",
        value=["fixture", str(object=tmp_path), "unknown"],
    )
    monkeypatch.setattr(
        target=cli, name="stdin", value=StringIO(initial_value="{}"),
    )
    _check(condition=cli.main() == 1)
