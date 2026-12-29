"""Test transport-agnostic OpenSSH provisioning."""

from __future__ import annotations

from http.client import HTTPConnection, HTTPResponse
from subprocess import Popen
from typing import TYPE_CHECKING, final
from unittest.mock import patch
from urllib.parse import SplitResult, urlsplit

import pytest

from tests.tools.conjure.helpers import check, expect
from tools.charter import Charter
from tools.conjure import (
    SshBootstrapInstruction,
    SshBootstrapServer,
    SshInstaller,
    SshInstallRequest,
    SshInstallResult,
    SshTarget,
)
from tools.conjure.models import CommandResult

if TYPE_CHECKING:
    from pathlib import Path


@final
class FakeRunner:
    """Capture bootstrap uploads and commands without changing a host."""

    def __init__(self) -> None:
        """Initialize captured calls."""
        self.script: str = ""
        self.destination: str = ""
        self.command: tuple[str, ...] = ()

    def upload(
        self,
        *,
        source: Path,
        destination: str,
        recursive: bool | None = None,
    ) -> None:
        """Capture the generated provisioning script.

        Args:
            source: Local installer file scheduled for upload.
            destination: Remote path that would receive the script.
            recursive: Unused recursive-upload flag kept for protocol parity.

        """
        _ = recursive
        self.script = source.read_text(encoding="utf-8")
        self.destination = destination

    def run(
        self,
        *,
        command: tuple[str, ...],
        check: bool = False,
        timeout_seconds: float | None = None,
    ) -> CommandResult:
        """Capture execution and return a successful readiness marker.

        Args:
            command: Argv tuple the installer wanted to execute.
            check: Unused fail-fast flag kept for protocol parity.
            timeout_seconds: Unused deadline kept for protocol parity.

        Returns:
            Successful result containing the SSH readiness marker.

        """
        _ = (check, timeout_seconds)
        self.command = command
        return CommandResult(
            command=command,
            return_code=0,
            stdout="CONJURE_SSH_READY\n",
            stderr="",
        )


def _request(
    *,
    target: SshTarget,
    container: bool = False,
) -> SshInstallRequest:
    """Return one validated test request.

    Args:
        target: Operating system the installer targets.
        container: Provision for a container without an init system.

    Returns:
        Validated install request shared by the tests.

    """
    return SshInstallRequest(
        target=target,
        username="builder",
        public_key="ssh-ed25519 AAAAC3Nza test@conjure",
        host="guest.example",
        port=2222,
        container=container,
        elevated=True,
    )


@pytest.mark.parametrize(
    ("target", "needle"),
    [
        (SshTarget.LINUX, "openssh-server"),
        (SshTarget.MACOS, "systemsetup -setremotelogin on"),
        (SshTarget.WINDOWS, "Add-WindowsCapability"),
    ],
)
def test_installer_uses_one_runner_contract(
    target: SshTarget,
    needle: str,
) -> None:
    """Host and VM channels receive the appropriate idempotent script.

    Args:
        target: Operating system under test.
        needle: Platform-specific script fragment that must appear.

    """
    runner: FakeRunner = FakeRunner()
    result: SshInstallResult = SshInstaller.install(
        runner=runner,
        request=_request(target=target),
    )
    check(
        condition=needle in runner.script,
        reason=f"installer script missing {needle}",
    )
    expect(actual=result.host, expected="guest.example")
    expect(actual=result.port, expected=2222)
    expect(
        actual=runner.command[0],
        expected=("powershell.exe" if target is SshTarget.WINDOWS else "sh"),
    )
    check(
        condition="kill -HUP" not in runner.script,
        reason=(
            "direct runner provisioning must not manage an interactive "
            "terminal"
        ),
    )


def test_linux_container_starts_sshd_without_an_init_system() -> None:
    """Docker provisioning starts sshd directly instead of using systemd."""
    script: str = SshInstaller.script(
        request=_request(target=SshTarget.LINUX, container=True),
    )
    for required in ("ssh-keygen -A", "nohup /usr/sbin/sshd"):
        check(
            condition=required in script,
            reason=f"container script missing {required}",
        )


def test_debian_installer_repairs_disposable_legacy_guests() -> None:
    """Old or broken Debian-family guests are repaired before OpenSSH."""
    script: str = SshInstaller.script(request=_request(target=SshTarget.LINUX))
    for required in (
        "apt-get -f install -y",
        "apt-get remove -y spice-webdavd",
        "old-releases.ubuntu.com/ubuntu",
        "user=$(id -un)",
        "/usr/sbin/sshd -t",
        "pgrep -x sshd",
    ):
        check(
            condition=required in script,
            reason=f"legacy recovery script missing {required}",
        )


def test_manual_linux_fallback_reports_handoff_then_closes_terminal() -> None:
    """Interactive Linux fallback visibly hands off after its callback."""
    script: str = SshInstaller.script(
        request=_request(target=SshTarget.LINUX),
        ready_url="https://temporary.example/ready",
    )
    for required in (
        "\\033[1;32m✓ SSH READY",
        "Continuing remotely…",
        "sleep 2",
        'kill -HUP "$PPID"',
    ):
        check(
            condition=required in script,
            reason=f"manual handoff script missing {required}",
        )


@pytest.mark.parametrize("target", list(SshTarget))
def test_unspecified_username_is_detected_by_the_target(
    target: SshTarget,
) -> None:
    """Every target can provision the account active inside the guest.

    Args:
        target: Operating system the script is generated for.

    """
    request: SshInstallRequest = SshInstallRequest(
        target=target,
        public_key="ssh-ed25519 AAAAC3Nza test@conjure",
        host="guest.example",
        elevated=True,
    )
    script: str = SshInstaller.script(request=request)
    expected: str = {
        SshTarget.LINUX: "user=$(id -un)",
        SshTarget.MACOS: "user=$(id -un)",
        SshTarget.WINDOWS: "$user = $env:USERNAME",
    }[target]
    check(
        condition=expected in script,
        reason=f"{target.value} script does not discover its current user",
    )


@pytest.mark.parametrize("target", list(SshTarget))
def test_manual_fallback_serves_a_verified_copy_paste_command(
    target: SshTarget,
) -> None:
    """Missing execution channels can fall back to a temporary HTTP script.

    Args:
        target: Operating system under test.

    """
    with SshBootstrapServer(request=_request(target=target)) as server:
        instruction: SshBootstrapInstruction = server.instruction
        location: SplitResult = urlsplit(url=instruction.url)
        connection: HTTPConnection = HTTPConnection(
            host=location.hostname or "",
            port=location.port,
            timeout=2.0,
        )
        connection.request(method="GET", url=location.path)
        reply: HTTPResponse = connection.getresponse()
        payload: bytes = reply.read()
        connection.close()
        ready_url: str | None = (
            f"{location.scheme}://{location.netloc}/ready"
            if target is SshTarget.LINUX
            else None
        )
        expect(
            actual=payload.decode(encoding="utf-8"),
            expected=SshInstaller.script(
                request=_request(target=target),
                ready_url=ready_url,
            ),
        )
        check(
            condition="curl" in instruction.command,
            reason="copy-paste command must download with curl",
        )
        if target is SshTarget.LINUX:
            callback: HTTPConnection = HTTPConnection(
                host=location.hostname or "",
                port=location.port,
                timeout=2.0,
            )
            report: bytes = b"host=guest\naddresses=10.0.2.15\nport=2222\n"
            callback.request(method="POST", url="/ready", body=report)
            _ = callback.getresponse().read()
            callback.close()
            expect(
                actual=server.wait_until_ready(timeout_seconds=1.0),
                expected=report.decode(encoding="utf-8"),
            )


def test_public_fallback_uses_charter_and_shortener() -> None:
    """The user-facing command contains the temporary shortened public URL."""
    process: Popen[bytes] = Popen(args=("true",))
    charter: Charter = Charter(
        process=process,
        public_url="https://temporary.example",
    )
    with (
        patch(
            target="tools.conjure.ssh_installer.open_charter",
            return_value=charter,
        ) as opening,
        patch(
            target="tools.conjure.ssh_installer.shorten_url",
            return_value="https://short.example/ssh",
        ) as shortening,
    ):
        server: SshBootstrapServer = SshInstaller.fallback(
            request=_request(target=SshTarget.LINUX),
            backend="runlocal",
            alias="install-ssh",
        )
        instruction: SshBootstrapInstruction = server.instruction
        server.close()
    opening.assert_called_once()
    shortening.assert_called_once_with(
        url="https://temporary.example/install-ssh.sh",
        alias="install-ssh",
    )
    check(
        condition="https://short.example/ssh" in instruction.command,
        reason="instruction must contain the shortened public URL",
    )


def test_invalid_install_requests_are_rejected() -> None:
    """Privileged script inputs reject unsafe values before interpolation."""
    with pytest.raises(expected_exception=ValueError, match="username"):
        _ = SshInstallRequest(
            target=SshTarget.LINUX,
            username="bad user",
            public_key="ssh-ed25519 AAAAC3Nza test@conjure",
            host="guest.example",
        )
    with pytest.raises(expected_exception=ValueError, match="public key"):
        _ = SshInstallRequest(
            target=SshTarget.LINUX,
            username="builder",
            public_key="not-a-key",
            host="guest.example",
        )
    with pytest.raises(expected_exception=ValueError, match="host"):
        _ = SshInstallRequest(
            target=SshTarget.LINUX,
            username="builder",
            public_key="ssh-ed25519 AAAAC3Nza test@conjure",
            host="",
        )
    with pytest.raises(expected_exception=ValueError, match="port"):
        _ = SshInstallRequest(
            target=SshTarget.LINUX,
            username="builder",
            public_key="ssh-ed25519 AAAAC3Nza test@conjure",
            host="guest.example",
            port=0,
        )
