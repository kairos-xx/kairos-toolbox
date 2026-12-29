# Copyright (c) 2026
"""Offline-only Lorybird guest profile provisioner; run inside the guest."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from hashlib import file_digest, sha256
from json import dumps, loads
from os import (
    O_NOFOLLOW,
    O_RDONLY,
    P_PID,
    POSIX_SPAWN_CLOSE,
    POSIX_SPAWN_DUP2,
    POSIX_SPAWN_OPEN,
    WEXITED,
    WNOHANG,
    WNOWAIT,
    X_OK,
    access,
    close,
    fdopen,
    fstat,
    getuid,
    killpg,
    pipe,
    posix_spawn,
    read,
    set_blocking,
    stat_result,
    waitid,
    waitid_result,
    waitpid,
    waitstatus_to_exitcode,
)
from os import open as os_open
from pathlib import Path, PurePosixPath
from platform import mac_ver, machine, system
from plistlib import load as load_plist
from re import fullmatch
from select import select
from shutil import disk_usage
from signal import SIGKILL
from socket import create_connection
from stat import S_IMODE, S_ISREG
from sys import stdout, version_info
from tarfile import TarError, TarInfo
from tarfile import open as tar_open
from time import monotonic, sleep
from typing import Final, cast, final
from urllib.parse import ParseResult, urlparse

type ManifestValue = (
    str
    | int
    | float
    | bool
    | bytes
    | datetime
    | Sequence[ManifestValue]
    | Mapping[str, ManifestValue]
    | None
)


@final
class Constants:
    """Trusted command, archive and local storage limits.

    Attributes:
        chrome: Canonical installed Chrome path.
        chunk: Maximum child output read chunk.
        command_timeout: Maximum child operation duration in seconds.
        guest_probe: Fixed guest identity probe argument vector.
        lock_pattern: Required offline dependency lock syntax.
        max_expanded: Maximum allowed expanded artifact bytes.
        max_files: Maximum tar member count.
        max_lock: Maximum dependency lock bytes.
        max_manifest: Maximum manifest bytes.
        max_output: Maximum collected child output bytes.
        min_macos: Minimum supported guest macOS major version.
        mode_forbidden: Prohibited executable permission bits.
        mode_private: Required private edition directory permissions.
        profiles: Exact artifact categories by profile.
        python: Canonical guest Python executable.
        python_version: Required Python major and minor version.
        reserve: Minimum reserved disk space in bytes.
        smoke: Fixed browser acceptance smoke-check script.
        ssh_port: Expected guest local SSH banner port.
        version_keys: Required manifest version keys by profile.
        version_token_count: Minimum token count in version output.

    """

    profiles: Final[dict[str, frozenset[str]]] = {
        "minimal": frozenset({"wheels"}),
        "dev": frozenset({"wheels", "node"}),
        "browser": frozenset({"wheels", "node", "browsers"}),
    }
    version_keys: Final[dict[str, frozenset[str]]] = {
        "minimal": frozenset({"python", "uv"}),
        "dev": frozenset({"python", "uv", "node", "npm"}),
        "browser": frozenset(
            {
                "python",
                "uv",
                "node",
                "npm",
                "playwright",
                "chrome",
                "chrome_team_id",
                "chromium_revision",
            },
        ),
    }
    python_version: Final[tuple[int, int]] = (3, 13)
    min_macos: Final[int] = 14
    max_files: Final[int] = 200_000
    version_token_count: Final[int] = 2
    max_manifest: Final[int] = 64_000
    max_lock: Final[int] = 256_000
    max_expanded: Final[int] = 100 * 1024**3
    reserve: Final[int] = 10 * 1024**3
    max_output: Final[int] = 65_536
    command_timeout: Final[int] = 90
    guest_probe: Final[tuple[str, ...]] = (
        "/usr/sbin/sysctl",
        "-n",
        "hw.model",
    )
    chunk: Final[int] = 8192
    mode_private: Final[int] = 0o700
    mode_forbidden: Final[int] = 0o6000
    ssh_port: Final[int] = 22
    chrome: Final[Path] = Path("/Applications/Google Chrome.app")
    python: Final[Path] = Path(
        "/Library/Frameworks/Python.framework/Versions/3.13/bin/python3.13",
    )
    lock_pattern: Final[str] = (
        r"[A-Za-z0-9][A-Za-z0-9_.-]*==[A-Za-z0-9][A-Za-z0-9.+!_-]*"
        r"( --hash=sha256:[0-9a-f]{64})+"
    )
    smoke: Final[str] = (
        "from playwright.sync_api import sync_playwright; "
        "p=sync_playwright().start(); "
        "b=p.chromium.launch(headless=True,args=["
        "'--disable-background-networking','--disable-component-update',"
        "'--no-default-browser-check']); "
        "page=b.new_page(); page.set_content('<title>Lorybird</title>'); "
        "assert page.title()=='Lorybird'; print(b.version); "
        "b.close(); p.stop()"
    )


class ProvisionError(ValueError):
    """Report a refused or failed guest-local provisioning operation."""


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Artifact:
    """An owner-pinned local archive and its exact expansion bound.

    Attributes:
        digest: Exact SHA-256 identity.
        expansion: Expected expanded byte count.
        kind: Approved artifact category.
        path: Canonical local archive path.
        size: Expected archive byte count.

    """

    kind: str
    path: Path
    digest: str
    size: int
    expansion: int


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Manifest:
    """Validated profile, version pins, and immutable archive descriptors.

    Attributes:
        artifacts: Verified artifact descriptors.
        digest: Exact SHA-256 identity.
        expansion: Expected expanded byte count.
        profile: Exact guest profile name.
        versions: Approved version pins by component.

    """

    profile: str
    digest: str
    versions: dict[str, str]
    artifacts: dict[str, Artifact]
    expansion: int


@final
class Options(Namespace):
    """Typed command line destination.

    Attributes:
        cache: Selected canonical offline cache.
        operation: Selected plan, apply or verify operation.
        profile: Exact guest profile name.

    """

    operation: str
    profile: str
    cache: Path


def require(*, condition: bool, message: str) -> None:
    """Reject an invalid boundary without changing guest state.

    Args:
        condition: Validated predicate.
        message: Actionable failure description.

    Raises:
        ProvisionError: If the predicate is false.

    """
    if not condition:
        raise ProvisionError(message)


def checked_mapping(*, value: ManifestValue) -> dict[str, ManifestValue]:
    """Narrow an untrusted JSON object after validating its key types.

    Args:
        value: Decoded JSON value.

    Returns:
        String-keyed object, without assuming its member types.

    Raises:
        ProvisionError: If the value is not a JSON object.

    """
    if not isinstance(value, dict) or not all(
        isinstance(key, str)
        for key in cast(typ="dict[ManifestValue, ManifestValue]", val=value)
    ):
        msg: str = "Expected a string-keyed JSON object."
        raise ProvisionError(msg)
    return value


def unique_object(
    *, pairs: list[tuple[str, ManifestValue]],
) -> dict[str, ManifestValue]:
    """Decode JSON objects without ambiguous duplicate keys.

    Args:
        pairs: Ordered decoded JSON members.

    Returns:
        Exact unique member mapping.

    """
    result: dict[str, ManifestValue] = {}
    for key, value in pairs:
        require(condition=key not in result, message="Duplicate JSON key.")
        result[key] = value
    return result


def checked_string(*, value: ManifestValue, field: str) -> str:
    """Require one nonempty manifest string.

    Args:
        value: Untrusted JSON field.
        field: Field name for error reporting.

    Returns:
        Validated string.

    Raises:
        ProvisionError: If the field is absent or not a string.

    """
    if not isinstance(value, str) or not value.strip():
        msg: str = f"Invalid manifest field: {field}."
        raise ProvisionError(msg)
    return value


def checked_size(*, value: ManifestValue, field: str) -> int:
    """Require a positive integer, explicitly excluding booleans.

    Args:
        value: Untrusted manifest byte count.
        field: Manifest field name.

    Returns:
        Positive integer.

    Raises:
        ProvisionError: If the value is invalid.

    """
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        msg: str = f"Invalid manifest byte count: {field}."
        raise ProvisionError(msg)
    return value


def sha(*, path: Path) -> str:
    """Hash a regular local artifact through a no-follow descriptor.

    Args:
        path: Exact local artifact.

    Returns:
        Lowercase SHA256 digest.

    """
    fd: int = os_open(path=path, flags=O_RDONLY | O_NOFOLLOW)
    with fdopen(fd=fd, mode="rb") as stream:
        require(
            condition=S_ISREG(fstat(fd=stream.fileno()).st_mode),
            message="Artifact is not a regular file.",
        )
        return file_digest(stream, "sha256").hexdigest()


def exact_file(*, root: Path, name: str) -> Path:
    """Accept only a canonical regular file directly below the cache.

    Args:
        root: Selected cache directory.
        name: Simple exact artifact name.

    Returns:
        Validated file path.

    """
    require(
        condition=bool(
            fullmatch(pattern=r"[A-Za-z0-9._-]{1,160}", string=name),
        )
        and name not in {".", ".."},
        message="Invalid artifact name.",
    )
    value: Path = root / name
    require(
        condition=value.resolve() == value and S_ISREG(value.lstat().st_mode),
        message="Artifact is not a canonical regular file.",
    )
    return value


def artifact(*, root: Path, row: dict[str, ManifestValue]) -> Artifact:
    """Validate an owner's exact archive, source and licence assertion.

    Args:
        root: Selected local cache.
        row: Structurally checked manifest entry.

    Returns:
        Verified archive descriptor.

    """
    require(
        condition=row.keys()
        == {
            "kind",
            "file",
            "source",
            "sha256",
            "bytes",
            "expanded_bytes",
            "license",
            "license_reviewed",
        },
        message="Unknown or missing artifact fields.",
    )
    kind: str = checked_string(value=row.get("kind"), field="kind")
    origin: ParseResult = urlparse(
        url=checked_string(value=row.get("source"), field="source"),
    )
    require(
        condition=origin.scheme == "https"
        and bool(origin.hostname)
        and origin.username is None
        and origin.password is None,
        message="Require a canonical HTTPS origin in provenance.",
    )
    checked_string(value=row.get("license"), field="license")
    require(
        condition=row.get("license_reviewed") is True,
        message="Retain a reviewed license record for every artifact.",
    )
    path: Path = exact_file(
        root=root,
        name=checked_string(value=row.get("file"), field="file"),
    )
    size: int = checked_size(value=row.get("bytes"), field="bytes")
    expansion: int = checked_size(
        value=row.get("expanded_bytes"),
        field="expanded_bytes",
    )
    digest: str = checked_string(value=row.get("sha256"), field="sha256")
    require(
        condition=expansion <= Constants.max_expanded
        and size <= Constants.max_expanded
        and size == path.stat().st_size
        and bool(fullmatch(pattern=r"[0-9a-f]{64}", string=digest))
        and sha(path=path) == digest,
        message="Artifact size/hash missing or mismatched.",
    )
    return Artifact(
        kind=kind,
        path=path,
        digest=digest,
        size=size,
        expansion=expansion,
    )


def load(*, root: Path, profile: str) -> Manifest:
    """Bind the owner-approved manifest, exact artifact bytes and target.

    Args:
        root: Canonical offline cache.
        profile: Exact requested profile.

    Returns:
        Complete validated manifest.

    Raises:
        ProvisionError: If schema, profile, pins, or artifacts are invalid.

    """
    require(
        condition=profile in Constants.profiles,
        message="Unsupported provisioning profile.",
    )
    path: Path = exact_file(root=root, name="manifest.json")
    require(
        condition=path.stat().st_size <= Constants.max_manifest,
        message="Manifest too large.",
    )
    with fdopen(
        fd=os_open(path=path, flags=O_RDONLY | O_NOFOLLOW), mode="rb",
    ) as stream:
        raw: bytes = stream.read(Constants.max_manifest + 1)
    require(
        condition=len(raw) <= Constants.max_manifest,
        message="Manifest too large.",
    )
    decoded: ManifestValue = loads(
        s=raw,
        object_pairs_hook=lambda pairs: unique_object(pairs=pairs),
    )
    manifest: dict[str, ManifestValue] = checked_mapping(value=decoded)
    require(
        condition=manifest.keys()
        == {
            "schema",
            "target",
            "profile",
            "versions",
            "artifacts",
        }
        and manifest.get("schema") == "lorybird-provision/v1"
        and manifest.get("target") == "macos-arm64"
        and manifest.get("profile") == profile,
        message="Wrong manifest schema, platform or profile.",
    )
    records: ManifestValue = manifest.get("artifacts")
    if not isinstance(records, list):
        msg: str = "Expected an artifact array."
        raise ProvisionError(msg)
    artifacts: dict[str, Artifact] = {}
    for value in records:
        item: Artifact = artifact(root=root, row=checked_mapping(value=value))
        require(
            condition=item.kind in Constants.profiles[profile]
            and item.kind not in artifacts,
            message="Unexpected or duplicate artifact kind.",
        )
        artifacts[item.kind] = item
    require(
        condition=artifacts.keys() == Constants.profiles[profile],
        message="Offline artifact set incomplete.",
    )
    raw_versions: dict[str, ManifestValue] = checked_mapping(
        value=manifest.get("versions"),
    )
    require(
        condition=raw_versions.keys() == Constants.version_keys[profile],
        message="Unknown or missing version pins.",
    )
    versions: dict[str, str] = {
        key: checked_string(value=raw_versions.get(key), field=key)
        for key in Constants.version_keys[profile]
    }
    return Manifest(
        profile=profile,
        digest=sha256(data=raw).hexdigest(),
        versions=versions,
        artifacts=artifacts,
        expansion=sum(item.expansion for item in artifacts.values()),
    )


def validate_members(
    *,
    members: list[TarInfo],
    limit: int,
) -> None:
    """Reject dangerous tar members before any extraction.

    Args:
        members: Archive member metadata.
        limit: Approved maximum expansion bytes.

    """
    seen: set[PurePosixPath] = set()
    links: set[PurePosixPath] = set()
    size: int = 0
    for member in members:
        path: PurePosixPath = PurePosixPath(member.name)
        require(
            condition=not path.is_absolute()
            and ".." not in path.parts
            and path not in seen
            and (member.isfile() or member.isdir() or member.issym())
            and not (member.mode & Constants.mode_forbidden)
            and member.size >= 0,
            message="Unsafe or duplicate archive member.",
        )
        seen.add(path)
        size += member.size
        require(
            condition=size <= limit,
            message="Archive exceeds approved expansion budget.",
        )
        if member.issym():
            links.add(path)
    require(
        condition=all(
            not any(parent in links for parent in path.parents)
            for path in seen
        ),
        message="Archive member traverses a symbolic link.",
    )


def expand(*, item: Artifact, destination: Path) -> None:
    """Extract verified tar bytes on one descriptor with a data filter.

    Args:
        item: Hash-pinned archive descriptor.
        destination: New private output directory.

    """
    destination.mkdir(mode=Constants.mode_private)
    fd: int = os_open(path=item.path, flags=O_RDONLY | O_NOFOLLOW)
    with fdopen(fd=fd, mode="rb") as stream:
        before: stat_result = fstat(fd=stream.fileno())
        require(
            condition=S_ISREG(before.st_mode)
            and before.st_size == item.size
            and file_digest(stream, "sha256").hexdigest() == item.digest,
            message="Archive changed before extraction.",
        )
        stream.seek(0)
        with tar_open(fileobj=stream, mode="r:*") as archive:
            members: list[TarInfo] = []
            for member in archive:
                require(
                    condition=len(members) < Constants.max_files,
                    message="Archive member count exceeds bound.",
                )
                members.append(member)
            validate_members(members=members, limit=item.expansion)
            archive.extractall(
                path=destination, members=members, filter="data",
            )
        stream.seek(0)
        require(
            condition=fstat(fd=stream.fileno()).st_mtime_ns
            == before.st_mtime_ns
            and file_digest(stream, "sha256").hexdigest() == item.digest,
            message="Archive changed during extraction.",
        )


def allowed_command(
    *,
    argv: tuple[str, ...],
    root: Path | None,
) -> bool:
    """Accept only the trusted fixed tool invocations used by the recipe.

    Args:
        argv: Exact executable and arguments.
        root: Selected private edition, if required.

    Returns:
        Whether argv matches a fixed recipe operation.

    """
    chrome: str = "/Applications/Google Chrome.app"
    system_argv: set[tuple[str, ...]] = {
        ("/usr/sbin/sysctl", "-n", "hw.model"),
        ("/usr/bin/xcode-select", "-p"),
        ("/usr/bin/git", "--version"),
        ("/usr/bin/ssh", "-V"),
        ("/usr/bin/codesign", "--verify", "--deep", "--strict", chrome),
        ("/usr/bin/codesign", "-dv", "--verbose=4", chrome),
    }
    if root is None:
        return argv in system_argv
    python: str = str(object=root / "venv/bin/python")
    node: str = str(object=root / "node/bin/node")
    return argv in {
        (
            str(object=Constants.python),
            "-m",
            "venv",
            str(object=root / "venv"),
        ),
        (python, "--version"),
        (str(object=root / "venv/bin/uv"), "--version"),
        (node, "--version"),
        (
            node,
            str(object=root / "node/lib/node_modules/npm/bin/npm-cli.js"),
            "--version",
        ),
        (
            python,
            "-c",
            (
                "from importlib.metadata import version;"
                "print(version('playwright'))"
            ),
        ),
        (python, "-c", Constants.smoke),
        (
            python,
            "-m",
            "pip",
            "--isolated",
            "install",
            "--no-index",
            "--only-binary=:all:",
            "--no-deps",
            "--require-hashes",
            "--find-links",
            str(object=root / "wheels"),
            "-r",
            str(object=root / "wheels/requirements.lock"),
        ),
        (python, "-m", "pip", "--isolated", "check"),
    }


def command(
    *,
    argv: tuple[str, ...],
    root: Path | None = None,
    browsers: Path | None = None,
) -> str:
    """Run fixed scoped guest-local executable without shell expansion.

    Args:
        argv: Exact internal command and literal arguments.
        root: Edition root for the three allowed installed executables.
        browsers: Optional exact browser cache path inside the edition.

    Returns:
        Bounded combined textual child output.

    """
    require(
        condition=allowed_command(argv=argv, root=root)
        and all("\0" not in value for value in argv),
        message="Guest executable or arguments are not permitted.",
    )
    if argv != Constants.guest_probe:
        require_guest()
    if root is not None:
        require(
            condition=root.parent
            == Path.home().resolve() / ".lorybird-toolchains"
            and bool(fullmatch(pattern=r"[0-9a-f]{64}", string=root.name))
            and root.resolve() == root
            and root.is_dir()
            and root.stat().st_uid == getuid()
            and S_IMODE(root.stat().st_mode) == Constants.mode_private,
            message="Guest executable root escapes the approved edition.",
        )
    env: dict[str, str] = {
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        "HOME": str(object=Path.home()),
        "PYTHONNOUSERSITE": "1",
        "PIP_CONFIG_FILE": "/dev/null",
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
    }
    if browsers is not None:
        require(
            condition=root is not None and browsers == root / "browsers",
            message="Browser cache escapes edition.",
        )
        env["PLAYWRIGHT_BROWSERS_PATH"] = str(object=browsers)
    reader, writer = pipe()
    try:
        child: int = posix_spawn(
            argv[0],
            argv,
            env,
            file_actions=[
                (POSIX_SPAWN_OPEN, 0, "/dev/null", O_RDONLY, 0),
                (POSIX_SPAWN_CLOSE, reader),
                (POSIX_SPAWN_DUP2, writer, 1),
                (POSIX_SPAWN_DUP2, writer, 2),
                (POSIX_SPAWN_CLOSE, writer),
            ],
            setpgroup=0,
        )
    except BaseException:
        close(fd=reader)
        raise
    finally:
        close(fd=writer)
    return collect(child=child, reader=reader)


def terminate_child(*, child: int) -> int:
    """Terminate the still-owned process group before reaping its leader.

    Args:
        child: Unreaped group leader created by this command runner.

    Returns:
        Child wait status.

    """
    with suppress(ProcessLookupError):
        killpg(child, SIGKILL)
    return waitpid(child, 0)[1]


def collect(*, child: int, reader: int) -> str:
    """Collect bounded output and reap the exact child, cancelling on failure.

    Args:
        child: Spawned process group leader.
        reader: Owned output descriptor.

    Returns:
        Combined UTF-8 output on a successful exit.

    """
    data: bytearray = bytearray()
    deadline: float = monotonic() + Constants.command_timeout
    reaped: bool = False
    try:
        set_blocking(reader, False)
        while monotonic() < deadline:
            ready, _, _ = select([reader], [], [], 0.1)
            if ready:
                chunk: bytes = read(reader, Constants.chunk)
                if chunk:
                    data.extend(chunk)
                    require(
                        condition=len(data) <= Constants.max_output,
                        message="Guest command output exceeds bound.",
                    )
                else:
                    observed: waitid_result | None = waitid(
                        P_PID,
                        child,
                        WEXITED | WNOHANG | WNOWAIT,
                    )
                    if observed is not None and observed.si_pid == child:
                        status: int = terminate_child(child=child)
                        reaped = True
                        require(
                            condition=waitstatus_to_exitcode(status=status)
                            == 0,
                            message="Guest-local command failed.",
                        )
                        return data.decode(errors="replace").strip()
                    sleep(0.05)
        require(condition=False, message="Guest command timed out.")
    finally:
        close(fd=reader)
        if not reaped:
            terminate_child(child=child)
    return ""


def require_guest() -> None:
    """Refuse physical hosts and unsupported operating systems."""
    require(
        condition=system() == "Darwin"
        and machine() == "arm64"
        and version_info[:2] == Constants.python_version,
        message="Requires Apple Silicon macOS guest with Python 3.13.",
    )
    require(
        condition=command(
            argv=("/usr/sbin/sysctl", "-n", "hw.model"),
        ).startswith("VirtualMac"),
        message="This utility refuses to provision a non-VirtualMac host.",
    )
    require(
        condition=int(mac_ver()[0].split(sep=".")[0]) >= Constants.min_macos,
        message="Requires macOS 14+ guest.",
    )


def base_versions(*, root: Path) -> dict[str, str]:
    """Measure basic guest tools and SSH listener readiness.

    Args:
        root: Edition containing the installed Python and uv.

    Returns:
        Actual tool and listener observations.

    """
    uv: list[str] = command(
        argv=(str(object=root / "venv/bin/uv"), "--version"),
        root=root,
    ).split()
    require(
        condition=len(uv) >= Constants.version_token_count and uv[0] == "uv",
        message="Guest uv version response is malformed.",
    )
    actual: dict[str, str] = {
        "python": command(
            argv=(str(object=root / "venv/bin/python"), "--version"),
            root=root,
        ).removeprefix("Python "),
        "uv": uv[1],
    }
    command(argv=("/usr/bin/xcode-select", "-p"))
    actual["git"] = command(argv=("/usr/bin/git", "--version"))
    actual["ssh"] = command(argv=("/usr/bin/ssh", "-V"))
    require(
        condition=access(path="/usr/bin/sftp", mode=X_OK),
        message="Guest SFTP client missing.",
    )
    with create_connection(
        address=("127.0.0.1", Constants.ssh_port),
        timeout=1,
    ) as peer:
        peer.settimeout(1)
        require(
            condition=peer.recv(128).startswith(b"SSH-"),
            message="Guest Remote Login SSH banner unavailable.",
        )
    actual["remote_login"] = "SSH banner verified; authentication not tested"
    return actual


def node_versions(*, root: Path) -> dict[str, str]:
    """Measure isolated Node and its bundled npm.

    Args:
        root: Edition containing the Node archive.

    Returns:
        Actual Node and npm versions.

    """
    node: str = str(object=root / "node/bin/node")
    return {
        "node": command(argv=(node, "--version"), root=root).removeprefix("v"),
        "npm": command(
            argv=(
                node,
                str(object=root / "node/lib/node_modules/npm/bin/npm-cli.js"),
                "--version",
            ),
            root=root,
        ),
    }


def browser_versions(
    *,
    root: Path,
    versions: dict[str, str],
    chrome: Path = Constants.chrome,
) -> dict[str, str]:
    """Verify exact Playwright browser cache and signed installed Chrome.

    Args:
        root: Edition containing the browser cache and Python.
        versions: Owner-approved exact browser pins.
        chrome: Installed Chrome path, defaulting to the guest system app.

    Returns:
        Actual package, browser and Chrome version observations.

    """
    python: str = str(object=root / "venv/bin/python")
    browsers: Path = root / "browsers"
    revision: str = versions["chromium_revision"]
    require(
        condition=bool(fullmatch(pattern=r"[0-9]+", string=revision))
        and any(
            (browsers / f"{prefix}-{revision}").is_dir()
            for prefix in ("chromium", "chromium_headless_shell")
        ),
        message="Pinned Chromium revision missing.",
    )
    actual: dict[str, str] = {
        "playwright": command(
            argv=(
                python,
                "-c",
                (
                    "from importlib.metadata import version;"
                    "print(version('playwright'))"
                ),
            ),
            root=root,
            browsers=browsers,
        ),
        "chromium": command(
            argv=(python, "-c", Constants.smoke),
            root=root,
            browsers=browsers,
        ),
    }
    command(
        argv=(
            "/usr/bin/codesign",
            "--verify",
            "--deep",
            "--strict",
            str(object=chrome),
        ),
    )
    details: str = command(
        argv=("/usr/bin/codesign", "-dv", "--verbose=4", str(object=chrome)),
    )
    team: str = versions["chrome_team_id"]
    require(
        condition=f"TeamIdentifier={team}" in details.splitlines(),
        message="Chrome signature team does not match approved pin.",
    )
    with (chrome / "Contents/Info.plist").open(mode="rb") as stream:
        decoded: ManifestValue = load_plist(fp=stream)
    actual["chrome"] = checked_string(
        value=checked_mapping(value=decoded).get("CFBundleShortVersionString"),
        field="Chrome version",
    )
    return actual


def verify(*, root: Path, manifest: Manifest) -> dict[str, str]:
    """Run real version and browser checks, comparing exact pinned values.

    Args:
        root: Edition to inspect.
        manifest: Validated exact profile and version pins.

    Returns:
        Actual observations for this edition.

    """
    actual: dict[str, str] = base_versions(root=root)
    if manifest.profile != "minimal":
        actual.update(node_versions(root=root))
    if manifest.profile == "browser":
        actual.update(browser_versions(root=root, versions=manifest.versions))
    for key in ("python", "uv", "node", "npm", "playwright", "chrome"):
        require(
            condition=key not in actual
            or actual[key] == manifest.versions[key],
            message=f"{key} version differs from manifest.",
        )
    return actual


def validate_lock(*, path: Path) -> None:
    """Reject unpinned, non-wheel, network and oversized requirement locks.

    Args:
        path: Exact local requirement file.

    """
    with fdopen(
        fd=os_open(path=path, flags=O_RDONLY | O_NOFOLLOW), mode="rb",
    ) as stream:
        raw: bytes = stream.read(Constants.max_lock + 1)
    require(
        condition=len(raw) <= Constants.max_lock,
        message="Wheel lock exceeds approved size.",
    )
    lines: list[str] = [
        line for line in raw.decode().splitlines() if line.strip()
    ]
    require(
        condition=bool(lines)
        and all(
            fullmatch(pattern=Constants.lock_pattern, string=line)
            for line in lines
        ),
        message="Offline lock requires exact wheel pins with SHA256.",
    )


def install_wheels(*, root: Path, item: Artifact) -> None:
    """Install local wheels without indexes, dependency fetches or shell.

    Args:
        root: New edition directory.
        item: Verified wheel archive.

    """
    wheels: Path = root / "wheels"
    expand(item=item, destination=wheels)
    lock: Path = exact_file(root=wheels, name="requirements.lock")
    validate_lock(path=lock)
    command(
        argv=(
            str(object=Constants.python),
            "-m",
            "venv",
            str(object=root / "venv"),
        ),
        root=root,
    )
    python: str = str(object=root / "venv/bin/python")
    command(
        argv=(
            python,
            "-m",
            "pip",
            "--isolated",
            "install",
            "--no-index",
            "--only-binary=:all:",
            "--no-deps",
            "--require-hashes",
            "--find-links",
            str(object=wheels),
            "-r",
            str(object=lock),
        ),
        root=root,
    )
    command(argv=(python, "-m", "pip", "--isolated", "check"), root=root)


def install_node(*, root: Path, item: Artifact) -> None:
    """Extract one canonical vendor Node directory without overlaying files.

    Args:
        root: New edition directory.
        item: Verified Node archive.

    """
    unpacked: Path = root / "node-payload"
    expand(item=item, destination=unpacked)
    children: list[Path] = list(unpacked.iterdir())
    require(
        condition=len(children) == 1
        and children[0].is_dir()
        and not children[0].is_symlink(),
        message="Expected one official Node distribution directory.",
    )
    children[0].rename(target=root / "node")


def apply(*, root: Path, manifest: Manifest) -> None:
    """Create one edition; retain failed new editions for inspection.

    Args:
        root: New edition directory.
        manifest: Exact validated manifest.

    """
    require(
        condition=disk_usage(path=root.parent).free
        >= manifest.expansion + Constants.reserve,
        message="Insufficient guest disk for expansion and reserve.",
    )
    root.mkdir(mode=Constants.mode_private)
    succeeded: bool = False
    try:
        install_wheels(root=root, item=manifest.artifacts["wheels"])
        if "node" in manifest.artifacts:
            install_node(root=root, item=manifest.artifacts["node"])
        if "browsers" in manifest.artifacts:
            expand(
                item=manifest.artifacts["browsers"],
                destination=root / "browsers",
            )
        observed: dict[str, str] = verify(root=root, manifest=manifest)
        with (root / "verified.json").open(
            mode="x", encoding="utf-8",
        ) as output:
            output.write(
                dumps(
                    obj={
                        "manifest_sha256": manifest.digest,
                        "profile": manifest.profile,
                        "observed": observed,
                    },
                    sort_keys=True,
                ),
            )
        succeeded = True
    finally:
        if not succeeded:
            (root / "FAILED").touch(exist_ok=True)


def provision(
    *,
    root: Path,
    profile: str,
    operation: str,
) -> dict[str, ManifestValue]:
    """Plan, apply or verify a guest-local immutable profile edition.

    Args:
        root: Selected canonical offline cache.
        profile: Exact provisioning profile.
        operation: Plan, apply or verify.

    Returns:
        Structured actual plan or verified observations.

    """
    require_guest()
    require(
        condition=operation in {"plan", "apply", "verify"}
        and root.resolve() == root
        and root.is_dir(),
        message="Canonical offline cache and known operation required.",
    )
    manifest: Manifest = load(root=root, profile=profile)
    store: Path = Path.home().resolve() / ".lorybird-toolchains"
    target: Path = store / manifest.digest
    if operation == "plan":
        return {
            "status": "PLAN",
            "profile": profile,
            "manifest_sha256": manifest.digest,
            "staged_expansion_bytes": manifest.expansion,
            "reserve_bytes": Constants.reserve,
            "destination": str(object=target),
            "installed": target.resolve() == target
            and (target / "verified.json").is_file()
            and not (target / "FAILED").exists(),
            "verification_required": True,
        }
    if not store.exists() and operation == "apply":
        store.mkdir(mode=Constants.mode_private)
    require(
        condition=store.resolve() == store
        and store.is_dir()
        and store.stat().st_uid == getuid()
        and S_IMODE(store.stat().st_mode) == Constants.mode_private,
        message="Invalid private guest edition store.",
    )
    if operation == "apply" and not target.exists():
        apply(root=target, manifest=manifest)
    require(
        condition=target.resolve() == target
        and target.is_dir()
        and target.stat().st_uid == getuid()
        and S_IMODE(target.stat().st_mode) == Constants.mode_private
        and (target / "verified.json").is_file()
        and not (target / "FAILED").exists(),
        message="Incomplete/failed edition; preserve for inspection.",
    )
    exact_file(root=target, name="verified.json")
    return {
        "status": "PASS",
        "profile": profile,
        "script_sha256": sha(path=Path(__file__).resolve()),
        "manifest_sha256": manifest.digest,
        "target": str(object=target),
        "observed": verify(root=target, manifest=manifest),
        "limitations": [
            "SSH credential authentication not tested",
            "Sanitize guest and rotate credentials before base snapshot",
        ],
    }


def main() -> int:
    """Run the local provisioner and print a bounded JSON result.

    Returns:
        Zero for a completed plan or verification; otherwise one.

    """
    parser: ArgumentParser = ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("plan", "apply", "verify"))
    parser.add_argument(
        "--profile",
        choices=tuple(Constants.profiles),
        default="dev",
    )
    parser.add_argument("--cache", type=Path, required=True)
    args: Options = Options()
    parser.parse_args(namespace=args)
    try:
        result: dict[str, ManifestValue] = provision(
            root=args.cache.absolute(),
            profile=args.profile,
            operation=args.operation,
        )
    except (OSError, ValueError, KeyError, TypeError, TarError) as error:
        stdout.write(
            dumps(obj={"status": "FAIL", "reason": str(object=error)}) + "\n",
        )
        return 1
    stdout.write(dumps(obj=result, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
