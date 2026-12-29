# Copyright (c) 2026
"""Verify the fixed VM1 developer profile using guest-local tools only."""

from hashlib import file_digest
from json import dumps
from os import (
    O_DIRECTORY,
    O_NOFOLLOW,
    O_RDONLY,
    O_WRONLY,
    P_PID,
    POSIX_SPAWN_CLOSE,
    POSIX_SPAWN_DUP2,
    POSIX_SPAWN_OPEN,
    WEXITED,
    WNOHANG,
    WNOWAIT,
    close,
    fchdir,
    killpg,
    pipe,
    posix_spawn,
    read,
    set_blocking,
    waitid,
    waitid_result,
    waitpid,
    waitstatus_to_exitcode,
)
from os import open as os_open
from pathlib import Path
from select import select
from signal import SIGKILL
from sys import stdout
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from typing import Final, final


@final
class Constants:
    """Fixed verification versions, commands and process bounds.

    Attributes:
        architecture: Exact guest architecture probe argv.
        chromium: Fixed local Chromium smoke script.
        chunk: Maximum bytes read from the child per operation.
        exactus_sha: Approved Exactus artifact SHA-256.
        expected: Exact developer-tool version observations.
        max_output: Maximum accepted child stdout bytes.
        model: Exact virtual Mac identity probe argv.
        prefix: Private local smoke directory name prefix.
        smoke: Successful smoke verification receipt text.
        timeout: Maximum child command execution duration in seconds.

    """

    exactus_sha: Final[str] = (
        "f5dce01df691f69e4f73d3efa0285c3a2cd3946fda7905f67f2dbf897063ad37"
    )
    model: Final[tuple[str, ...]] = ("/usr/sbin/sysctl", "-n", "hw.model")
    architecture: Final[tuple[str, ...]] = ("/usr/bin/uname", "-m")
    expected: Final[dict[str, str]] = {
        "python": "Python 3.13.17",
        "node": "v24.24.0",
        "npm": "11.21.3",
        "exactus": "exactus 0.9.4",
        "psutil": "7.2.2",
        "chromium": "161.0.8219.4",
    }
    chromium: Final[str] = (
        "from playwright.sync_api import sync_playwright; "
        "p=sync_playwright().start(); "
        "b=p.chromium.launch(headless=True,"
        "args=['--disable-background-networking']); "
        "q=b.new_page(); q.set_content('<title>VM1</title>'); "
        "assert q.title()=='VM1'; print(b.version); b.close(); p.stop()"
    )
    timeout: Final[int] = 50
    max_output: Final[int] = 65_536
    chunk: Final[int] = 8192
    prefix: Final[str] = "lorybird-vm1-proof-"
    smoke: Final[str] = "Clang/Git/Chromium/Exactus kwargs PASS"


EXACTUS_SHA: Final[str] = Constants.exactus_sha


def require(*, condition: bool, message: str) -> None:
    """Reject a failed verification condition.

    Args:
        condition: Exact verification predicate.
        message: Refusal diagnostic without guest secrets.

    Raises:
        RuntimeError: The condition is false.

    """
    if not condition:
        raise RuntimeError(message)


def version_commands(*, home: Path) -> dict[str, tuple[str, ...]]:
    """Build the exact allowed version and local browser observations.

    Args:
        home: Current dedicated guest account home directory.

    Returns:
        Fixed command vectors by observation key.

    """
    root: Path = home / "LorybirdWorkspace/tools"
    python: str = str(object=root / "python/bin/python")
    node_root: Path = root / "node-v24.24.0-darwin-arm64"
    node: str = str(object=node_root / "bin/node")
    npm: str = str(object=node_root / "lib/node_modules/npm/bin/npm-cli.js")
    return {
        "macos": ("/usr/bin/sw_vers", "-productVersion"),
        "python": (python, "--version"),
        "node": (node, "--version"),
        "npm": (node, npm, "--version"),
        "uv": (str(object=root / "python/bin/uv"), "--version"),
        "exactus": (
            python,
            str(object=root / "exactus-0.9.4-macos-arm64"),
            "--version",
        ),
        "git": ("/usr/bin/git", "--version"),
        "clang": ("/usr/bin/clang", "--version"),
        "clt": ("/usr/bin/xcode-select", "-p"),
        "dependencies": (python, "-m", "pip", "check"),
        "psutil": (python, "-c", "import psutil;print(psutil.__version__)"),
        "chromium": (python, "-c", Constants.chromium),
    }


def smoke_commands(
    *, workspace: Path, home: Path,
) -> tuple[tuple[str, ...], ...]:
    """Describe the four fixed smoke fixture commands.

    Args:
        workspace: Private temporary C/Git fixture directory.
        home: Current dedicated guest account home directory.

    Returns:
        Exact compiler, executable, Git and Exactus invocations.

    """
    root: Path = home / "LorybirdWorkspace/tools"
    return (
        ("/usr/bin/clang", "main.c", "-o", "smoke"),
        (str(object=workspace / "smoke"),),
        ("/usr/bin/git", "init", "--quiet"),
        (
            str(object=root / "python/bin/python"),
            str(object=root / "exactus-0.9.4-macos-arm64"),
            "--kwargs_typehints",
            ".",
            "--json-only",
        ),
    )


def permitted(*, argv: tuple[str, ...], cwd: Path | None, home: Path) -> bool:
    """Admit only fixed command vectors and actual private fixture locations.

    Args:
        argv: Exact requested argument vector.
        cwd: Optional local fixture directory.
        home: Current dedicated guest account home directory.

    Returns:
        True only for a recognized command and matching local context.

    """
    if cwd is None:
        return argv in {Constants.model, Constants.architecture} or argv in (
            version_commands(home=home).values()
        )
    workspace: Path = cwd.parent if cwd.name == "fixture" else cwd
    if not workspace.name.startswith(Constants.prefix) or not cwd.is_dir():
        return False
    compiler: tuple[str, ...]
    binary: tuple[str, ...]
    git: tuple[str, ...]
    exactus: tuple[str, ...]
    compiler, binary, git, exactus = smoke_commands(
        workspace=workspace,
        home=home,
    )
    return (
        argv == exactus
        if cwd.name == "fixture"
        else argv
        in {
            compiler,
            binary,
            git,
        }
    )


def terminate(*, child: int) -> int:
    """Reap the exact still-owned child group after a bounded command.

    Args:
        child: Spawned, unreaped process group leader.

    Returns:
        Its process wait status.

    """
    observed: waitid_result | None = waitid(
        P_PID, child, WEXITED | WNOHANG | WNOWAIT,
    )
    if observed is None or observed.si_pid != child:
        try:
            killpg(child, SIGKILL)
        except (ProcessLookupError, PermissionError):
            observed = waitid(P_PID, child, WEXITED | WNOHANG | WNOWAIT)
            if observed is None or observed.si_pid != child:
                raise
    return waitpid(child, 0)[1]


def collect(*, child: int, reader: int) -> str:
    """Collect bounded stdout and reap the exact child.

    Args:
        child: Owned process group leader.
        reader: Owned stdout pipe descriptor.

    Returns:
        Stripped successful process stdout.

    Raises:
        RuntimeError: The command fails, times out or exceeds output limits.

    """
    data: bytearray = bytearray()
    deadline: float = monotonic() + Constants.timeout
    reaped: bool = False
    try:
        set_blocking(reader, False)
        while monotonic() < deadline:
            if not select([reader], [], [], 0.1)[0]:
                continue
            chunk: bytes = read(reader, Constants.chunk)
            if chunk:
                data.extend(chunk)
                require(
                    condition=len(data) <= Constants.max_output,
                    message="Guest verification output exceeds bound.",
                )
                continue
            observed: waitid_result | None = waitid(
                P_PID, child, WEXITED | WNOHANG | WNOWAIT,
            )
            if observed is not None and observed.si_pid == child:
                status: int = waitpid(child, 0)[1]
                reaped = True
                require(
                    condition=waitstatus_to_exitcode(status=status) == 0,
                    message="Guest verification command failed.",
                )
                return data.decode(errors="replace").strip()
            sleep(0.05)
        require(condition=False, message="Guest verification timed out.")
    finally:
        close(fd=reader)
        if not reaped:
            _ = terminate(child=child)
    return ""


def spawn(*, argv: tuple[str, ...], cwd: Path | None, home: Path) -> str:
    """Spawn a validated vector without a shell in the isolated guest.

    Args:
        argv: Fixed admitted executable and arguments.
        cwd: Optional private fixture directory.
        home: Current guest account home used for local tool discovery.

    Returns:
        Bounded successful stdout.

    Raises:
        OSError: A local pipe, executable or directory operation fails.

    """
    reader: int
    writer: int
    reader, writer = pipe()
    previous: int | None = None
    try:
        if cwd is not None:
            previous = os_open(path=".", flags=O_DIRECTORY | O_RDONLY)
            directory: int = os_open(
                path=cwd,
                flags=O_DIRECTORY | O_RDONLY | O_NOFOLLOW,
            )
            try:
                fchdir(fd=directory)
            finally:
                close(fd=directory)
        child: int = posix_spawn(
            argv[0],
            argv,
            {
                "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
                "HOME": str(object=home),
                "PYTHONNOUSERSITE": "1",
                "PIP_DISABLE_PIP_VERSION_CHECK": "1",
            },
            file_actions=[
                (POSIX_SPAWN_OPEN, 0, "/dev/null", O_RDONLY, 0),
                (POSIX_SPAWN_CLOSE, reader),
                (POSIX_SPAWN_DUP2, writer, 1),
                (POSIX_SPAWN_OPEN, 2, "/dev/null", O_WRONLY, 0),
                (POSIX_SPAWN_CLOSE, writer),
            ],
            setpgroup=0,
        )
    except BaseException:
        close(fd=reader)
        raise
    finally:
        close(fd=writer)
        if previous is not None:
            try:
                fchdir(fd=previous)
            finally:
                close(fd=previous)
    return collect(child=child, reader=reader)


def command(*, argv: tuple[str, ...], cwd: Path | None = None) -> str:
    """Run only one fixed bounded guest-local verification command.

    Args:
        argv: Literal program and arguments from the verifier catalogue.
        cwd: Optional private local fixture directory.

    Returns:
        Stripped standard output.

    Raises:
        RuntimeError: A command is outside the fixed catalogue.

    """
    home: Path = Path.home()
    require(
        condition=permitted(argv=argv, cwd=cwd, home=home),
        message="Guest verifier command refused.",
    )
    return spawn(argv=argv, cwd=cwd, home=home)


def digest(*, path: Path) -> str:
    """Return the SHA-256 of a local regular file.

    Args:
        path: File to verify.

    Returns:
        Hexadecimal content digest.

    """
    with path.open(mode="rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def verify() -> dict[str, str]:
    """Check actual existing tools and a synthetic local fixture on the guest.

    Returns:
        Verified version and local test observations.

    Raises:
        RuntimeError: The guest identity or required verification fails.

    """
    require(
        condition=command(argv=Constants.model).startswith("VirtualMac")
        and command(argv=Constants.architecture) == "arm64",
        message="Not an Apple Silicon virtual Mac",
    )
    home: Path = Path.home()
    root: Path = home / "LorybirdWorkspace/tools"
    require(
        condition=digest(path=root / "exactus-0.9.4-macos-arm64")
        == Constants.exactus_sha,
        message="Exactus artifact does not match approved SHA-256",
    )
    observed: dict[str, str] = {
        key: command(argv=argv)
        for key, argv in version_commands(home=home).items()
    }
    observed["clang"] = observed["clang"].splitlines()[0]
    require(
        condition=all(
            observed[key] == expected
            for key, expected in Constants.expected.items()
        )
        and observed["uv"].startswith("uv 0.11.3 "),
        message="Unexpected developer-tool version",
    )
    with TemporaryDirectory(prefix=Constants.prefix) as temporary:
        workspace: Path = Path(temporary)
        _ = (workspace / "main.c").write_text(
            data="int main(void) { return 0; }\n",
            encoding="utf-8",
        )
        for argv in smoke_commands(workspace=workspace, home=home)[:3]:
            _ = command(argv=argv, cwd=workspace)
        fixture: Path = workspace / "fixture"
        fixture.mkdir()
        _ = (fixture / "sample.py").write_text(
            data='"""Local smoke fixture."""\n\n\n'
            "def answer() -> int:\n"
            '    """Return a deterministic result."""\n'
            "    return 42\n",
            encoding="utf-8",
        )
        _ = command(
            argv=smoke_commands(workspace=workspace, home=home)[3],
            cwd=fixture,
        )
    observed["smoke"] = Constants.smoke
    return observed


def main() -> None:
    """Emit one exact successful guest verification receipt."""
    _ = stdout.write(
        dumps(
            obj={
                "status": "PASS",
                "profile": "developer-tools",
                "script_sha256": digest(path=Path(__file__)),
                "exactus_sha256": Constants.exactus_sha,
                "observed": verify(),
            },
        )
        + "\n",
    )


if __name__ == "__main__":
    main()
