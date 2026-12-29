"""Tests for the offline first-account script run from macOS Recovery."""

from __future__ import annotations

from os import environ
from stat import S_IMODE
from subprocess import CompletedProcess, run
from typing import TYPE_CHECKING, Final, final

import pytest

from tools.conjure.macos_account import AccountRequest, account_script
from tools.conjure.qemu_images import ExportError

from .helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path


@final
class Constants:
    """Group module-level constants.

    Attributes:
        key: Grouped module constant.
        credential: Grouped module constant.

    """

    key: Final[str] = "ssh-ed25519 AAAAC3Nza image-key"
    credential: Final[str] = "x"


def _hostile(*, marker: Path) -> str:
    """Build a credential full of shell syntax that would create a file.

    Args:
        marker: File the embedded command would create if it ever ran.

    Returns:
        A string mixing quotes, expansions and command separators.

    """
    return f"""p'a"ss $(touch {marker}) `id` ;rm -rf / &"""


def _request(*, credential: str = Constants.credential) -> AccountRequest:
    """Create an account request.

    Args:
        credential: Login credential.

    Returns:
        A request using the default volume.

    """
    return AccountRequest(
        username="builder",
        realname="Image Builder",
        password=credential,
        public_key=Constants.key,
    )


def _stubs(*, directory: Path) -> Path:
    """Create stand-ins for the Recovery tools that record their arguments.

    Args:
        directory: Directory that receives the stubs and the call log.

    Returns:
        The log file, one invocation per line, arguments tab-separated.

    """
    log: Path = directory / "calls.log"
    bin_directory: Path = directory / "bin"
    bin_directory.mkdir()
    for tool in ("dscl", "diskutil", "plutil", "chown"):
        stub: Path = bin_directory / tool
        stub.write_text(
            data=(
                "#!/bin/sh\n"
                f'printf "{tool}" >> {log}\n'
                'for argument in "$@"; do printf "\\t%s" "$argument" '
                f">> {log}; done\n"
                f'printf "\\n" >> {log}\n'
            ),
            encoding="utf-8",
        )
        stub.chmod(mode=493)
    return log


def _run(*, tmp_path: Path, request: AccountRequest) -> list[list[str]]:
    """Run the generated script against a fake mounted Data volume.

    Args:
        tmp_path: Isolated workspace.
        request: Account to create.

    Returns:
        Every stubbed tool invocation, each as ``[tool, *arguments]``.

    """
    log: Path = _stubs(directory=tmp_path)
    mounts: Path = tmp_path / "Volumes"
    data: Path = mounts / f"{request.volume} - Data"
    (data / "private" / "var" / "db" / "dslocal").mkdir(parents=True)
    script: Path = tmp_path / "account.sh"
    script.write_text(
        data=account_script(request=request, mount_root=str(object=mounts)),
        encoding="utf-8",
    )
    result: CompletedProcess[str] = run(
        args=["/bin/sh", str(object=script)],
        env={**environ, "PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )
    check(
        condition=result.returncode == 0,
        reason=f"script failed: {result.stderr}",
    )
    return [
        line.split(sep="\t")
        for line in log.read_text(encoding="utf-8").splitlines()
    ]


def test_hostile_values_reach_the_tools_verbatim(tmp_path: Path) -> None:
    """Quotes, spaces and shell syntax are passed as plain data.

    Args:
        tmp_path: Isolated workspace.

    """
    marker: Path = tmp_path / "executed"
    hostile: str = _hostile(marker=marker)
    calls: list[list[str]] = _run(
        tmp_path=tmp_path,
        request=_request(credential=hostile),
    )
    passwd: list[str] = next(
        call for call in calls if call[0] == "dscl" and "-passwd" in call
    )
    expect(actual=passwd[-1], expected=hostile)
    check(
        condition=not marker.exists(),
        reason="the password was executed as shell code",
    )
    realname: list[str] = next(
        call for call in calls if call[0] == "dscl" and "RealName" in call
    )
    expect(actual=realname[-1], expected="Image Builder")


def test_account_record_has_the_first_user_identity(tmp_path: Path) -> None:
    """The record gets uid 501, the staff group and an admin membership.

    Args:
        tmp_path: Isolated workspace.

    """
    calls: list[list[str]] = _run(tmp_path=tmp_path, request=_request())
    flat: list[str] = ["\t".join(call) for call in calls]
    for expected in (
        "UniqueID\t501",
        "PrimaryGroupID\t20",
        "NFSHomeDirectory\t/Users/builder",
        "UserShell\t/bin/zsh",
        "-append\t/Local/Default/Groups/admin\tGroupMembership\tbuilder",
    ):
        check(
            condition=any(expected in line for line in flat),
            reason=f"missing dscl change: {expected!r}",
        )
    check(
        condition=any(line.startswith("chown\t-R\t501:20") for line in flat),
        reason="home directory ownership was not set",
    )


def test_files_land_on_the_data_volume(tmp_path: Path) -> None:
    """SSH key, sudo rule and setup marker are written with safe modes.

    Args:
        tmp_path: Isolated workspace.

    """
    _ = _run(tmp_path=tmp_path, request=_request())
    data: Path = tmp_path / "Volumes" / "MacintoshHD - Data"
    keys: Path = data / "Users" / "builder" / ".ssh" / "authorized_keys"
    expect(
        actual=keys.read_text(encoding="utf-8"),
        expected=f"{Constants.key}\n",
    )
    expect(actual=S_IMODE(keys.stat().st_mode), expected=384)
    expect(actual=S_IMODE(keys.parent.stat().st_mode), expected=448)
    sudoers: Path = data / "private" / "etc" / "sudoers.d" / "builder"
    expect(
        actual=sudoers.read_text(encoding="utf-8"),
        expected="builder ALL=(ALL) NOPASSWD: ALL\n",
    )
    expect(actual=S_IMODE(sudoers.stat().st_mode), expected=288)
    check(
        condition=(
            data / "private" / "var" / "db" / ".AppleSetupDone"
        ).is_file(),
        reason="setup marker missing",
    )
    disabled: Path = (
        data
        / "private"
        / "var"
        / "db"
        / "com.apple.xpc.launchd"
        / "disabled.plist"
    )
    check(condition=disabled.is_file(), reason="launchd overrides missing")


def test_missing_data_volume_stops_the_script(tmp_path: Path) -> None:
    """Without the Data volume nothing is written and the script fails.

    Args:
        tmp_path: Isolated workspace.

    """
    _ = _stubs(directory=tmp_path)
    script: Path = tmp_path / "account.sh"
    script.write_text(
        data=account_script(
            request=_request(),
            mount_root=str(object=tmp_path / "nowhere"),
        ),
        encoding="utf-8",
    )
    result: CompletedProcess[str] = run(
        args=["/bin/sh", str(object=script)],
        env={**environ, "PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )
    check(condition=result.returncode != 0, reason="script should fail")
    check(
        condition="Data volume not found" in result.stderr,
        reason="failure did not say why",
    )


@pytest.mark.parametrize(
    argnames="username",
    argvalues=["", "Root", "a b", "../x", "x;y", "1abc"],
)
def test_unusable_account_names_are_rejected(username: str) -> None:
    """Names that are not valid short names never reach the script.

    Args:
        username: Candidate account name.

    """
    with pytest.raises(expected_exception=ExportError, match="account name"):
        _ = account_script(
            request=AccountRequest(
                username=username,
                realname="x",
                password=Constants.credential,
                public_key=Constants.key,
            ),
        )


def test_user_ids_below_the_first_account_are_rejected() -> None:
    """System and root IDs cannot be used for the first account."""
    with pytest.raises(expected_exception=ExportError, match="501"):
        _ = account_script(
            request=AccountRequest(
                username="builder",
                realname="x",
                password=Constants.credential,
                public_key=Constants.key,
                uid=0,
            ),
        )
