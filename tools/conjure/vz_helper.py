"""Build and drive the Virtualization.framework helper for arm64 macOS.

Apple Silicon macOS guests run only through Virtualization.framework, which
refuses callers that lack the ``com.apple.security.virtualization``
entitlement. Conjure ships a small Swift helper, compiles it on demand with
the host's ``swiftc``, signs it ad hoc with that entitlement, and talks to it
through one JSON object per line on standard output. The compiled binary is
cached by the hash of its source, so an unchanged helper is never rebuilt.
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from json import JSONDecodeError, loads
from pathlib import Path
from plistlib import dumps
from shutil import which
from subprocess import PIPE, STDOUT, CompletedProcess, Popen, run
from typing import TYPE_CHECKING, Final, final

from tools.conjure.qemu_images import ExportError, Json, jsonify

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import IO


@final
class Constants:
    """Fixed names and paths used when building the helper.

    Attributes:
        source: Swift source shipped beside this module.
        entitlement: Entitlement that unlocks Virtualization.framework.
        prefix: Prefix of the cached, hash-named helper binaries.
        digest_length: Source-hash characters kept in the binary name.

    """

    source: Final[Path] = Path(__file__).parent / "vz" / "conjure_vz.swift"
    entitlement: Final[str] = "com.apple.security.virtualization"
    prefix: Final[str] = "conjure-vz-"
    digest_length: Final[int] = 16


def compile_helper(
    *,
    directory: Path,
    source: Path = Constants.source,
) -> Path:
    """Return a signed helper binary, compiling it when the source changed.

    Args:
        directory: Cache directory that receives the binary.
        source: Swift source to compile.

    Returns:
        Path of the signed, executable helper.

    Raises:
        ExportError: When a required tool is missing or compiling or signing
            fails.

    """
    digest: str = sha256(data=source.read_bytes()).hexdigest()[
        : Constants.digest_length
    ]
    binary: Path = directory / f"{Constants.prefix}{digest}"
    if binary.is_file():
        return binary
    swiftc: str | None = which(cmd="swiftc")
    codesign: str | None = which(cmd="codesign")
    if swiftc is None or codesign is None:
        msg: str = (
            "Building the Apple Silicon guest helper needs swiftc and "
            "codesign; install the Xcode command line tools"
        )
        raise ExportError(msg)
    directory.mkdir(parents=True, exist_ok=True)
    entitlements: Path = directory / f"{Constants.prefix}{digest}.plist"
    entitlements.write_bytes(data=dumps(value={Constants.entitlement: True}))
    partial: Path = binary.with_suffix(suffix=".partial")
    build: CompletedProcess[str] = run(
        args=[swiftc, "-O", str(object=source), "-o", str(object=partial)],
        capture_output=True,
        text=True,
        check=False,
    )
    if build.returncode != 0:
        msg = f"Compiling the guest helper failed: {build.stderr.strip()}"
        raise ExportError(msg)
    signing: CompletedProcess[str] = run(
        args=[
            codesign,
            "--force",
            "--sign",
            "-",
            "--entitlements",
            str(object=entitlements),
            str(object=partial),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if signing.returncode != 0:
        partial.unlink(missing_ok=True)
        msg = f"Signing the guest helper failed: {signing.stderr.strip()}"
        raise ExportError(msg)
    _ = partial.replace(target=binary)
    return binary


def run_helper(
    *,
    binary: Path,
    arguments: tuple[str, ...],
    on_event: Callable[[dict[str, Json]], None] | None = None,
) -> dict[str, Json]:
    """Run one helper command and stream its JSON events.

    The helper reports one JSON object per line. The last event is returned;
    an ``error`` event, a non-zero exit status or a silent exit all fail.

    Args:
        binary: Signed helper executable.
        arguments: Command and options passed to the helper.
        on_event: Optional callback receiving every event in order.

    Returns:
        The final event the helper reported.

    Raises:
        ExportError: When the helper reports an error, exits non-zero, or
            exits without reporting anything.

    """
    last: dict[str, Json] = {}
    with Popen(
        args=[str(object=binary), *arguments],
        stdout=PIPE,
        stderr=STDOUT,
        text=True,
    ) as process:
        stream: IO[str] | None = process.stdout
        if stream is None:
            msg: str = "Guest helper produced no output stream"
            raise ExportError(msg)
        for line in stream:
            event: dict[str, Json] | None = _parse_event(line=line)
            if event is None:
                continue
            last = event
            if on_event is not None:
                on_event(event)
        status: int = process.wait()
    if last.get("event") == "error":
        msg = f"Guest helper failed: {last.get('message', 'unknown')}"
        raise ExportError(msg)
    if status != 0 or not last:
        msg = f"Guest helper exited with status {status} and no result"
        raise ExportError(msg)
    return last


def _parse_event(*, line: str) -> dict[str, Json] | None:
    """Decode one helper output line.

    Args:
        line: One line of helper output.

    Returns:
        The event object, or ``None`` for blank or non-event lines.

    """
    text: str = line.strip()
    if not text.startswith("{"):
        return None
    try:
        value: Json = jsonify(v=loads(s=text))
    except JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


@dataclass(frozen=True, slots=True, kw_only=True)
class RestoreImageInfo:
    """Describe a macOS restore image as the framework sees it.

    Attributes:
        build: Apple build number, such as ``25D2128``.
        version: macOS version, such as ``26.3.1``.
        min_cpus: Fewest virtual CPUs the image supports.
        min_memory: Least guest memory, in bytes, the image supports.

    """

    build: str
    version: str
    min_cpus: int
    min_memory: int


def probe_restore_image(*, binary: Path, ipsw: Path) -> RestoreImageInfo:
    """Read a restore image and confirm this host can install it.

    Args:
        binary: Signed helper executable.
        ipsw: macOS restore image.

    Returns:
        The image's build, version and minimum guest size.

    Raises:
        ExportError: When the helper fails or reports an incomplete result.

    """
    event: dict[str, Json] = run_helper(
        binary=binary,
        arguments=("probe", "--ipsw", str(object=ipsw)),
    )
    build: Json = event.get("build")
    version: Json = event.get("os")
    cpus: Json = event.get("min_cpus")
    memory: Json = event.get("min_memory")
    if not (
        isinstance(build, str)
        and isinstance(version, str)
        and isinstance(cpus, int)
        and isinstance(memory, int)
    ):
        msg: str = "Guest helper returned an incomplete restore-image report"
        raise ExportError(msg)
    return RestoreImageInfo(
        build=build,
        version=version,
        min_cpus=cpus,
        min_memory=memory,
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class RestoreRequest:
    """Describe one restore of a macOS image into a new guest bundle.

    Attributes:
        ipsw: macOS restore image.
        bundle: Directory that receives the disk, firmware state and identity.
        cpus: Requested virtual CPUs.
        memory_gib: Requested guest memory in GiB.
        disk_gib: Sparse guest disk size in GiB.

    """

    ipsw: Path
    bundle: Path
    cpus: int
    memory_gib: int
    disk_gib: int


def install_restore_image(
    *,
    binary: Path,
    request: RestoreRequest,
    on_progress: Callable[[int], None] | None = None,
) -> None:
    """Restore a macOS image into a new guest bundle.

    Args:
        binary: Signed helper executable.
        request: What to restore and how large to make the guest.
        on_progress: Optional callback receiving whole-percent progress.

    Raises:
        ExportError: When the helper fails or does not report completion.

    """

    def relay(event: dict[str, Json]) -> None:
        """Forward restore progress to the caller.

        Args:
            event: One helper event.

        """
        percent: Json = event.get("percent")
        if (
            on_progress is not None
            and event.get("event") == "progress"
            and isinstance(percent, int)
        ):
            on_progress(percent)

    result: dict[str, Json] = run_helper(
        binary=binary,
        arguments=(
            "install",
            "--ipsw",
            str(object=request.ipsw),
            "--bundle",
            str(object=request.bundle),
            "--cpus",
            str(object=request.cpus),
            "--memory-gib",
            str(object=request.memory_gib),
            "--disk-gib",
            str(object=request.disk_gib),
        ),
        on_event=relay,
    )
    if result.get("event") != "installed":
        msg: str = "Guest helper finished without reporting an installation"
        raise ExportError(msg)
