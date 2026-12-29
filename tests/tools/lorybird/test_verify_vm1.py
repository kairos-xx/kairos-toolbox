# Copyright (c) 2026
"""Frozen VM1 verifier tests using synthetic host and command boundaries."""

from hashlib import sha256
from io import StringIO
from json import loads
from os import close, pipe, uname, waitid_result, write
from pathlib import Path
from time import monotonic
from typing import cast

import pytest

from tools.lorybird.native.provision import verify_vm1


def fixture_commands(*, home: Path) -> dict[tuple[str, ...], str]:
    """Build exact inert replies for the frozen verifier's version calls.

    Args:
        home: Synthetic guest home.

    Returns:
        Mapping of fixed expected argument vectors to fixture observations.

    """
    root: Path = home / "LorybirdWorkspace/tools"
    python: str = str(object=root / "python/bin/python")
    node: str = str(object=root / "node-v24.24.0-darwin-arm64/bin/node")
    npm: str = str(
        object=(
            root
            / "node-v24.24.0-darwin-arm64/lib/node_modules/npm/bin/npm-cli.js"
        ),
    )
    uv: str = str(object=root / "python/bin/uv")
    exactus: str = str(object=root / "exactus-0.9.4-macos-arm64")
    return {
        ("/usr/sbin/sysctl", "-n", "hw.model"): "VirtualMacFixture",
        ("/usr/bin/uname", "-m"): "arm64",
        ("/usr/bin/sw_vers", "-productVersion"): "26.0",
        (python, "--version"): "Python 3.13.17",
        (node, "--version"): "v24.24.0",
        (node, npm, "--version"): "11.21.3",
        (uv, "--version"): "uv 0.11.3 fixture",
        (python, exactus, "--version"): "exactus 0.9.4",
        ("/usr/bin/git", "--version"): "git fixture",
        ("/usr/bin/clang", "--version"): "clang fixture",
        ("/usr/bin/xcode-select", "-p"): "/fixture/CLT",
        (python, "-m", "pip", "check"): "No broken requirements",
        (python, "-c", "import psutil;print(psutil.__version__)"): "7.2.2",
    }


def patch_verifier(
    *,
    monkeypatch: pytest.MonkeyPatch,
    home: Path,
    scenario: str,
) -> list[tuple[str, ...]]:
    """Replace every subprocess and guest identity boundary with fixtures.

    Args:
        monkeypatch: Scoped replacement fixture.
        home: Synthetic guest home.
        scenario: Exact positive or failure fixture scenario.

    Returns:
        Captured inert command vectors, never actual subprocesses.

    """
    replies: dict[tuple[str, ...], str] = fixture_commands(home=home)
    root: Path = home / "LorybirdWorkspace/tools"
    python: str = str(object=root / "python/bin/python")
    exactus: str = str(object=root / "exactus-0.9.4-macos-arm64")
    overrides: dict[str, tuple[tuple[str, ...], str]] = {
        "model": (("/usr/sbin/sysctl", "-n", "hw.model"), "PhysicalFixture"),
        "architecture": (("/usr/bin/uname", "-m"), "x86_64"),
        "version": ((python, "--version"), "Python 0.0.0"),
    }
    if scenario in overrides:
        command, reply = overrides[scenario]
        replies[command] = reply
    calls: list[tuple[str, ...]] = []

    def fixture_home() -> Path:
        """Return the private fixture home.

        Returns:
            Synthetic guest home path.

        """
        return home

    def fixture_digest(*, path: Path) -> str:
        """Return a synthetic digest only for the expected artifact.

        Args:
            path: Exact local fixture artifact identity.

        Returns:
            Expected or deliberately incorrect fixture digest.

        """
        if path != Path(exactus):
            pytest.fail(reason="Unexpected artifact digest target.")
        return "0" * 64 if scenario == "digest" else verify_vm1.EXACTUS_SHA

    def fixture_command(
        *, argv: tuple[str, ...], cwd: Path | None = None,
    ) -> str:
        """Return inert command replies and refuse unexpected arguments.

        Args:
            argv: Exact fixed argument vector requested by verifier.
            cwd: Optional local smoke fixture directory.

        Returns:
            Synthetic observation, never command execution.

        """
        args: tuple[str, ...] = argv
        calls.append(args)
        if cwd is not None:
            return smoke_reply(
                args=args,
                cwd=cwd,
                python=python,
                exactus=exactus,
            )
        if args in replies:
            return replies[args]
        if (
            len(args) == len((python, "-c", ""))
            and args[:2] == (python, "-c")
            and args[2].startswith("from playwright.sync_api import")
        ):
            return "161.0.8219.4"
        pytest.fail(reason="Unexpected verifier command.")

    monkeypatch.setattr(
        target=verify_vm1.Path,
        name="home",
        value=fixture_home,
    )
    monkeypatch.setattr(target=verify_vm1, name="digest", value=fixture_digest)
    monkeypatch.setattr(
        target=verify_vm1,
        name="command",
        value=fixture_command,
    )
    return calls


def smoke_reply(
    *,
    args: tuple[str, ...],
    cwd: Path,
    python: str,
    exactus: str,
) -> str:
    """Observe generated local fixture files without executing any commands.

    Args:
        args: Exact inert smoke command arguments.
        cwd: Private temporary smoke directory.
        python: Synthetic guest Python executable.
        exactus: Synthetic approved Exactus artifact.

    Returns:
        Empty synthetic stdout for recognized local fixture operations.

    """
    if args in {
        ("/usr/bin/clang", "main.c", "-o", "smoke"),
        (str(object=cwd / "smoke"),),
        ("/usr/bin/git", "init", "--quiet"),
    }:
        if not (cwd / "main.c").is_file():
            pytest.fail(reason="Missing synthetic C fixture.")
        return ""
    if args == (python, exactus, "--kwargs_typehints", ".", "--json-only"):
        if not (cwd / "sample.py").is_file():
            pytest.fail(reason="Missing synthetic Exactus fixture.")
        return ""
    pytest.fail(reason="Unexpected smoke command.")


def test_frozen_verifier_success(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Cover the verifier's successful synthetic receipt path.

    Args:
        monkeypatch: Scoped replacement fixture.
        tmp_path: Private synthetic home.

    """
    calls: list[tuple[str, ...]] = patch_verifier(
        monkeypatch=monkeypatch,
        home=tmp_path,
        scenario="success",
    )
    observed: dict[str, str] = verify_vm1.verify()
    if (
        observed["python"] != "Python 3.13.17"
        or observed["smoke"] != "Clang/Git/Chromium/Exactus kwargs PASS"
        or not any("--kwargs_typehints" in args for args in calls)
    ):
        pytest.fail(reason="Synthetic acceptance receipt incomplete.")


@pytest.mark.parametrize(
    ("scenario", "message"),
    [
        ("model", "Not an Apple Silicon virtual Mac"),
        ("architecture", "Not an Apple Silicon virtual Mac"),
        ("digest", "Exactus artifact does not match approved SHA-256"),
        ("version", "Unexpected developer-tool version"),
    ],
)
def test_frozen_verifier_refusals(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    scenario: str,
    message: str,
) -> None:
    """Reject synthetic boundary mismatches before smoke execution.

    Args:
        monkeypatch: Scoped replacement fixture.
        tmp_path: Private synthetic home.
        scenario: Exact synthetic failure.
        message: Expected refusal diagnostic.

    """
    calls: list[tuple[str, ...]] = patch_verifier(
        monkeypatch=monkeypatch,
        home=tmp_path,
        scenario=scenario,
    )
    with pytest.raises(expected_exception=RuntimeError, match=message):
        _ = verify_vm1.verify()
    if any("--kwargs_typehints" in args for args in calls):
        pytest.fail(reason="Rejected verifier reached smoke fixture.")


def test_frozen_digest_and_command(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Test local digest and subprocess wrapper with an inert fake runner.

    Args:
        monkeypatch: Scoped replacement fixture.
        tmp_path: Private synthetic file location.

    """
    file: Path = tmp_path / "fixture.bin"
    _ = file.write_bytes(data=b"fixture")
    if verify_vm1.digest(path=file) != sha256(data=b"fixture").hexdigest():
        pytest.fail(reason="Frozen verifier digest mismatch.")

    def fake_spawn(
        *,
        argv: tuple[str, ...],
        cwd: Path | None,
        home: Path,
    ) -> str:
        """Return inert scoped wrapper output.

        Args:
            argv: Exact admitted vector.
            cwd: Optional local fixture directory.
            home: Synthetic guest home supplied by wrapper.

        Returns:
            Fixed synthetic stdout.

        """
        if argv != verify_vm1.Constants.model or cwd is not None or not home:
            pytest.fail(reason="Unexpected verifier wrapper request.")
        return "fixture"

    monkeypatch.setattr(target=verify_vm1, name="spawn", value=fake_spawn)
    if verify_vm1.command(argv=verify_vm1.Constants.model) != "fixture":
        pytest.fail(reason="Verifier wrapper did not return fixture output.")
    with pytest.raises(expected_exception=RuntimeError, match="refused"):
        _ = verify_vm1.command(argv=("/usr/bin/unknown",))


def test_permitted_smoke(tmp_path: Path) -> None:
    """Constrain fixture commands to their matching local directory.

    Args:
        tmp_path: Private synthetic temporary root.

    """
    workspace: Path = tmp_path / "lorybird-vm1-proof-fixture"
    workspace.mkdir()
    fixture: Path = workspace / "fixture"
    fixture.mkdir()
    commands: tuple[tuple[str, ...], ...] = verify_vm1.smoke_commands(
        workspace=workspace,
        home=tmp_path,
    )
    for argv in commands[:3]:
        if not verify_vm1.permitted(argv=argv, cwd=workspace, home=tmp_path):
            pytest.fail(reason="Exact smoke command refused.")
    if (
        not verify_vm1.permitted(
            argv=commands[3],
            cwd=fixture,
            home=tmp_path,
        )
        or verify_vm1.permitted(
            argv=commands[3],
            cwd=workspace,
            home=tmp_path,
        )
        or verify_vm1.permitted(
            argv=commands[0],
            cwd=tmp_path,
            home=tmp_path,
        )
    ):
        pytest.fail(reason="Smoke cwd scope failed.")


def test_collect_inert_pipe(monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise bounded collection with no live process or network.

    Args:
        monkeypatch: Scoped replacement fixture.

    """
    reader: int
    writer: int
    reader, writer = pipe()
    _ = write(writer, b" fixture ")
    close(fd=writer)
    child: int = 123

    def fake_waitid(
        idtype: int,
        identifier: int,
        options: int,
    ) -> waitid_result:
        """Return a synthetic wait event.

        Args:
            idtype: Expected process selector.
            identifier: Synthetic child identity.
            options: Expected wait flags.

        Returns:
            Inert process completion record.

        """
        if identifier != child or idtype != verify_vm1.P_PID or not options:
            pytest.fail(reason="Unexpected synthetic process observation.")
        return waitid_result((child, 0, 0, 0, 0))

    def fake_waitpid(pid: int, options: int) -> tuple[int, int]:
        """Reap the already completed synthetic child without a signal.

        Args:
            pid: Synthetic child identity.
            options: Expected blocking wait flags.

        Returns:
            Child identity and successful wait status.

        """
        if pid != child or options != 0:
            pytest.fail(reason="Unexpected synthetic child.")
        return pid, 0

    monkeypatch.setattr(target=verify_vm1, name="waitid", value=fake_waitid)
    monkeypatch.setattr(target=verify_vm1, name="waitpid", value=fake_waitpid)
    if verify_vm1.collect(child=child, reader=reader) != "fixture":
        pytest.fail(reason="Synthetic stdout collection mismatch.")


def test_spawn_inert(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Exercise pipe/spawn cleanup with a synthetic process boundary.

    Args:
        monkeypatch: Scoped replacement fixture.
        tmp_path: Private synthetic fixture directory.

    """

    def fake_spawn(
        path: str,
        argv: tuple[str, ...],
        env: dict[str, str],
        *,
        file_actions: list[tuple[int | str, ...]],
        setpgroup: int,
    ) -> int:
        """Return a fake child without executing anything.

        Args:
            path: Inert executable path.
            argv: Inert exact command vector.
            env: Inert restricted environment.
            file_actions: Local descriptor actions.
            setpgroup: Isolated process group setting.

        Returns:
            Synthetic child identifier.

        """
        if path != argv[0] or not env or not file_actions or setpgroup:
            pytest.fail(reason="Missing scoped spawn arguments.")
        return 123

    def fake_collect(*, child: int, reader: int) -> str:
        """Close the actual private pipe and return fixture output.

        Args:
            child: Synthetic child identity.
            reader: Owned local descriptor.

        Returns:
            Fixed synthetic stdout.

        """
        close(fd=reader)
        expected_child: int = 123
        if child != expected_child:
            pytest.fail(reason="Unexpected synthetic child.")
        return "fixture"

    monkeypatch.setattr(
        target=verify_vm1, name="posix_spawn", value=fake_spawn,
    )
    monkeypatch.setattr(target=verify_vm1, name="collect", value=fake_collect)
    if (
        verify_vm1.spawn(
            argv=verify_vm1.Constants.model,
            cwd=tmp_path,
            home=tmp_path,
        )
        != "fixture"
    ):
        pytest.fail(reason="Synthetic spawn wrapper mismatch.")


def test_receipt(monkeypatch: pytest.MonkeyPatch) -> None:
    """Check receipt shape without invoking the guest verifier.

    Args:
        monkeypatch: Scoped replacement fixture.

    """
    output: StringIO = StringIO()

    def fake_verify() -> dict[str, str]:
        """Return one structural synthetic observation.

        Returns:
            Inert observation dictionary.

        """
        return {"smoke": verify_vm1.Constants.smoke}

    monkeypatch.setattr(target=verify_vm1, name="verify", value=fake_verify)
    monkeypatch.setattr(target=verify_vm1, name="stdout", value=output)
    verify_vm1.main()
    receipt: dict[str, str | dict[str, str]] = cast(
        typ="dict[str, str | dict[str, str]]", val=loads(s=output.getvalue()),
    )
    if receipt["profile"] != "developer-tools" or receipt["status"] != "PASS":
        pytest.fail(reason="Synthetic receipt structure mismatch.")


def test_real_bounded_child_reap(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """Exercise actual harmless child exit, failure, and bounded cancellation.

    Args:
        monkeypatch: Scoped timeout replacement.
        tmp_path: Private synthetic home, with no user files.

    """
    if verify_vm1.spawn(
        argv=("/usr/bin/uname", "-m"), cwd=None, home=tmp_path,
    ) != uname().machine:
        pytest.fail(reason="Real child architecture observation failed.")
    if verify_vm1.spawn(
        argv=("/usr/bin/true",), cwd=None, home=tmp_path,
    ) != "":
        pytest.fail(reason="Unexpected successful child output.")
    with pytest.raises(expected_exception=RuntimeError, match="failed"):
        _ = verify_vm1.spawn(
            argv=("/usr/bin/false",), cwd=None, home=tmp_path,
        )
    monkeypatch.setattr(
        target=verify_vm1.Constants, name="timeout", value=0.2,
    )
    start: float = monotonic()
    with pytest.raises(expected_exception=RuntimeError, match="timed out"):
        _ = verify_vm1.spawn(
            argv=("/bin/sleep", "5"), cwd=None, home=tmp_path,
        )
    max_elapsed: float = 3.0
    if monotonic() - start > max_elapsed:
        pytest.fail(reason="Owned child cancellation exceeded test bound.")
