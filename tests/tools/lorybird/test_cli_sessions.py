# Copyright (c) 2026
"""Exercise owner pointer resolution, SSH pinning, logs and watch semantics."""

from __future__ import annotations

from base64 import b64encode
from io import StringIO
from json import dumps
from runpy import run_module
from struct import pack
from typing import TYPE_CHECKING, Final

import pytest

from tests.tools.lorybird.test_cli_boundaries import VM, descriptor
from tools.lorybird import cli

if TYPE_CHECKING:
    from pathlib import Path

ALGORITHM: Final[bytes] = b"ssh-ed25519"
BLOB: Final[bytes] = (
    pack(">I", len(ALGORITHM)) + ALGORITHM + pack(">I", 32) + b"x" * 32
)
KEY: Final[str] = "ssh-ed25519 " + b64encode(s=BLOB).decode()
VM_ID: Final[str] = "a7c92f10"
FAKE_PID: Final[int] = 123
FAILED_SAMPLE_COUNT: Final[int] = 2


class Terminal(StringIO):
    """Represent a real terminal's TTY capability without launching one."""

    def isatty(self) -> bool:
        """Return affirmative fixture TTY status while open.

        Returns:
            True while the synthetic terminal is open.

        """
        return not self.closed


def patch_session(
    *,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    arguments: list[str],
    guest: bool,
    replies: list[dict[str, object]],
) -> tuple[list[cli.Action], StringIO]:
    """Supply synthetic session responses while keeping CLI logic genuine.

    Args:
        monkeypatch: Isolated test fixture.
        tmp_path: Temporary owner home.
        arguments: Literal CLI entrypoint options.
        guest: Whether the session is guest scoped.
        replies: Ordered synthetic response payloads.

    Returns:
        Actual captured requests and output text.

    """
    target: cli.Connection = descriptor(path=tmp_path, guest=guest)
    actions: list[cli.Action] = []
    tty: bool = any(value in {"shell", "sftp"} for value in arguments)
    output: StringIO = Terminal() if tty else StringIO()

    def connect(*, path: Path) -> cli.Connection:
        """Require the exact pointer-selected descriptor.

        Args:
            path: Descriptor chosen by CLI.

        Returns:
            Synthetic scoped session.

        """
        if path != tmp_path / "session.json":
            pytest.fail(reason="Wrong owner pointer descriptor.")
        return target

    def request(
        *,
        target: cli.Connection,
        action: cli.Action,
    ) -> dict[str, object]:
        """Capture a typed request and return the next synthetic reply.

        Args:
            target: Scoped token received by the CLI.
            action: Exact action.

        Returns:
            Fixture response.

        """
        if target.vm_id != (VM if guest else None):
            pytest.fail(reason="Wrong guest or management token.")
        actions.append(action)
        return {
            "ok": True,
            "message": "fixture",
            "png": None,
            **replies.pop(0),
        }

    monkeypatch.setattr(
        target=cli,
        name="argv",
        value=["lorybird", *arguments],
    )
    monkeypatch.setattr(target=cli, name="connection", value=connect)
    monkeypatch.setattr(target=cli, name="request", value=request)
    monkeypatch.setattr(target=cli, name="stdout", value=output)
    monkeypatch.setattr(
        target=cli,
        name="stdin",
        value=Terminal() if tty else StringIO(),
    )
    monkeypatch.setattr(target=cli.Path, name="home", value=lambda: tmp_path)
    return actions, output


def pointer(*, root: Path, name: str, payload: object) -> None:
    """Write a real private owner-created pointer under the temporary home.

    Args:
        root: Isolated owner home.
        name: Exact instance ID or management.
        payload: Synthetic pointer JSON.

    """
    directory: Path = root / "Library/Application Support/Lorybird/Connections"
    directory.mkdir(parents=True, exist_ok=True)
    path: Path = directory / f"{name}.json"
    path.write_text(data=dumps(obj=payload), encoding="utf-8")
    path.chmod(mode=0o600)


def test_guest_pointer_resolution(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Resolve the exact per-instance pointer without finding other VMs.

    Args:
        monkeypatch: Pytest scoped replacement fixture.
        tmp_path: Pytest private temporary directory.

    """
    pointer(
        root=tmp_path,
        name=VM_ID,
        payload={"descriptor": str(object=tmp_path / "session.json")},
    )
    actions, _ = patch_session(
        monkeypatch=monkeypatch,
        tmp_path=tmp_path,
        arguments=[VM_ID, "telemetry"],
        guest=True,
        replies=[{}],
    )
    if cli.main() != 0 or actions[0].target != VM_ID:
        pytest.fail(reason="Guest pointer resolution failed.")


def test_management_pointer_resolution(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Resolve the owner-created global management pointer.

    Args:
        monkeypatch: Pytest scoped replacement fixture.
        tmp_path: Pytest private temporary directory.

    """
    pointer(
        root=tmp_path,
        name="management",
        payload={"descriptor": str(object=tmp_path / "session.json")},
    )
    actions, _ = patch_session(
        monkeypatch=monkeypatch,
        tmp_path=tmp_path,
        arguments=["--list"],
        guest=False,
        replies=[{}],
    )
    if cli.main() != 0 or actions[0].operation != "list":
        pytest.fail(reason="Management pointer resolution failed.")


@pytest.mark.parametrize(
    ("arguments", "payload"),
    [
        (["telemetry"], {}),
        (["--guest", "--host", "telemetry"], {}),
        (["--vm", "bad", "telemetry"], {}),
        ([VM_ID, "telemetry"], []),
        ([VM_ID, "telemetry"], {"descriptor": 3}),
    ],
)
def test_invalid_pointer_scope(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    arguments: list[str],
    payload: object,
) -> None:
    """Refuse absent, conflicting, malformed or ambiguous session pointers.

    Args:
        arguments: Explicit command-line arguments.
        monkeypatch: Pytest scoped replacement fixture.
        payload: Exact fixture payload.
        tmp_path: Pytest private temporary directory.

    """
    pointer(root=tmp_path, name=VM_ID, payload=payload)
    actions, _ = patch_session(
        monkeypatch=monkeypatch,
        tmp_path=tmp_path,
        arguments=arguments,
        guest=True,
        replies=[],
    )
    if cli.main() != 1 or actions:
        pytest.fail(reason="Invalid session pointer reached transport.")


@pytest.mark.parametrize("operation", ["shell", "sftp"])
def test_scoped_ssh_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
) -> None:
    """Verify strict host pin and fixed guest target without spawning SSH.

    Args:
        monkeypatch: Pytest scoped replacement fixture.
        operation: Fixed operation name.
        tmp_path: Pytest private temporary directory.

    """
    endpoint: dict[str, str | int] = {
        "address": "192.168.64.5",
        "username": "agent",
        "hostPublicKey": KEY,
        "port": 22,
    }
    arguments: list[str] = [
        VM_ID,
        operation,
        "--session",
        str(object=tmp_path / "session.json"),
    ]
    commands: list[list[str]] = []

    def spawn(
        path: str,
        argv: list[str],
        env: dict[str, str],
    ) -> int:
        """Observe exact spawned argv but never create a process.

        Args:
            argv: Exact argument vector.
            env: Child environment mapping.
            path: Explicit fixture file or executable path.

        Returns:
            Synthetic child process identifier.

        """
        if path not in {"/usr/bin/ssh", "/usr/bin/sftp"}:
            pytest.fail(reason="Unexpected client executable.")
        if env["HOME"] != str(object=tmp_path):
            pytest.fail(reason="Unexpected client home.")
        commands.append(argv)
        return FAKE_PID

    def waited(pid: int, options: int) -> tuple[int, int]:
        """Return the synthetic child status without touching any process.

        Args:
            options: Explicit fixture invocation options.
            pid: Synthetic process identifier.

        Returns:
            Synthetic child identity and wait status.

        """
        if pid != FAKE_PID or options != 0:
            pytest.fail(reason="Wrong owned child.")
        return pid, 0

    monkeypatch.setattr(target=cli, name="posix_spawn", value=spawn)
    monkeypatch.setattr(target=cli, name="waitpid", value=waited)
    _, _ = patch_session(
        monkeypatch=monkeypatch,
        tmp_path=tmp_path,
        arguments=arguments,
        guest=True,
        replies=[{"ssh": endpoint}],
    )
    if cli.main() != 0 or not commands:
        pytest.fail(reason="Exact guest SSH client was not constructed.")
    command: list[str] = commands[-1]
    pin: Path = (
        tmp_path
        / "Library/Application Support/Lorybird/SSH"
        / f"{VM}.known_hosts"
    )
    if (
        command[-1] != "agent@192.168.64.5"
        or "StrictHostKeyChecking=yes" not in command
        or "ForwardAgent=no" not in command
        or not pin.read_text().endswith(KEY + "\n")
    ):
        pytest.fail(reason="SSH client or per-instance host pin changed.")
    # Reuse the same pin for a second synthetic invocation, then reject drift.
    _, _ = patch_session(
        monkeypatch=monkeypatch,
        tmp_path=tmp_path,
        arguments=arguments,
        guest=True,
        replies=[{"ssh": endpoint}],
    )
    if cli.main() != 0:
        pytest.fail(reason="Exact existing pin was not accepted.")
    pin.write_text(data="changed", encoding="utf-8")
    _, _ = patch_session(
        monkeypatch=monkeypatch,
        tmp_path=tmp_path,
        arguments=arguments,
        guest=True,
        replies=[{"ssh": endpoint}],
    )
    if cli.main() != 1:
        pytest.fail(reason="Changed key pin was accepted.")


@pytest.mark.parametrize(
    ("endpoint", "tty"),
    [
        (None, True),
        (
            {
                "address": "1.2.3.4",
                "username": "agent",
                "hostPublicKey": KEY,
                "port": 22,
            },
            True,
        ),
        (
            {
                "address": "192.168.64.5",
                "username": "-bad",
                "hostPublicKey": KEY,
                "port": 22,
            },
            True,
        ),
        (
            {
                "address": "192.168.64.5",
                "username": "agent",
                "hostPublicKey": "ssh-ed25519 Zm9v",
                "port": 22,
            },
            True,
        ),
        (
            {
                "address": "192.168.64.5",
                "username": "agent",
                "hostPublicKey": KEY,
                "port": 23,
            },
            True,
        ),
        (None, False),
    ],
)
def test_ssh_refuses_untrusted_endpoint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    endpoint: dict[str, object] | None,
    *,
    tty: bool,
) -> None:
    """Fail before spawning when authority, endpoint, or TTY is invalid.

    Args:
        endpoint: Explicit local fixture endpoint.
        monkeypatch: Pytest scoped replacement fixture.
        tmp_path: Pytest private temporary directory.
        tty: Whether the fixture is terminal-capable.

    """
    actions, _ = patch_session(
        monkeypatch=monkeypatch,
        tmp_path=tmp_path,
        arguments=[
            VM_ID,
            "shell",
            "--session",
            str(object=tmp_path / "session.json"),
        ],
        guest=True,
        replies=[{"ssh": endpoint}],
    )
    if not tty:
        monkeypatch.setattr(target=cli, name="stdin", value=StringIO())
    if cli.main() != 1 or actions[0].operation != "sshInfo":
        pytest.fail(reason="Bad SSH endpoint was accepted.")


def test_watch_samples_and_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Bound polling, preserve reply order and stop after a failed sample.

    Args:
        monkeypatch: Pytest scoped replacement fixture.
        tmp_path: Pytest private temporary directory.

    """
    arguments: list[str] = [
        VM_ID,
        "telemetry",
        "--session",
        str(object=tmp_path / "session.json"),
        "--samples",
        "3",
        "--interval",
        "0.1",
    ]
    intervals: list[float] = []
    monkeypatch.setattr(target=cli, name="sleep", value=intervals.append)
    actions, output = patch_session(
        monkeypatch=monkeypatch,
        tmp_path=tmp_path,
        arguments=arguments,
        guest=True,
        replies=[{}, {"ok": False}, {}],
    )
    if (
        cli.main() != 1
        or len(actions) != FAILED_SAMPLE_COUNT
        or intervals != [0.1]
    ):
        pytest.fail(reason="Watch failed to stop on the first failure.")
    if len(output.getvalue().splitlines()) != FAILED_SAMPLE_COUNT:
        pytest.fail(reason="Watch output count changed.")


def test_plain_logs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Render actual log fields as inert plain text.

    Args:
        monkeypatch: Pytest scoped replacement fixture.
        tmp_path: Pytest private temporary directory.

    """
    _, output = patch_session(
        monkeypatch=monkeypatch,
        tmp_path=tmp_path,
        arguments=[
            VM_ID,
            "logs",
            "--plain",
            "--session",
            str(object=tmp_path / "session.json"),
        ],
        guest=True,
        replies=[
            {
                "logs": {
                    "scope": "guest",
                    "entries": [
                        {"message": "hello", "process": "fixture"},
                        None,
                    ],
                },
            },
        ],
    )
    if (
        cli.main() != 0
        or "fixture" not in output.getvalue()
        or "hello" not in output.getvalue()
    ):
        pytest.fail(reason="Plain log receipt was not rendered.")


def test_native_export_module_entrypoint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Execute the package module's real non-VM export entrypoint.

    Args:
        monkeypatch: Pytest scoped replacement fixture.
        tmp_path: Pytest private temporary directory.

    """
    destination: Path = tmp_path / "native"
    monkeypatch.setattr(
        target=cli,
        name="argv",
        value=["lorybird", "--export-native", str(object=destination)],
    )
    monkeypatch.setattr(target=cli, name="stdout", value=StringIO())
    with pytest.raises(expected_exception=SystemExit, match="0"):
        run_module(mod_name="tools.lorybird", run_name="__main__")
    if not (destination / "Package.swift").is_file():
        pytest.fail(
            reason="Module entrypoint failed to export native sources.",
        )
