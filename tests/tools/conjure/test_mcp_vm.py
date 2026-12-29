"""Verify VM ownership and provisioning failure cleanup without live guests."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest
from mcp_shipyard.environments import (
    EnvironmentPolicyError,
    EnvironmentProfile,
    ResourcePolicy,
)
from psutil import Process

from tests.tools.stationer.helpers import expect
from tools.conjure.mcp_vm import (
    VmEnvironment,
    VmEnvironmentProvider,
    VmTemplate,
    owned_paths,
)
from tools.conjure.models import CommandResult

if TYPE_CHECKING:
    from pathlib import Path
    from types import ModuleType

    from mcp_shipyard.models import JsonObject


def test_vm_first_save_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Clean the spawned worker even if its first ownership save fails.

    Args:
        tmp_path: Isolated image catalog root.
        monkeypatch: Controlled process, spawn and persistence boundaries.

    """
    profile: EnvironmentProfile = EnvironmentProfile(
        provider="qemu",
        template="linux",
        platform="linux",
    )
    provider: VmEnvironmentProvider = VmEnvironmentProvider(
        images=tmp_path,
        templates={"linux": VmTemplate(image="linux", platform="linux")},
    )
    process: MagicMock = MagicMock(spec=Process)
    process.create_time.return_value = 1.0
    spawned: MagicMock = MagicMock(
        return_value={"pid": 123, "overlay": "owned.qcow2"},
    )
    cleanup: MagicMock = MagicMock()
    module: ModuleType = import_module(name="tools.conjure.mcp_vm")
    monkeypatch.setattr(
        target=module,
        name="spawn_qemu_with_settings",
        value=spawned,
    )
    monkeypatch.setattr(
        target=module,
        name="Process",
        value=MagicMock(return_value=process),
    )
    monkeypatch.setattr(
        target=provider,
        name="_save",
        value=MagicMock(side_effect=OSError("disk full")),
    )
    monkeypatch.setattr(target=provider, name="_discard", value=cleanup)
    with pytest.raises(expected_exception=OSError, match="disk full"):
        _ = provider.create(
            name="mcp-123456781234567812345678",
            profile=profile,
        )
    expect(actual=cleanup.call_count, expected=1)
    state: JsonObject = cleanup.call_args.kwargs["state"]
    expect(actual=state["created"], expected=1.0)


@pytest.mark.parametrize("path", ["../outside", "foreign.qcow2"])
def test_vm_cleanup_boundary(tmp_path: Path, path: str) -> None:
    """Refuse nonowned cleanup paths before unlinking any artifact.

    Args:
        tmp_path: Owned instance directory.
        path: Foreign path embedded in a corrupt ownership record.

    """
    with pytest.raises(
        expected_exception=EnvironmentPolicyError,
        match="outside",
    ):
        _ = owned_paths(
            directory=tmp_path,
            name="mcp-example",
            state={"overlays": [str(object=tmp_path / path)]},
        )


def test_vm_template_refusal(tmp_path: Path) -> None:
    """Reject mismatched prepared guest layouts before spawning a VM.

    Args:
        tmp_path: Explicit image catalog root.

    """
    provider: VmEnvironmentProvider = VmEnvironmentProvider(
        images=tmp_path,
        templates={"linux": VmTemplate(image="linux", platform="linux")},
    )
    with pytest.raises(
        expected_exception=EnvironmentPolicyError,
        match="incompatible",
    ):
        _ = provider.template(
            profile=EnvironmentProfile(
                provider="qemu",
                template="linux",
                platform="windows",
            ),
        )


def test_vm_owned_lifecycle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Provision, recover, use and destroy one verified owned guest.

    Args:
        tmp_path: Isolated image instance and artifact directory.
        monkeypatch: Controlled QEMU and SSH process boundaries.

    """
    module: ModuleType = import_module(name="tools.conjure.mcp_vm")
    name: str = "mcp-123456781234567812345678"
    image_dir: Path = tmp_path / "image"
    instances: Path = image_dir / "instances"
    instances.mkdir(parents=True)
    overlay: Path = instances / f"{name}.qcow2"
    _ = overlay.write_bytes(data=b"overlay")
    state: JsonObject = {
        "pid": 123,
        "port": 2222,
        "key": "fixture-key",
        "user": "bootstrap",
        "overlay": str(object=overlay),
        "overlays": [str(object=overlay)],
    }
    process: MagicMock = MagicMock(spec=Process)
    process.create_time.return_value = 1.0
    process.cmdline.return_value = ["qemu", str(object=overlay)]
    monkeypatch.setattr(
        target=module,
        name="Process",
        value=MagicMock(return_value=process),
    )
    monkeypatch.setattr(
        target=module,
        name="spawn_qemu_with_settings",
        value=MagicMock(return_value=state),
    )
    monkeypatch.setattr(
        target=module,
        name="find_worker",
        value=MagicMock(return_value=(state, image_dir)),
    )
    monkeypatch.setattr(
        target=module,
        name="worker_dir",
        value=MagicMock(return_value=image_dir),
    )
    monkeypatch.setattr(
        target=module,
        name="ssh_argv",
        value=MagicMock(return_value=["ssh", "guest"]),
    )
    captured: MagicMock = MagicMock(
        return_value=CommandResult(
            command=("ssh",),
            return_code=0,
            stdout='{"status":200}',
            stderr="",
        ),
    )
    monkeypatch.setattr(target=module, name="capture", value=captured)
    channel: MagicMock = MagicMock()
    monkeypatch.setattr(
        target=module,
        name="ProcessTerminal",
        value=MagicMock(return_value=channel),
    )
    archive: Path = tmp_path / "shell.pyz"
    _ = archive.write_bytes(data=b"fixture")
    provider: VmEnvironmentProvider = VmEnvironmentProvider(
        images=tmp_path,
        templates={"linux": VmTemplate(image="linux", platform="linux")},
        shell_archive=archive,
    )
    profile: EnvironmentProfile = EnvironmentProfile(
        provider="qemu",
        template="linux",
        platform="linux",
        district_shell=True,
        policy=ResourcePolicy(expose_resources=True),
    )
    worker: VmEnvironment = provider.create(name=name, profile=profile)
    expect(actual=state["user"], expected="mcpagent")
    worker.pause()
    expect(actual=process.suspend.call_count, expected=1)
    worker.resume()
    expect(actual=process.resume.call_count, expected=1)
    recovered: VmEnvironment = provider.attach(name=name, profile=profile)
    expect(
        actual=recovered.run(
            argv=("python", "-V"),
            timeout_seconds=5,
        ).exit_code,
        expected=0,
    )
    recovered.install_shell()
    expect(
        actual=recovered.request_resource(
            port=8080,
            method="GET",
            path="/",
            body=b"",
            content_type="text/plain",
        ),
        expected={"status": 200},
    )
    expect(actual=recovered.open_terminal(), expected=channel)
    with pytest.raises(
        expected_exception=EnvironmentPolicyError,
        match="staging",
    ):
        recovered.stage(source=archive, destination="/outside/file")
    process.create_time.return_value = 2.0
    with pytest.raises(
        expected_exception=EnvironmentPolicyError,
        match="unrelated",
    ):
        _ = provider.attach(name=name, profile=profile)
    process.create_time.return_value = 1.0
    recovered.close()
    worker.close()
    expect(actual=overlay.exists(), expected=False)
    expect(actual=process.terminate.call_count, expected=1)
    expect(actual=channel.close.call_count, expected=1)
