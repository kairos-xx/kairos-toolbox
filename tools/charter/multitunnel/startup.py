# Copyright (c) 2026 MultiTunnel contributors.
"""User-scoped launchd, systemd and Windows scheduled-start installers."""

from __future__ import annotations

from os import getuid
from pathlib import Path
from platform import system
from plistlib import dumps as plist_dumps
from subprocess import CompletedProcess, list2cmdline
from sys import executable

from tools.charter.multitunnel.native import run_native


def _user_id() -> int:
    """Return the Unix user ID only on hosts where the API exists.

    Returns:
        Running user ID.

    """
    return getuid()


def startup_target(*, state_dir: Path, platform: str | None = None) -> Path:
    """Select the documented user-scoped service configuration location.

    Args:
        state_dir: Private MultiTunnel runtime directory.
        platform: Optional platform override for deterministic tests.

    Returns:
        Native service configuration path.

    Raises:
        ValueError: Host operating system is unsupported.

    """
    operating_system: str = platform or system()
    if operating_system == "Darwin":
        return (
            Path.home()
            / "Library"
            / "LaunchAgents"
            / "dev.multitunnel.agent.plist"
        )
    if operating_system == "Linux":
        return (
            Path.home()
            / ".config"
            / "systemd"
            / "user"
            / "tools.charter.multitunnel.service"
        )
    if operating_system == "Windows":
        return state_dir / "multitunnel-startup.txt"
    msg: str = f"Unsupported startup platform: {operating_system}"
    raise ValueError(msg)


def startup_config(*, config_file: Path, platform: str | None = None) -> bytes:
    """Render a persistent user startup definition with absolute paths.

    Args:
        config_file: Configuration source for managed worker.
        platform: Optional platform override.

    Returns:
        Native service definition without embedded credentials.

    Raises:
        ValueError: Host operating system is unsupported.

    """
    operating_system: str = platform or system()
    arguments: list[str] = [
        executable,
        "-m",
        "tools.charter.multitunnel",
        "run",
        "--config",
        str(object=config_file.resolve()),
    ]
    if operating_system == "Darwin":
        return plist_dumps(
            value={
                "Label": "dev.multitunnel.agent",
                "ProgramArguments": arguments,
                "RunAtLoad": True,
                "KeepAlive": True,
            },
        )
    if operating_system == "Linux":
        command_line: str = " ".join(
            argument.replace("%", "%%").replace(" ", "\\x20")
            for argument in arguments
        )
        return (
            "\n".join(
                (
                    "[Unit]",
                    "Description=MultiTunnel service manager",
                    "After=network-online.target",
                    "[Service]",
                    "Type=simple",
                    f"ExecStart={command_line}",
                    "Restart=on-failure",
                    "RestartSec=5",
                    "[Install]",
                    "WantedBy=default.target",
                    "",
                ),
            )
        ).encode(encoding="utf-8")
    if operating_system == "Windows":
        return list2cmdline(seq=arguments).encode(encoding="utf-8")
    msg: str = f"Unsupported startup platform: {operating_system}"
    raise ValueError(msg)


def _manage_windows(*, config_file: Path, install: bool) -> None:
    """Install or remove a user logon task without embedding credentials.

    Args:
        config_file: Validated absolute application configuration path.
        install: Whether to add rather than remove the scheduled task.

    Raises:
        RuntimeError: Windows Task Scheduler rejected the operation.

    """
    arguments: list[str] = (
        [
            "schtasks",
            "/Create",
            "/F",
            "/TN",
            "MultiTunnel",
            "/SC",
            "ONLOGON",
            "/TR",
            startup_config(
                config_file=config_file,
                platform="Windows",
            ).decode(),
        ]
        if install
        else ["schtasks", "/Delete", "/F", "/TN", "MultiTunnel"]
    )
    result: CompletedProcess[str] = run_native(args=arguments, timeout=15.0)
    if result.returncode:
        msg: str = f"Windows scheduler operation failed: {result.stderr[:200]}"
        raise RuntimeError(msg)


def manage_startup(
    *,
    state_dir: Path,
    config_file: Path,
    install: bool,
) -> Path:
    """Install or uninstall the per-user startup definition explicitly.

    Args:
        state_dir: Persistent MultiTunnel state directory.
        config_file: Absolute TOML configuration path.
        install: Whether to install rather than uninstall.

    Returns:
        Native service definition path.

    Raises:
        RuntimeError: Native service enable/disable command failed.

    """
    operating_system: str = system()
    destination: Path = startup_target(
        state_dir=state_dir,
        platform=operating_system,
    )
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if operating_system == "Windows":
        _manage_windows(config_file=config_file, install=install)
        return destination
    if install:
        _ = destination.write_bytes(
            data=startup_config(
                config_file=config_file,
                platform=operating_system,
            ),
        )
        destination.chmod(mode=0o600)
    if operating_system == "Darwin":
        arguments: list[str] = [
            "launchctl",
            "bootstrap" if install else "bootout",
            f"gui/{_user_id()}",
            str(object=destination),
        ]
        result: CompletedProcess[str] = run_native(
            args=arguments,
            timeout=15.0,
        )
        if result.returncode:
            msg: str = f"launchd operation failed: {result.stderr[:200]}"
            raise RuntimeError(msg)
        if not install:
            destination.unlink(missing_ok=True)
        return destination
    if operating_system == "Linux":
        action: list[str] = (
            [
                "systemctl",
                "--user",
                "enable",
                "--now",
                "tools.charter.multitunnel.service",
            ]
            if install
            else [
                "systemctl",
                "--user",
                "disable",
                "--now",
                "tools.charter.multitunnel.service",
            ]
        )
        if install:
            _ = run_native(
                args=["systemctl", "--user", "daemon-reload"],
                timeout=15.0,
            )
        action_result: CompletedProcess[str] = run_native(
            args=action,
            timeout=15.0,
        )
        if action_result.returncode:
            msg = f"systemd operation failed: {action_result.stderr[:200]}"
            raise RuntimeError(msg)
        if not install:
            destination.unlink(missing_ok=True)
            _ = run_native(
                args=["systemctl", "--user", "daemon-reload"],
                timeout=15.0,
            )
        return destination
    msg = f"Unsupported startup host: {operating_system}"
    raise RuntimeError(msg)
