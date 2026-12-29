"""Bowman machine-reference and Conjure action boundary tests."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast
from unittest.mock import patch

import pytest

from tools.bowman.errors import AuthorizationError
from tools.conjure import worker_bowman
from tools.conjure.models import CommandResult
from tools.conjure.worker_bowman import (
    ConjureBowman,
    MachineAction,
    MachineRef,
)

from .helpers import expect

if TYPE_CHECKING:
    from pathlib import Path

    from tools.conjure.qemu_images import Json
    from tools.conjure.worker_bowman import BowmanActionResult


def _bowman(*, images: Path) -> ConjureBowman:
    """Create one deterministic machine-action manager.

    Args:
        images: Isolated images workspace.

    Returns:
        Configured Conjure Bowman adapter.

    """
    return ConjureBowman(
        images=images,
        key=b"conjure-bowman-test-key-material",
        audience="test-host",
    )


def test_signed_machine_command_executes_once(tmp_path: Path) -> None:
    """A signed machine call dispatches once and rejects replay.

    Args:
        tmp_path: Isolated images workspace.

    """
    bowman: ConjureBowman = _bowman(images=tmp_path)
    machine: MachineRef = MachineRef(
        image="linux-arm64",
        name="worker-001",
        backend="qemu",
    )
    uri: str = bowman.create_uri(
        machine=machine,
        action=MachineAction.execute,
        arguments={"command": "python3 --version", "check": True},
    )
    result: CommandResult = CommandResult(
        command=("python3 --version",),
        return_code=0,
        stdout="Python 3.13.0\n",
        stderr="",
    )
    with patch.object(
        target=worker_bowman,
        attribute="worker_command",
        return_value=result,
    ) as command:
        executed: BowmanActionResult = bowman.execute_uri(uri=uri)
    expect(actual=executed.machine, expected=machine)
    data: dict[str, Json] = cast(typ="dict[str, Json]", val=executed.data)
    expect(actual=data["return_code"], expected=0)
    expect(actual=data["stdout"], expected="Python 3.13.0\n")
    command.assert_called_once_with(
        images=tmp_path.resolve(),
        name="worker-001",
        command="python3 --version",
        check=True,
    )
    with pytest.raises(expected_exception=AuthorizationError):
        _ = bowman.execute_uri(uri=uri)


def test_machine_reference_dispatches_use(tmp_path: Path) -> None:
    """A Bowman use action preserves image, name and backend identity.

    Args:
        tmp_path: Isolated images workspace.

    """
    bowman: ConjureBowman = _bowman(images=tmp_path)
    machine: MachineRef = MachineRef(
        image="linux-amd64",
        name="build-worker",
        backend="docker",
    )
    uri: str = bowman.create_uri(machine=machine, action=MachineAction.use)
    state: dict[str, Json] = {
        "backend": "docker",
        "image": "linux-amd64",
        "status": "running",
    }
    with patch.object(
        target=worker_bowman,
        attribute="worker_use",
        return_value=state,
    ) as use:
        result: BowmanActionResult = bowman.execute_uri(uri=uri)
    expect(actual=result.data, expected=state)
    use.assert_called_once_with(
        images=tmp_path.resolve(),
        image="linux-amd64",
        name="build-worker",
        backend="docker",
        options=worker_bowman.WorkerRunOptions(),
    )


def test_machine_arguments_cannot_replace_reference(tmp_path: Path) -> None:
    """Action operands cannot overwrite signed machine reference fields.

    Args:
        tmp_path: Isolated images workspace.

    """
    bowman: ConjureBowman = _bowman(images=tmp_path)
    machine: MachineRef = MachineRef(
        image="linux-arm64",
        name="worker-002",
        backend="qemu",
    )
    with pytest.raises(
        expected_exception=ValueError,
        match="Reserved machine argument",
    ):
        _ = bowman.create_uri(
            machine=machine,
            action=MachineAction.start,
            arguments={"name": "other-worker"},
        )


def test_signed_start_accepts_an_identity_override(tmp_path: Path) -> None:
    """A start action decodes the optional SSH identity path.

    Args:
        tmp_path: Isolated images workspace.

    """
    bowman: ConjureBowman = _bowman(images=tmp_path)
    machine: MachineRef = MachineRef(
        image="linux-arm64",
        name="worker-003",
        backend="qemu",
    )
    identity: Path = tmp_path / "id_ed25519"
    uri: str = bowman.create_uri(
        machine=machine,
        action=MachineAction.start,
        arguments={"key": str(object=identity)},
    )
    state: dict[str, Json] = {"status": "running"}
    with patch.object(
        target=worker_bowman,
        attribute="worker_start",
        return_value=state,
    ) as starter:
        result: BowmanActionResult = bowman.execute_uri(uri=uri)
    expect(actual=result.data, expected=state)
    starter.assert_called_once_with(
        images=tmp_path.resolve(),
        name="worker-003",
        key=identity,
    )


def test_signed_upload_and_download_dispatch(tmp_path: Path) -> None:
    """Signed transfer actions preserve host and guest path operands.

    Args:
        tmp_path: Isolated images workspace.

    """
    bowman: ConjureBowman = _bowman(images=tmp_path)
    machine: MachineRef = MachineRef(
        image="linux-arm64",
        name="transfer-worker",
        backend="qemu",
    )
    upload_source: Path = tmp_path / "input.txt"
    download_target: Path = tmp_path / "result.txt"
    upload_uri: str = bowman.create_uri(
        machine=machine,
        action=MachineAction.upload,
        arguments={
            "source": str(object=upload_source),
            "destination": "/workspace/input.txt",
            "recursive": False,
        },
    )
    download_uri: str = bowman.create_uri(
        machine=machine,
        action=MachineAction.download,
        arguments={
            "source": "/workspace/result.txt",
            "destination": str(object=download_target),
            "recursive": False,
        },
    )
    with (
        patch.object(
            target=worker_bowman,
            attribute="worker_upload",
        ) as upload,
        patch.object(
            target=worker_bowman,
            attribute="worker_download",
        ) as download,
    ):
        uploaded: BowmanActionResult = bowman.execute_uri(uri=upload_uri)
        downloaded: BowmanActionResult = bowman.execute_uri(uri=download_uri)
    expect(actual=uploaded.data, expected={"status": "uploaded"})
    expect(actual=downloaded.data, expected={"status": "downloaded"})
    upload.assert_called_once_with(
        images=tmp_path.resolve(),
        name="transfer-worker",
        source=upload_source,
        destination="/workspace/input.txt",
        recursive=False,
    )
    download.assert_called_once_with(
        images=tmp_path.resolve(),
        name="transfer-worker",
        source="/workspace/result.txt",
        destination=download_target,
        recursive=False,
    )


def test_signed_snapshot_restore_and_remove_dispatch(tmp_path: Path) -> None:
    """State actions delegate to Conjure after signature validation.

    Args:
        tmp_path: Isolated images workspace.

    """
    bowman: ConjureBowman = _bowman(images=tmp_path)
    machine: MachineRef = MachineRef(
        image="linux-amd64",
        name="state-worker",
        backend="docker",
    )
    snapshot_uri: str = bowman.create_uri(
        machine=machine,
        action=MachineAction.snapshot,
        arguments={"snapshot": "ready", "replace": True},
    )
    restore_uri: str = bowman.create_uri(
        machine=machine,
        action=MachineAction.restore,
        arguments={"snapshot": "ready"},
    )
    remove_uri: str = bowman.create_uri(
        machine=machine,
        action=MachineAction.stop,
        arguments={"remove": True},
    )
    snapshot_data: dict[str, Json] = {"name": "ready"}
    restored_state: dict[str, Json] = {"status": "running"}
    with (
        patch.object(
            target=worker_bowman,
            attribute="worker_snapshot",
            return_value=snapshot_data,
        ) as snapshot,
        patch.object(
            target=worker_bowman,
            attribute="worker_restore",
            return_value=restored_state,
        ) as restore,
        patch.object(target=worker_bowman, attribute="worker_stop") as stop,
    ):
        snapshotted: BowmanActionResult = bowman.execute_uri(uri=snapshot_uri)
        restored: BowmanActionResult = bowman.execute_uri(uri=restore_uri)
        removed: BowmanActionResult = bowman.execute_uri(uri=remove_uri)
    expect(actual=snapshotted.data, expected=snapshot_data)
    expect(actual=restored.data, expected=restored_state)
    expect(actual=removed.data, expected={"status": "removed"})
    snapshot.assert_called_once_with(
        images=tmp_path.resolve(),
        name="state-worker",
        snapshot="ready",
        replace=True,
    )
    restore.assert_called_once_with(
        images=tmp_path.resolve(),
        name="state-worker",
        snapshot="ready",
    )
    stop.assert_called_once_with(
        images=tmp_path.resolve(),
        name="state-worker",
        remove=True,
    )
