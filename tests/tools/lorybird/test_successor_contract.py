# Copyright (c) 2026
"""Exercise the successor's local CLI contract without VM or network use."""

from __future__ import annotations

from io import StringIO
from time import time
from typing import TYPE_CHECKING, Final
from uuid import UUID

import pytest

from tools.lorybird import cli

if TYPE_CHECKING:
    from pathlib import Path


INSTANCE: Final[UUID] = UUID(hex="a7c92f10-1111-2222-3333-444444444444")
SESSION: Final[UUID] = UUID(hex="11111111-2222-3333-4444-555555555555")


def capture(
    *,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    arguments: list[str],
    guest: bool,
) -> tuple[int, list[cli.Action]]:
    """Capture typed operation requests without opening any real socket.

    Args:
        monkeypatch: Fixture controlling the CLI entrypoint inputs.
        tmp_path: Isolated directory, never a real session descriptor.
        arguments: Literal CLI arguments.
        guest: Whether the synthetic descriptor is guest-scoped.

    Returns:
        CLI exit status and captured operations.

    """
    actions: list[cli.Action] = []
    descriptor: cli.Connection = cli.Connection(
        socket_path=tmp_path / "synthetic.socket",
        token="a" * 64,
        session=SESSION,
        expiry=time() + 60,
        vm_id=INSTANCE if guest else None,
    )

    def connected(*, path: Path) -> cli.Connection:
        """Supply the synthetic session regardless of its unused test path.

        Args:
            path: Explicit descriptor path from the fixture.

        Returns:
            Fixture connection with no live socket.

        Raises:
            AssertionError: If the synthetic call exceeds its scope.

        """
        if path != tmp_path / "fixture.json":
            msg: str = "Unexpected test descriptor path."
            raise AssertionError(msg)
        return descriptor

    def request(
        *,
        target: cli.Connection,
        action: cli.Action,
    ) -> dict[str, object]:
        """Record an operation and return a non-native fixture receipt.

        Args:
            target: Synthetic connection object.
            action: Operation submitted by CLI.

        Returns:
            A successful synthetic response, never a native result.

        Raises:
            AssertionError: If the synthetic call exceeds its scope.

        """
        if target != descriptor:
            msg: str = "Unexpected test connection."
            raise AssertionError(msg)
        actions.append(action)
        return {
            "ok": True,
            "message": "fixture only",
            "png": None,
            "ssh": None,
        }

    raw: list[str] = list(arguments)
    position: int = raw.index("--") if "--" in raw else len(raw)
    raw[position:position] = [
        "--session",
        str(object=tmp_path / "fixture.json"),
    ]
    monkeypatch.setattr(target=cli, name="argv", value=["lorybird", *raw])
    monkeypatch.setattr(target=cli, name="connection", value=connected)
    monkeypatch.setattr(target=cli, name="request", value=request)
    monkeypatch.setattr(target=cli, name="stdout", value=StringIO())
    return cli.main(), actions


def test_expose_exact_port(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Map the simple positional port onto the scoped management request.

    Args:
        monkeypatch: Pytest scoped replacement fixture.
        tmp_path: Pytest private temporary directory.

    """
    code, actions = capture(
        monkeypatch=monkeypatch,
        tmp_path=tmp_path,
        arguments=["a7c92f10", "expose", "80"],
        guest=False,
    )
    if (
        code != 0
        or len(actions) != 1
        or actions[0].target != "a7c92f10"
        or actions[0].operation != "expose"
        or actions[0].forward != {"action": "add", "port": 80}
    ):
        pytest.fail(reason="Unexpected exposed guest port request.")


def test_provision_fixed_guest_recipe(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Use only the intended guest-local Python recipe for verification.

    Args:
        monkeypatch: Pytest scoped replacement fixture.
        tmp_path: Pytest private temporary directory.

    """
    code, actions = capture(
        monkeypatch=monkeypatch,
        tmp_path=tmp_path,
        arguments=["a7c92f10", "provision", "verify", "--profile", "browser"],
        guest=True,
    )
    expected: dict[str, tuple[str, ...] | int] = {
        "argv": (
            "/Library/Frameworks/Python.framework/Versions/3.13/bin/python3.13",
            "provision/provision.py",
            "verify",
            "--profile",
            "browser",
            "--cache",
            "provision/cache",
        ),
        "timeoutSeconds": 30,
    }
    if (
        code != 0
        or len(actions) != 1
        or actions[0].operation != "run"
        or actions[0].run != expected
    ):
        pytest.fail(reason="Unexpected provisioning request.")


def test_mismatched_target(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Reject mismatched guest identity before any request.

    Args:
        monkeypatch: Pytest scoped replacement fixture.
        tmp_path: Pytest private temporary directory.

    """
    code, actions = capture(
        monkeypatch=monkeypatch,
        tmp_path=tmp_path,
        arguments=["deadbeef", "provision", "verify"],
        guest=True,
    )
    if code != 1 or actions:
        pytest.fail(reason="Mismatched guest target was accepted.")
