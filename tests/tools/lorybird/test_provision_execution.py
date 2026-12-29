# Copyright (c) 2026
"""Exercise provisioning decisions with synthetic guest boundaries."""

from __future__ import annotations

from functools import partial
from io import BytesIO
from json import dumps
from plistlib import dump as dump_plist
from signal import SIGKILL
from tarfile import TarInfo
from tarfile import open as tar_open
from types import SimpleNamespace
from typing import TYPE_CHECKING, Final, Literal, Self

import pytest

from tests.tools.lorybird.test_provision import DIGEST
from tools.lorybird.native.provision import provision

if TYPE_CHECKING:
    from pathlib import Path
    from types import TracebackType

CHILD: Final[int] = 123
READER: Final[int] = 10
WRITER: Final[int] = 11
PROFILE: Final[str] = "minimal"


class SSHFixture:
    """Synthetic guest banner, never opens a real port."""

    def __enter__(self) -> Self:
        """Return synthetic peer.

        Returns:
            The same synthetic context-managed peer.

        """
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Do not close actual network resources.

        Args:
            exc_type: Exception type on context exit.
            exc_value: Exception value on context exit.
            traceback: Exception traceback on context exit.

        """

    @staticmethod
    def settimeout(value: float) -> None:
        """Accept only the recipe's bounded timeout.

        Args:
            value: Exact input value under test.

        """
        if value != 1:
            pytest.fail(reason="Unbounded guest banner timeout.")

    @staticmethod
    def recv(size: int) -> bytes:
        """Return an exact synthetic SSH handshake prefix.

        Args:
            size: Maximum fixture read size.

        Returns:
            Bounded synthetic response bytes.

        """
        if size < len(b"SSH-"):
            pytest.fail(reason="Unexpected guest banner read limit.")
        return b"SSH-2.0-fixture"


def approved_guest() -> None:
    """Represent successful owner-authorized guest platform probe."""


def fixture_output(*, argv: tuple[str, ...]) -> str:
    """Return exact known synthetic tool outputs for recipe invocations.

    Args:
        argv: Fixed command from the recipe.

    Returns:
        Synthetic tool output, not measured host or guest data.

    """
    if argv[-1] == "--version":
        versions: dict[str, str] = {
            "python": "Python 3.13.9",
            "uv": "uv 0.1.0",
            "git": "git version fixture",
            "node": "v22.1.0"
            if len(argv) == len((argv[0], "--version"))
            else "10.1.0",
        }
        executable: str = argv[0]
        return versions.get(
            executable.rsplit(sep="/", maxsplit=1)[-1],
            "unknown",
        )
    if "-dv" in argv:
        return "TeamIdentifier=FIXTURE"
    return {
        "-V": "OpenSSH_fixture",
        provision.Constants.smoke: "130.0.0.0",
        (
            "from importlib.metadata import version;"
            "print(version('playwright'))"
        ): "1.64.1",
    }.get(argv[-1], "ok")


def fixture_peer(address: tuple[str, int], timeout: float) -> SSHFixture:
    """Require the actual loopback-only connection parameters.

    Args:
        address: Expected fixture endpoint address.
        timeout: Bounded timeout.

    Returns:
        Synthetic SSH peer.

    """
    if (address, timeout) != (("127.0.0.1", 22), 1):
        pytest.fail(reason="Unexpected guest network destination.")
    return SSHFixture()


def fixture_accessible(path: str, mode: int) -> bool:
    """Report synthetic approved guest SFTP client availability.

    Args:
        mode: Requested file permission mode.
        path: Explicit fixture file or executable path.

    Returns:
        Whether the fixture satisfies the requested access mode.

    """
    return path == "/usr/bin/sftp" and mode > 0


def patch_guest(
    *,
    monkeypatch: pytest.MonkeyPatch,
    home: Path,
) -> list[tuple[str, ...]]:
    """Replace only the external OS/guest command and banner boundaries.

    Args:
        monkeypatch: Scoped test fixture.
        home: Isolated guest-home substitute.

    Returns:
        Actual command argv requested by the provisioner.

    """
    commands: list[tuple[str, ...]] = []

    def command(
        *,
        argv: tuple[str, ...],
        root: Path | None = None,
        browsers: Path | None = None,
    ) -> str:
        """Capture a fixed recipe invocation and return fixture output.

        Args:
            argv: Exact argument vector.
            browsers: Explicit fixture browser payload path.
            root: Explicit fixture root directory.

        Returns:
            Synthetic command output.

        """
        commands.append(argv)
        if browsers is not None and (
            root is None or browsers != root / "browsers"
        ):
            pytest.fail(reason="Browser cache escapes the edition.")
        return fixture_output(argv=argv)

    monkeypatch.setattr(
        target=provision,
        name="require_guest",
        value=approved_guest,
    )
    monkeypatch.setattr(target=provision, name="command", value=command)
    monkeypatch.setattr(
        target=provision,
        name="create_connection",
        value=fixture_peer,
    )
    monkeypatch.setattr(
        target=provision,
        name="access",
        value=fixture_accessible,
    )
    monkeypatch.setattr(target=provision.Path, name="home", value=lambda: home)
    return commands


def tree_archive(
    *,
    root: Path,
    kind: str,
    names: dict[str, bytes],
) -> dict[str, object]:
    """Build an actual local tar fixture and exact manifest row.

    Args:
        root: Selected temporary cache.
        kind: Profile artifact kind.
        names: Actual archive file paths and bytes.

    Returns:
        Synthetic reviewed artifact metadata.

    """
    archive: Path = root / f"{kind}.tar"
    with tar_open(name=archive, mode="w") as stream:
        for name, value in names.items():
            member: TarInfo = TarInfo(name=name)
            member.size = len(value)
            stream.addfile(
                tarinfo=member,
                fileobj=BytesIO(initial_bytes=value),
            )
    return {
        "kind": kind,
        "file": archive.name,
        "source": "https://example.invalid/fixture",
        "sha256": provision.sha(path=archive),
        "bytes": archive.stat().st_size,
        "expanded_bytes": 4096,
        "license": "synthetic fixture",
        "license_reviewed": True,
    }


def cache(*, root: Path, profile: str = PROFILE) -> provision.Manifest:
    """Create an exact synthetic profile cache for local application tests.

    Args:
        root: Empty fixture cache directory.
        profile: Profile to prepare.

    Returns:
        Validated manifest for actual test tar files.

    """
    root.mkdir()
    wheels: dict[str, object] = tree_archive(
        root=root,
        kind="wheels",
        names={
            "requirements.lock": (
                f"uv==0.1.0 --hash=sha256:{DIGEST}\n".encode()
            ),
        },
    )
    versions: dict[str, str] = {"python": "3.13.9", "uv": "0.1.0"}
    artifacts: list[dict[str, object]] = [wheels]
    if profile != PROFILE:
        versions.update(node="22.1.0", npm="10.1.0")
        artifacts.append(
            tree_archive(
                root=root,
                kind="node",
                names={"node-fixture/bin/node": b"fixture"},
            ),
        )
    (root / "manifest.json").write_text(
        data=dumps(
            obj={
                "schema": "lorybird-provision/v1",
                "target": "macos-arm64",
                "profile": profile,
                "versions": versions,
                "artifacts": artifacts,
            },
        ),
        encoding="utf-8",
    )
    return provision.load(root=root, profile=profile)


@pytest.mark.parametrize("profile", ["minimal", "dev"])
def test_apply_and_reverify_edition(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    profile: str,
) -> None:
    """Exercise actual edition creation, extraction and receipt logic.

    Args:
        monkeypatch: Pytest scoped replacement fixture.
        profile: Selected guest provisioning profile.
        tmp_path: Pytest private temporary directory.

    """
    root: Path = tmp_path.resolve() / "cache"
    manifest: provision.Manifest = cache(root=root, profile=profile)
    home: Path = tmp_path.resolve() / "home"
    home.mkdir()
    commands: list[tuple[str, ...]] = patch_guest(
        monkeypatch=monkeypatch,
        home=home,
    )
    result: dict[str, provision.ManifestValue] = provision.provision(
        root=root,
        profile=profile,
        operation="apply",
    )
    target: Path = home / ".lorybird-toolchains" / manifest.digest
    receipt: Path = target / "verified.json"
    if (
        result["status"] != "PASS"
        or not receipt.is_file()
        or not any("--no-index" in argv for argv in commands)
        or (target / "FAILED").exists()
    ):
        pytest.fail(reason="Edition creation/receipt failed.")
    before: bytes = receipt.read_bytes()
    commands.clear()
    verified: dict[str, provision.ManifestValue] = provision.provision(
        root=root,
        profile=profile,
        operation="verify",
    )
    if (
        verified["status"] != "PASS"
        or receipt.read_bytes() != before
        or any("--no-index" in argv for argv in commands)
    ):
        pytest.fail(
            reason="Verification unexpectedly reinstalled the edition.",
        )


def test_failed_apply_preserves_failure_marker(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep the exact failed new edition without pretending it is valid.

    Args:
        monkeypatch: Pytest scoped replacement fixture.
        tmp_path: Pytest private temporary directory.

    """
    root: Path = tmp_path.resolve() / "cache"
    manifest: provision.Manifest = cache(root=root)
    home: Path = tmp_path.resolve() / "home"
    home.mkdir()
    patch_guest(monkeypatch=monkeypatch, home=home)

    def rejected(*, root: Path, item: provision.Artifact) -> None:
        """Represent a real installation-boundary failure.

        Args:
            item: Synthetic item under test.
            root: Explicit fixture root directory.

        Raises:
            ProvisionError: If the synthetic provisioning step is rejected.

        """
        if not root.is_dir() or item.kind != "wheels":
            pytest.fail(reason="Unexpected installation context.")
        msg: str = "fixture wheel install refused"
        raise provision.ProvisionError(msg)

    monkeypatch.setattr(
        target=provision,
        name="install_wheels",
        value=rejected,
    )
    with pytest.raises(
        expected_exception=provision.ProvisionError,
        match="refused",
    ):
        provision.provision(root=root, profile=PROFILE, operation="apply")
    target: Path = home / ".lorybird-toolchains" / manifest.digest
    if (
        not (target / "FAILED").is_file()
        or (target / "verified.json").exists()
    ):
        pytest.fail(reason="Failed edition was marked successful.")
    with pytest.raises(
        expected_exception=provision.ProvisionError,
        match="Incomplete",
    ):
        provision.provision(root=root, profile=PROFILE, operation="verify")


def test_browser_receipt_checks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise revision and signature-pin comparison on fixture data.

    Args:
        monkeypatch: Pytest scoped replacement fixture.
        tmp_path: Pytest private temporary directory.

    """
    root: Path = tmp_path / "edition"
    (root / "browsers/chromium-123").mkdir(parents=True)
    chrome: Path = tmp_path / "Chrome.app"
    (chrome / "Contents").mkdir(parents=True)
    with (chrome / "Contents/Info.plist").open(mode="wb") as stream:
        dump_plist(value={"CFBundleShortVersionString": "130.0"}, fp=stream)
    patch_guest(monkeypatch=monkeypatch, home=tmp_path)
    versions: dict[str, str] = {
        "chromium_revision": "123",
        "chrome_team_id": "FIXTURE",
    }
    actual: dict[str, str] = provision.browser_versions(
        root=root,
        versions=versions,
        chrome=chrome,
    )
    if actual != {
        "playwright": "1.64.1",
        "chromium": "130.0.0.0",
        "chrome": "130.0",
    }:
        pytest.fail(reason="Browser measurements changed.")
    versions["chrome_team_id"] = "WRONG"
    with pytest.raises(
        expected_exception=provision.ProvisionError,
        match="signature",
    ):
        provision.browser_versions(root=root, versions=versions, chrome=chrome)
    versions["chromium_revision"] = "missing"
    with pytest.raises(
        expected_exception=provision.ProvisionError,
        match="revision",
    ):
        provision.browser_versions(root=root, versions=versions, chrome=chrome)


def _record_close(fd: int, *, records: list[int]) -> None:
    """Record exact synthetic descriptor cleanup.

    Args:
        fd: Synthetic file descriptor being closed.
        records: Fixture cleanup ledger.

    """
    records.append(fd)


def test_fixed_command_spawn_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify exact argv, owned output and no-shell spawn parameters.

    Args:
        monkeypatch: Pytest scoped replacement fixture.

    """

    def approved() -> None:
        """Represent authorized guest check."""

    closed: list[int] = []

    def spawn(
        path: str,
        argv: tuple[str, ...],
        env: dict[str, str],
        *,
        file_actions: list[tuple[int, ...]],
        setpgroup: int,
    ) -> int:
        """Capture trusted child creation parameters, not spawn.

        Args:
            argv: Exact argument vector.
            env: Child environment mapping.
            file_actions: Declared synthetic child file actions.
            path: Explicit fixture file or executable path.
            setpgroup: Expected child process-group setting.

        Returns:
            Synthetic child process identifier.

        """
        if path != "/usr/bin/git" or argv != (path, "--version"):
            pytest.fail(reason="Unexpected command.")
        if env["PIP_CONFIG_FILE"] != "/dev/null" or setpgroup != 0:
            pytest.fail(reason="Unsafe command environment.")
        if not file_actions:
            pytest.fail(reason="Missing owned pipe file actions.")
        return CHILD

    def collect(*, child: int, reader: int) -> str:
        """Observe the child/output boundary in the fixture.

        Args:
            child: Synthetic child process identity.
            reader: Fixture read descriptor.

        Returns:
            Synthetic collected command output.

        """
        if child != CHILD or reader != READER:
            pytest.fail(reason="Wrong owned child/output.")
        return "git version fixture"

    monkeypatch.setattr(target=provision, name="require_guest", value=approved)
    monkeypatch.setattr(
        target=provision,
        name="pipe",
        value=lambda: (READER, WRITER),
    )
    monkeypatch.setattr(
        target=provision,
        name="close",
        value=partial(_record_close, records=closed),
    )
    monkeypatch.setattr(target=provision, name="posix_spawn", value=spawn)
    monkeypatch.setattr(target=provision, name="collect", value=collect)
    if (
        provision.command(argv=("/usr/bin/git", "--version"))
        != "git version fixture"
    ):
        pytest.fail(reason="Command output contract changed.")
    if closed != [WRITER]:
        pytest.fail(reason="Parent writer descriptor was not closed.")


def test_collect_success_and_cleanup(monkeypatch: pytest.MonkeyPatch) -> None:
    """Read genuine bounded output logic using deterministic OS fixtures.

    Args:
        monkeypatch: Pytest scoped replacement fixture.

    """
    chunks: list[bytes] = [b"first\n", b"second", b""]
    closed: list[int] = []
    killed: list[tuple[int, int]] = []
    read_requests: list[tuple[int, int]] = []
    select_requests: list[tuple[list[int], list[int], list[int], float]] = []
    wait_requests: list[tuple[int, int, int]] = []
    final_waits: list[tuple[int, int]] = []

    def read(fd: int, size: int) -> bytes:
        """Return the next synthetic pipe bytes.

        Args:
            fd: Synthetic file descriptor.
            size: Maximum fixture read size.

        Returns:
            Synthetic readable bytes.

        """
        read_requests.append((fd, size))
        return chunks.pop(0)

    def select_fixture(
        readers: list[int],
        writers: list[int],
        errors: list[int],
        timeout: float,
    ) -> tuple[list[int], list[int], list[int]]:
        """Report synthetic readiness without actual polling.

        Args:
            errors: Fixture exceptional descriptor list.
            readers: Fixture readable descriptor list.
            timeout: Bounded timeout.
            writers: Fixture writable descriptor list.

        Returns:
            Synthetic readable, writable and exceptional descriptor lists.

        """
        select_requests.append((readers, writers, errors, timeout))
        return readers, [], []

    def waitid_fixture(kind: int, child: int, flags: int) -> SimpleNamespace:
        """Observe unreaped child identity.

        Args:
            child: Synthetic child process identity.
            flags: Fixture process or descriptor flags.
            kind: Expected fixture operation kind.

        Returns:
            Synthetic child wait information.

        """
        wait_requests.append((kind, child, flags))
        return SimpleNamespace(si_pid=child)

    def kill(child: int, sig: int) -> None:
        """Record precise unreaped process group cleanup.

        Args:
            child: Synthetic child process identity.
            sig: Expected synthetic signal.

        """
        killed.append((child, sig))

    def waitpid(child: int, flags: int) -> tuple[int, int]:
        """Return synthetic successful child status.

        Args:
            child: Synthetic child process identity.
            flags: Fixture process or descriptor flags.

        Returns:
            Synthetic child identity and wait status.

        """
        final_waits.append((child, flags))
        return child, 0

    def blocking(fd: int, flag: Literal[False]) -> None:
        """Observe the synthetic descriptor mode switch.

        Args:
            fd: Synthetic file descriptor.
            flag: Explicit option to exercise.

        """
        if (fd, flag) != (READER, False):
            pytest.fail(reason="Unexpected descriptor mode.")

    monkeypatch.setattr(target=provision, name="set_blocking", value=blocking)
    monkeypatch.setattr(target=provision, name="read", value=read)
    monkeypatch.setattr(target=provision, name="select", value=select_fixture)
    monkeypatch.setattr(target=provision, name="waitid", value=waitid_fixture)
    monkeypatch.setattr(target=provision, name="killpg", value=kill)
    monkeypatch.setattr(target=provision, name="waitpid", value=waitpid)
    monkeypatch.setattr(
        target=provision,
        name="close",
        value=partial(_record_close, records=closed),
    )
    if provision.collect(child=CHILD, reader=READER) != "first\nsecond":
        pytest.fail(reason="Bounded output was altered.")
    if (
        closed != [READER]
        or killed != [(CHILD, int(SIGKILL))]
        or not read_requests
        or not select_requests
        or not wait_requests
        or final_waits != [(CHILD, 0)]
    ):
        pytest.fail(
            reason="Owned process group or descriptor was not cleaned.",
        )
