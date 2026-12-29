"""Provision SSH inside a registered UTM guest through its guest agent."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from pathlib import Path
from sys import stdout
from typing import TYPE_CHECKING

from tools.conjure.config import UtmConfig
from tools.conjure.ssh_installer import (
    SshInstaller,
    SshInstallRequest,
    SshInstallResult,
    SshTarget,
)
from tools.conjure.utm_runner import UtmRunner

if TYPE_CHECKING:
    from tools.conjure.models import CommandResult


def provision(
    *,
    name: str,
    public_key: Path,
    target: SshTarget,
    username: str | None = None,
    timeout_seconds: float = 600.0,
) -> SshInstallResult:
    """Install and start OpenSSH through a UTM guest-agent channel.

    Args:
        name: Registered UTM guest name or UUID.
        public_key: Public key authorized in the guest.
        target: Guest operating-system family.
        username: Existing guest account; current guest user when omitted.
        timeout_seconds: Maximum guest-agent startup wait.

    Returns:
        Provisioned SSH endpoint metadata.

    """
    key: str = (
        public_key.expanduser().resolve().read_text(encoding="utf-8").strip()
    )
    with UtmRunner(
        config=UtmConfig(
            name=name,
            start_timeout_seconds=timeout_seconds,
            stop_on_close=True,
            platform="windows" if target is SshTarget.WINDOWS else "linux",
        ),
    ) as runner:
        selected_username: str | None = username
        if selected_username is None:
            discovered: CommandResult = runner.run(
                command=(
                    "powershell.exe",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    "[Console]::WriteLine($env:USERNAME)",
                ),
                check=True,
                timeout_seconds=60.0,
            )
            selected_username = discovered.stdout.strip().splitlines()[-1]
        return SshInstaller.install(
            runner=runner,
            request=SshInstallRequest(
                target=target,
                public_key=key,
                host=runner.ip_address() or "127.0.0.1",
                username=selected_username,
                elevated=True,
            ),
        )


def main(arguments: list[str] | None = None) -> None:
    """Parse provisioning arguments and install OpenSSH.

    Args:
        arguments: Arguments excluding the executable name.

    """
    parser: ArgumentParser = ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("--public-key", type=Path, required=True)
    parser.add_argument(
        "--target",
        choices=tuple(target.value for target in SshTarget),
        default=SshTarget.WINDOWS.value,
    )
    parser.add_argument("--username")
    parser.add_argument("--timeout", type=float, default=600.0)
    parsed: Namespace = parser.parse_args(args=arguments)
    result: SshInstallResult = provision(
        name=parsed.name,
        public_key=parsed.public_key,
        target=SshTarget(parsed.target),
        username=parsed.username,
        timeout_seconds=parsed.timeout,
    )
    _ = stdout.write(
        f"SSH ready for {result.username or 'current user'} at "
        f"{result.host}:{result.port}\n",
    )


if __name__ == "__main__":
    main()
