# Copyright (c) 2026
"""Exercise CLI parsing and dispatch with isolated owner/guest fixtures."""

from __future__ import annotations

from io import StringIO
from json import loads
from typing import TYPE_CHECKING, Final

import pytest

from tests.tools.lorybird.test_successor_contract import capture
from tools.lorybird import cli

if TYPE_CHECKING:
    from pathlib import Path

VM_ID: Final[str] = "a7c92f10"


@pytest.mark.parametrize(
    ("arguments", "operation"),
    [
        (["--list"], "list"),
        (["--kill-all"], "stopAll"),
        (["--kill-all", "--force"], "forceStopAll"),
        (
            [
                VM_ID,
                "configure",
                "--cpu",
                "4",
                "--memory-gib",
                "8",
                "--network",
                "off",
            ],
            "configure",
        ),
        ([VM_ID, "create"], "create"),
        ([VM_ID, "start"], "start"),
        ([VM_ID, "pause"], "pause"),
        ([VM_ID, "resume"], "resume"),
        ([VM_ID, "restart"], "restart"),
        ([VM_ID, "stop"], "stop"),
        ([VM_ID, "select"], "select"),
        ([VM_ID, "authorizeGuest"], "authorizeGuest"),
        ([VM_ID, "snapshot", "list"], "snapshot"),
        ([VM_ID, "snapshot", "restore", "--snapshot-id", "test"], "snapshot"),
        ([VM_ID, "base", "prepare", "--name", "test"], "snapshot"),
        ([VM_ID, "base", "clone", "--snapshot-id", "test"], "snapshot"),
        ([VM_ID, "base", "launch", "--snapshot-id", "test"], "snapshot"),
        ([VM_ID, "share", "list"], "share"),
        (
            [
                VM_ID,
                "share",
                "add",
                "--share-name",
                "data",
                "--share-path",
                "/selected",
            ],
            "share",
        ),
        ([VM_ID, "share", "remove", "--share-name", "data"], "share"),
        ([VM_ID, "expose", "list"], "expose"),
        ([VM_ID, "expose", "remove", "--port", "80"], "expose"),
    ],
)
def test_lifecycle_actions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    arguments: list[str],
    operation: str,
) -> None:
    """Dispatch each management action without a native VM or listener.

    Args:
        arguments: Explicit command-line arguments.
        monkeypatch: Pytest scoped replacement fixture.
        operation: Fixed operation name.
        tmp_path: Pytest private temporary directory.

    """
    code, actions = capture(
        monkeypatch=monkeypatch,
        tmp_path=tmp_path,
        arguments=arguments,
        guest=False,
    )
    if code != 0 or len(actions) != 1 or actions[0].operation != operation:
        pytest.fail(reason="Wrong lifecycle action or result.")


@pytest.mark.parametrize(
    ("arguments", "action"),
    [
        ([VM_ID, "snapshot", "capture-os", "--name", "VM0"], "captureOSSeed"),
        (
            [VM_ID, "snapshot", "clone-os", "--snapshot-id", "test"],
            "cloneOSSeed",
        ),
    ],
)
def test_clean_os_seed_actions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    arguments: list[str],
    action: str,
) -> None:
    """Use explicit OS seed actions rather than ordinary restore.

    Args:
        action: Exact operation payload.
        arguments: Explicit command-line arguments.
        monkeypatch: Pytest scoped replacement fixture.
        tmp_path: Pytest private temporary directory.

    """
    code, actions = capture(
        monkeypatch=monkeypatch,
        tmp_path=tmp_path,
        arguments=arguments,
        guest=False,
    )
    if code != 0 or len(actions) != 1 or actions[0].snapshot is None:
        pytest.fail(reason="Missing clean OS seed command.")
    if actions[0].snapshot.get("action") != action:
        pytest.fail(reason="Wrong clean OS seed action.")


@pytest.mark.parametrize(
    ("arguments", "operation"),
    [
        ([VM_ID, "click", "--x", "0.5", "--y", "0.5"], "click"),
        ([VM_ID, "key", "--key", "23", "--modifier", "command"], "key"),
        ([VM_ID, "text", "--text", "typed"], "text"),
        ([VM_ID, "clipboardRead"], "clipboardRead"),
        ([VM_ID, "clipboardWrite", "--text", "copied"], "clipboardWrite"),
        ([VM_ID, "telemetry"], "telemetry"),
        ([VM_ID, "logs", "--minutes", "3"], "logs"),
        ([VM_ID, "run", "--argv-json", '["/usr/bin/true"]'], "run"),
        ([VM_ID, "push", "--copy", "source:destination"], "copy"),
        ([VM_ID, "pull", "--copy", "guest:host"], "copy"),
        ([VM_ID, "get", "--copy", "guest:host"], "copy"),
        ([VM_ID, "startup", "--startup-command", '["/usr/bin/true"]'], "run"),
        ([VM_ID, "provision", "plan", "--profile", "minimal"], "run"),
        ([VM_ID, "provision", "apply", "--profile", "dev"], "run"),
    ],
)
def test_guest_actions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    arguments: list[str],
    operation: str,
) -> None:
    """Dispatch each guest request with exact instance identity.

    Args:
        arguments: Explicit command-line arguments.
        monkeypatch: Pytest scoped replacement fixture.
        operation: Fixed operation name.
        tmp_path: Pytest private temporary directory.

    """
    code, actions = capture(
        monkeypatch=monkeypatch,
        tmp_path=tmp_path,
        arguments=arguments,
        guest=True,
    )
    if code != 0 or len(actions) != 1 or actions[0].operation != operation:
        pytest.fail(reason="Wrong guest action or result.")


@pytest.mark.parametrize(
    "arguments",
    [
        [VM_ID, "expose", "--port", "0"],
        [VM_ID, "expose", "--port", "65536"],
        [VM_ID, "expose", "remove"],
        [VM_ID, "expose", "list", "--port", "80"],
        [VM_ID, "provision", "list"],
        [VM_ID, "snapshot", "verify"],
        [VM_ID, "share", "verify"],
        [VM_ID, "run", "--argv-json", "{}"],
        [VM_ID, "run", "--argv-json", '["relative"]'],
        [VM_ID, "run", "--argv-json", '["/usr/bin/true",2]'],
        [VM_ID, "run"],
        [VM_ID, "push"],
    ],
)
def test_invalid_action_arguments(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    arguments: list[str],
) -> None:
    """Refuse invalid operations before sending any guest request.

    Args:
        arguments: Explicit command-line arguments.
        monkeypatch: Pytest scoped replacement fixture.
        tmp_path: Pytest private temporary directory.

    """
    code, actions = capture(
        monkeypatch=monkeypatch,
        tmp_path=tmp_path,
        arguments=arguments,
        guest=True,
    )
    if code != 1 or actions:
        pytest.fail(reason="Malformed operation reached transport.")


def test_literal_expose_not_rewritten(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Preserve literal argv words even if they look like a CLI operation.

    Args:
        monkeypatch: Pytest scoped replacement fixture.
        tmp_path: Pytest private temporary directory.

    """
    argv: list[str] = [VM_ID, "run", "--", "/usr/bin/printf", "expose", "80"]
    code, actions = capture(
        monkeypatch=monkeypatch,
        tmp_path=tmp_path,
        arguments=argv,
        guest=True,
    )
    if (
        code != 0
        or actions[0].run is None
        or actions[0].run["argv"]
        != (
            "/usr/bin/printf",
            "expose",
            "80",
        )
    ):
        pytest.fail(reason="Literal guest argv was changed.")


def test_credentials_overrides(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Prepare exact private credentials without printing secret data.

    Args:
        monkeypatch: Pytest scoped replacement fixture.
        tmp_path: Pytest private temporary directory.

    """
    password: Path = tmp_path / "input.txt"
    password.write_text(data="test-only-secret-123\n", encoding="utf-8")
    password.chmod(mode=0o600)
    key: Path = tmp_path / "key.pub"
    key.write_text(data="ssh-ed25519 Zml4dHVyZQ== fixture", encoding="utf-8")
    destination: Path = tmp_path / "prepared.json"
    output: StringIO = StringIO()
    monkeypatch.setattr(target=cli, name="stdout", value=output)
    monkeypatch.setattr(
        target=cli,
        name="argv",
        value=[
            "lorybird",
            "--prepare-credentials",
            str(object=destination),
            "--username",
            "agent",
            "--password-file",
            str(object=password),
            "--ssh-public-key",
            str(object=key),
        ],
    )
    if cli.main() != 0:
        pytest.fail(reason="Private credential preparation failed.")
    data: object = loads(s=destination.read_text())
    if not isinstance(data, dict) or "test-only-secret" in output.getvalue():
        pytest.fail(reason="Credential receipt exposed a secret.")
    if cli.main() != 1:
        pytest.fail(reason="Credential file was overwritten.")


@pytest.mark.parametrize(
    ("username", "password", "key"),
    [
        ("--bad", "valid-secret-123", "ssh-ed25519 fixture"),
        ("agent", "short", "ssh-ed25519 fixture"),
        ("agent", "valid-secret-123", "private-key"),
    ],
)
def test_invalid_credentials(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    username: str,
    password: str,
    key: str,
) -> None:
    """Refuse malformed account, password or key before writing output.

    Args:
        key: Explicit key or field value.
        monkeypatch: Pytest scoped replacement fixture.
        password: Synthetic password fixture.
        tmp_path: Pytest private temporary directory.
        username: Synthetic user name.

    """
    password_file: Path = tmp_path / "password"
    password_file.write_text(data=password, encoding="utf-8")
    password_file.chmod(mode=0o600)
    keyfile: Path = tmp_path / "key"
    keyfile.write_text(data=key, encoding="utf-8")
    destination: Path = tmp_path / "prepared.json"
    monkeypatch.setattr(
        target=cli,
        name="argv",
        value=[
            "lorybird",
            "--prepare-credentials",
            str(object=destination),
            f"--username={username}",
            "--password-file",
            str(object=password_file),
            "--ssh-public-key",
            str(object=keyfile),
        ],
    )
    if cli.main() != 1 or destination.exists():
        pytest.fail(reason="Invalid credentials were written.")
