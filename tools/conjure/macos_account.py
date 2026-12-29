"""Create the first macOS account offline, from Recovery's Terminal.

Setup Assistant has no supported unattended mode, but a freshly installed
system is not running while Recovery is, so its Data volume can be edited
directly: the account is written into the local directory node, the setup
marker is created, Remote Login is switched on and the image's public SSH key
is installed. The next normal boot then skips Setup Assistant and accepts the
key. Conjure generates the shell script here; delivering and running it is the
caller's job.
"""

from __future__ import annotations

from dataclasses import dataclass
from re import fullmatch
from shlex import quote
from typing import Final, final

from tools.conjure.qemu_images import ExportError


@final
class Constants:
    """Fixed values of the account script.

    Attributes:
        name_pattern: Pattern a short account name must match.
        empty_plist: Minimal property list used when none exists yet.
        first_uid: Lowest user ID macOS gives an ordinary account.

    """

    name_pattern: Final[str] = r"[a-z_][a-z0-9_-]{0,30}"
    empty_plist: Final[str] = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<plist version="1.0"><dict/></plist>'
    )
    first_uid: Final[int] = 501


@dataclass(frozen=True, slots=True, kw_only=True)
class AccountRequest:
    """Describe the administrator account to create.

    Attributes:
        username: Short account name, also the home directory name.
        realname: Full name shown at the login window.
        password: Login password; the account also gets passwordless sudo.
        public_key: SSH public key written to ``authorized_keys``.
        volume: Name of the installed system volume. Its Data volume is
            ``"<volume> - Data"``.
        uid: Numeric user ID of the first account.

    """

    username: str
    realname: str
    password: str
    public_key: str
    volume: str = "MacintoshHD"
    uid: int = Constants.first_uid


def account_script(
    *,
    request: AccountRequest,
    mount_root: str = "/Volumes",
) -> str:
    """Build the script that creates the account on the Data volume.

    Every value that comes from the caller is shell-quoted, so a password or
    name containing quotes, spaces or shell syntax is written verbatim.

    Args:
        request: Account to create.
        mount_root: Directory under which Recovery mounts volumes.

    Returns:
        A POSIX shell script for Recovery's Terminal.

    Raises:
        ExportError: When the account name or user ID cannot be used.

    """
    if (
        fullmatch(pattern=Constants.name_pattern, string=request.username)
        is None
    ):
        msg: str = f"Invalid macOS account name {request.username!r}"
        raise ExportError(msg)
    if request.uid < Constants.first_uid:
        msg = (
            "The first macOS account must use a user ID of "
            f"{Constants.first_uid} or more"
        )
        raise ExportError(msg)
    user: str = quote(s=request.username)
    record: str = quote(s=f"/Local/Default/Users/{request.username}")
    data: str = quote(s=f"{mount_root}/{request.volume} - Data")
    lines: list[str] = [
        "set -eu",
        f"DATA={data}",
        'diskutil mount "$(basename "$DATA")" >/dev/null 2>&1 || true',
        '[ -d "$DATA/private/var/db/dslocal" ] || {',
        '  echo "Data volume not found at $DATA" >&2',
        "  exit 1",
        "}",
        'NODE="$DATA/private/var/db/dslocal/nodes/Default"',
        f"RECORD={record}",
        'dscl -f "$NODE" localhost -create "$RECORD"',
        'dscl -f "$NODE" localhost -create "$RECORD" UserShell /bin/zsh',
        f'dscl -f "$NODE" localhost -create "$RECORD" RealName '
        f"{quote(s=request.realname)}",
        f'dscl -f "$NODE" localhost -create "$RECORD" UniqueID {request.uid}',
        'dscl -f "$NODE" localhost -create "$RECORD" PrimaryGroupID 20',
        f'dscl -f "$NODE" localhost -create "$RECORD" NFSHomeDirectory '
        f"{quote(s=f'/Users/{request.username}')}",
        f'dscl -f "$NODE" localhost -passwd "$RECORD" '
        f"{quote(s=request.password)}",
        'dscl -f "$NODE" localhost -append /Local/Default/Groups/admin '
        f"GroupMembership {user}",
        f'HOME_DIR="$DATA/Users"/{user}',
        'mkdir -p "$HOME_DIR/.ssh"',
        f"printf '%s\\n' {quote(s=request.public_key)} "
        '> "$HOME_DIR/.ssh/authorized_keys"',
        'chmod 700 "$HOME_DIR/.ssh"',
        'chmod 600 "$HOME_DIR/.ssh/authorized_keys"',
        f'chown -R {request.uid}:20 "$HOME_DIR"',
        'mkdir -p "$DATA/private/etc/sudoers.d"',
        f'printf "%s ALL=(ALL) NOPASSWD: ALL\\n" {user} '
        f'> "$DATA/private/etc/sudoers.d/"{user}',
        f'chmod 440 "$DATA/private/etc/sudoers.d/"{user}',
        'DISABLED="$DATA/private/var/db/com.apple.xpc.launchd/disabled.plist"',
        'mkdir -p "$(dirname "$DISABLED")"',
        "[ -f \"$DISABLED\" ] || printf '%s\\n' "
        f"{quote(s=Constants.empty_plist)} "
        '> "$DISABLED"',
        'plutil -replace com.openssh.sshd -bool NO "$DISABLED"',
        'touch "$DATA/private/var/db/.AppleSetupDone"',
        'echo "account created"',
    ]
    return "\n".join(lines) + "\n"
