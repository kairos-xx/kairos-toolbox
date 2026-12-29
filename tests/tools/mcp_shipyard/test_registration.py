"""Protect foreign client configurations and recover owned registrations."""

from __future__ import annotations

from importlib import import_module
from json import dumps
from subprocess import CompletedProcess
from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest
from mcp_shipyard.client_json import document
from mcp_shipyard.client_storage import locked, read, write
from mcp_shipyard.client_targets import ClientTarget
from mcp_shipyard.registration import ClientRegistration

from tests.tools.stationer.helpers import expect

if TYPE_CHECKING:
    from pathlib import Path
    from types import ModuleType

    from mcp_shipyard.models import JsonObject


def test_owned_registration(tmp_path: Path) -> None:
    """Preserve JSONC comments, backups and unrelated registrations.

    Args:
        tmp_path: Isolated native client root.

    """
    path: Path = tmp_path / "mcp.json"
    original: str = '{/* foreign */"mcpServers":{"other":{"command":"old"}},}'
    _ = path.write_text(data=original)
    manager: ClientRegistration = ClientRegistration(
        target=ClientTarget(name="cursor", path=path),
        name="example",
        owner="example",
    )
    entry: JsonObject = {"command": "example", "args": ["--stdio"]}
    expect(actual=manager.install(entry=entry), expected=path)
    expect(actual=manager.install(entry=entry), expected=path)
    expect(actual="/* foreign */" in path.read_text(), expected=True)
    expect(
        actual=path.with_name(name="mcp.json.mcp-shipyard-bak").read_text(),
        expected=original,
    )
    expect(actual=manager.uninstall(), expected=True)
    expect(actual=manager.uninstall(), expected=False)
    expect(
        actual=document(text=path.read_text())["mcpServers"],
        expected={"other": {"command": "old"}},
    )


@pytest.mark.parametrize("change", ["owner", "content", "schema"])
def test_registration_refuses_external_changes(
    tmp_path: Path,
    change: str,
) -> None:
    """Refuse deletion after ownership or native contents change.

    Args:
        tmp_path: Isolated client directory.
        change: Foreign mutation to preserve.

    """
    path: Path = tmp_path / "mcp.json"
    manager: ClientRegistration = ClientRegistration(
        target=ClientTarget(name="cursor", path=path),
        name="example",
        owner="example",
    )
    _ = manager.install(entry={"command": "example"})
    if change == "content":
        _ = path.write_text(
            data='{"mcpServers":{"example":{"command":"foreign"}}}',
        )
    else:
        receipt: Path = path.with_name(
            name="mcp.json.mcp-shipyard-owners.json",
        )
        data: JsonObject = (
            {"version": 2, "servers": {}}
            if change == "schema"
            else {"version": 1, "servers": {"example": {"owner": "foreign"}}}
        )
        _ = receipt.write_text(data=dumps(obj=data))
    before: str = path.read_text()
    with pytest.raises(
        expected_exception=ValueError,
        match=r"outside|owner|receipt",
    ):
        _ = manager.uninstall()
    expect(actual=path.read_text(), expected=before)


def test_storage_guards(tmp_path: Path) -> None:
    """Refuse conflicting writers, busy locks and linked configurations.

    Args:
        tmp_path: Isolated filesystem boundary.

    """
    path: Path = tmp_path / "mcp.json"
    expect(actual=read(path=path), expected="")
    write(path=path, text="original")
    with pytest.raises(expected_exception=ValueError, match="changed"):
        write(path=path, text="replacement", expected="stale")
    with (
        locked(path=path),
        pytest.raises(expected_exception=FileExistsError),
        locked(path=path),
    ):
        pytest.fail(reason="busy lock was stolen")
    linked: Path = tmp_path / "linked.json"
    linked.symlink_to(target=path)
    with pytest.raises(expected_exception=ValueError, match="regular"):
        _ = read(path=linked)
    expect(actual=path.read_text(), expected="original")


@pytest.mark.parametrize("name", ["../escape", "", "bad name"])
def test_registration_identifier(tmp_path: Path, name: str) -> None:
    """Reject identifiers before creating ownership or native files.

    Args:
        tmp_path: Isolated client root.
        name: Invalid integration identifier.

    """
    with pytest.raises(expected_exception=ValueError, match="identifier"):
        _ = ClientRegistration(
            target=ClientTarget(name="cursor", path=tmp_path / "mcp.json"),
            name=name,
            owner="example",
        )
    expect(actual=list(tmp_path.iterdir()), expected=[])


def test_native_codex_writer(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Use Codex's native writer while retaining its isolated configuration.

    Args:
        tmp_path: Isolated Codex home.
        monkeypatch: Controlled native executable lookup and subprocess.

    """
    module: ModuleType = import_module(name="mcp_shipyard.registration")
    path: Path = tmp_path / "config.toml"
    _ = path.write_text(data="date = 2026-11-02\nvalues = [1, 2]\n")

    def native(
        *,
        args: list[str],
        env: dict[str, str],
        check: bool,
        capture_output: bool,
        timeout: int,
    ) -> CompletedProcess[bytes]:
        """Simulate native TOML edits without launching a configured server.

        Args:
            args: Native CLI argv.
            env: Explicit native client home.
            check: Disabled exception forwarding.
            capture_output: Enabled output capture.
            timeout: Bounded native writer deadline.

        Returns:
            Successful native subprocess outcome.

        """
        expect(actual=env["CODEX_HOME"], expected=str(object=tmp_path))
        expect(
            actual=(check, capture_output, timeout),
            expected=(False, True, 30),
        )
        text: str = "date = 2026-11-02\nvalues = [1, 2]\n"
        if args[2] == "add":
            text += (
                '\n[mcp_servers.example]\ncommand = "python"\nargs = ["-V"]\n'
            )
        _ = path.write_text(data=text)
        return CompletedProcess(
            args=args,
            returncode=0,
            stdout=b"",
            stderr=b"",
        )

    monkeypatch.setattr(
        target=module,
        name="which",
        value=MagicMock(return_value="codex"),
    )
    monkeypatch.setattr(target=module, name="run", value=native)
    manager: ClientRegistration = ClientRegistration(
        target=ClientTarget(
            name="codex",
            path=path,
            group="mcp_servers",
            native_cli="codex",
        ),
        name="example",
        owner="example",
    )
    _ = manager.install(entry={"command": "python", "args": ["-V"]})
    expect(actual=manager.uninstall(), expected=True)
    expect(actual="date = 2026-11-02" in path.read_text(), expected=True)


@pytest.mark.parametrize(
    "text",
    [
        '{"mcpServers":[]}',
        '{"mcpServers":{"example":42}}',
        '{"mcpServers":{"example":{"command":"foreign"}}}',
    ],
)
def test_native_foreign_shapes(tmp_path: Path, text: str) -> None:
    """Refuse malformed tables and foreign registrations without rewriting.

    Args:
        tmp_path: Isolated native configuration root.
        text: Foreign or malformed client configuration.

    """
    path: Path = tmp_path / "mcp.json"
    _ = path.write_text(data=text)
    manager: ClientRegistration = ClientRegistration(
        target=ClientTarget(name="cursor", path=path),
        name="example",
        owner="example",
    )
    with pytest.raises(
        expected_exception=(ValueError, TypeError),
        match=r"object|different",
    ):
        _ = manager.install(entry={"command": "python"})
    expect(actual=path.read_text(), expected=text)
