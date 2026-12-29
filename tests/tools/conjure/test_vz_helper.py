"""Tests for building and driving the Virtualization.framework helper."""

from __future__ import annotations

from pathlib import Path
from plistlib import loads
from subprocess import CompletedProcess
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest

from tools.conjure import vz_helper
from tools.conjure.qemu_images import ExportError, Json
from tools.conjure.vz_helper import (
    Constants,
    RestoreImageInfo,
    RestoreRequest,
    compile_helper,
    install_restore_image,
    probe_restore_image,
    run_helper,
)

from .helpers import check, expect

if TYPE_CHECKING:
    from collections.abc import Callable


def _tool(*, cmd: str) -> str:
    """Return a deterministic executable path.

    Args:
        cmd: Executable name.

    Returns:
        Fake absolute path.

    """
    return f"/usr/bin/{cmd}"


def _source(*, directory: Path, text: str = "print(1)") -> Path:
    """Write a Swift source fixture.

    Args:
        directory: Directory receiving the file.
        text: Source text.

    Returns:
        The written source path.

    """
    path: Path = directory / "helper.swift"
    path.write_text(data=text, encoding="utf-8")
    return path


def _fake_toolchain(
    *,
    calls: list[list[str]],
    failing: str | None = None,
) -> Callable[..., CompletedProcess[str]]:
    """Build a deterministic replacement for the compile and sign commands.

    Args:
        calls: Mutable capture of every command.
        failing: Tool name whose invocation should fail.

    Returns:
        A callable compatible with ``subprocess.run``.

    """

    def fake_run(args: list[str], **options: bool) -> CompletedProcess[str]:
        """Record a command and emulate the compiler's output file.

        Args:
            args: Command vector.
            **options: Unused subprocess options.

        Returns:
            Completed process for the emulated tool.

        """
        _ = options
        calls.append(args)
        tool: str = Path(args[0]).name
        if tool == failing:
            return CompletedProcess(
                args=args,
                returncode=1,
                stdout="",
                stderr=f"{tool} exploded",
            )
        if tool == "swiftc":
            Path(args[args.index("-o") + 1]).write_bytes(data=b"binary")
        return CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    return fake_run


def test_helper_is_compiled_signed_and_cached(tmp_path: Path) -> None:
    """A fresh source is compiled and signed once, then reused.

    Args:
        tmp_path: Isolated cache workspace.

    """
    source: Path = _source(directory=tmp_path)
    cache: Path = tmp_path / "cache"
    calls: list[list[str]] = []
    with (
        patch.object(
            target=vz_helper,
            attribute="run",
            new=_fake_toolchain(calls=calls),
        ),
        patch.object(target=vz_helper, attribute="which", side_effect=_tool),
    ):
        first: Path = compile_helper(directory=cache, source=source)
        second: Path = compile_helper(directory=cache, source=source)
    expect(actual=second, expected=first)
    check(condition=first.is_file(), reason="helper binary was not produced")
    check(
        condition=first.name.startswith(Constants.prefix),
        reason="binary is not hash-named",
    )
    expect(actual=len(calls), expected=2)
    expect(actual=Path(calls[0][0]).name, expected="swiftc")
    signing: list[str] = calls[1]
    expect(actual=Path(signing[0]).name, expected="codesign")
    entitlements: Path = Path(signing[signing.index("--entitlements") + 1])
    expect(
        actual=loads(value=entitlements.read_bytes()),
        expected={Constants.entitlement: True},
    )


def test_changed_source_gets_its_own_binary(tmp_path: Path) -> None:
    """A different source never reuses another source's binary.

    Args:
        tmp_path: Isolated cache workspace.

    """
    cache: Path = tmp_path / "cache"
    with (
        patch.object(
            target=vz_helper,
            attribute="run",
            new=_fake_toolchain(calls=[]),
        ),
        patch.object(target=vz_helper, attribute="which", side_effect=_tool),
    ):
        one: Path = compile_helper(
            directory=cache,
            source=_source(directory=tmp_path, text="one"),
        )
        two: Path = compile_helper(
            directory=cache,
            source=_source(directory=tmp_path, text="two"),
        )
    check(condition=one != two, reason="two sources shared one binary")


def test_missing_toolchain_is_reported(tmp_path: Path) -> None:
    """A host without swiftc or codesign gets an actionable error.

    Args:
        tmp_path: Isolated cache workspace.

    """
    with (
        patch.object(target=vz_helper, attribute="which", return_value=None),
        pytest.raises(expected_exception=ExportError, match="swiftc"),
    ):
        _ = compile_helper(
            directory=tmp_path / "cache",
            source=_source(directory=tmp_path),
        )


@pytest.mark.parametrize(
    argnames=("failing", "message"),
    argvalues=[("swiftc", "Compiling"), ("codesign", "Signing")],
)
def test_toolchain_failures_name_the_failed_stage(
    tmp_path: Path,
    failing: str,
    message: str,
) -> None:
    """A compiler or signing failure carries the tool's own message.

    Args:
        tmp_path: Isolated cache workspace.
        failing: Tool that fails.
        message: Text expected in the error.

    """
    cache: Path = tmp_path / "cache"
    with (
        patch.object(
            target=vz_helper,
            attribute="run",
            new=_fake_toolchain(calls=[], failing=failing),
        ),
        patch.object(target=vz_helper, attribute="which", side_effect=_tool),
        pytest.raises(
            expected_exception=ExportError,
            match=f"{message}.*{failing} exploded",
        ),
    ):
        _ = compile_helper(directory=cache, source=_source(directory=tmp_path))
    check(
        condition=not any(cache.glob(pattern="*.partial")),
        reason="a partial binary was left behind",
    )


def _script(*, directory: Path, body: str) -> Path:
    """Write an executable shell script that imitates the helper.

    Args:
        directory: Directory receiving the script.
        body: Shell commands the script runs.

    Returns:
        The executable script path.

    """
    path: Path = directory / "fake-helper"
    path.write_text(data=f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(mode=0o755)
    return path


def test_events_stream_in_order_and_the_last_is_returned(
    tmp_path: Path,
) -> None:
    """Progress events reach the callback; noise lines are skipped.

    Args:
        tmp_path: Isolated workspace.

    """
    helper: Path = _script(
        directory=tmp_path,
        body=(
            "echo 'not json'\n"
            'echo \'{"event":"progress","percent":10}\'\n'
            "echo '{broken'\n"
            'echo \'{"event":"installed"}\''
        ),
    )
    seen: list[dict[str, Json]] = []
    result: dict[str, Json] = run_helper(
        binary=helper,
        arguments=("install",),
        on_event=seen.append,
    )
    expect(actual=result, expected={"event": "installed"})
    expect(
        actual=[event["event"] for event in seen],
        expected=["progress", "installed"],
    )


def test_arguments_are_passed_to_the_helper(tmp_path: Path) -> None:
    """The helper receives the command and options verbatim.

    Args:
        tmp_path: Isolated workspace.

    """
    helper: Path = _script(
        directory=tmp_path,
        body='printf \'{"event":"args","value":"%s"}\\n\' "$*"',
    )
    result: dict[str, Json] = run_helper(
        binary=helper,
        arguments=("probe", "--ipsw", "x.ipsw"),
    )
    expect(actual=result["value"], expected="probe --ipsw x.ipsw")


def test_error_event_fails_with_the_helper_message(tmp_path: Path) -> None:
    """An ``error`` event surfaces its message.

    Args:
        tmp_path: Isolated workspace.

    """
    helper: Path = _script(
        directory=tmp_path,
        body='echo \'{"event":"error","message":"no entitlement"}\'\nexit 1',
    )
    with pytest.raises(expected_exception=ExportError, match="no entitlement"):
        _ = run_helper(binary=helper, arguments=("probe",))


def test_silent_failure_is_not_success(tmp_path: Path) -> None:
    """A helper that exits non-zero or says nothing never counts as done.

    Args:
        tmp_path: Isolated workspace.

    """
    crashed: Path = _script(directory=tmp_path, body="exit 3")
    with pytest.raises(expected_exception=ExportError, match="status 3"):
        _ = run_helper(binary=crashed, arguments=("probe",))
    quiet: Path = _script(directory=tmp_path, body="exit 0")
    with pytest.raises(expected_exception=ExportError, match="no result"):
        _ = run_helper(binary=quiet, arguments=("probe",))


def test_probe_returns_the_restore_image_description(tmp_path: Path) -> None:
    """A complete probe report becomes a typed description.

    Args:
        tmp_path: Isolated workspace.

    """
    helper: Path = _script(
        directory=tmp_path,
        body=(
            "cat <<'EOF'\n"
            '{"event":"probe","build":"25D2128","os":"26.3.1",'
            '"min_cpus":2,"min_memory":4294967296}\n'
            "EOF"
        ),
    )
    info: RestoreImageInfo = probe_restore_image(
        binary=helper,
        ipsw=tmp_path / "x.ipsw",
    )
    expect(actual=info.build, expected="25D2128")
    expect(actual=info.version, expected="26.3.1")
    expect(actual=info.min_cpus, expected=2)
    expect(actual=info.min_memory, expected=4294967296)


def test_probe_rejects_an_incomplete_report(tmp_path: Path) -> None:
    """A probe that omits fields is an error, not a guess.

    Args:
        tmp_path: Isolated workspace.

    """
    helper: Path = _script(
        directory=tmp_path,
        body='echo \'{"event":"probe","build":"25D2128"}\'',
    )
    with pytest.raises(expected_exception=ExportError, match="incomplete"):
        _ = probe_restore_image(binary=helper, ipsw=tmp_path / "x.ipsw")


def test_install_passes_the_request_and_relays_progress(
    tmp_path: Path,
) -> None:
    """Restore options reach the helper and progress reaches the caller.

    Args:
        tmp_path: Isolated workspace.

    """
    record: Path = tmp_path / "arguments.txt"
    helper: Path = _script(
        directory=tmp_path,
        body=(
            f'echo "$*" > {record}\n'
            'echo \'{"event":"progress","percent":5}\'\n'
            'echo \'{"event":"progress","percent":60}\'\n'
            'echo \'{"event":"installed"}\''
        ),
    )
    percents: list[int] = []
    install_restore_image(
        binary=helper,
        request=RestoreRequest(
            ipsw=tmp_path / "x.ipsw",
            bundle=tmp_path / "bundle",
            cpus=4,
            memory_gib=8,
            disk_gib=80,
        ),
        on_progress=percents.append,
    )
    expect(actual=percents, expected=[5, 60])
    arguments: str = record.read_text(encoding="utf-8")
    for expected in ("install", "--cpus 4", "--memory-gib 8", "--disk-gib 80"):
        check(
            condition=expected in arguments,
            reason=f"{expected!r} missing from {arguments!r}",
        )


def test_install_without_a_completion_event_fails(tmp_path: Path) -> None:
    """Progress alone never counts as an installed guest.

    Args:
        tmp_path: Isolated workspace.

    """
    helper: Path = _script(
        directory=tmp_path,
        body='echo \'{"event":"progress","percent":99}\'',
    )
    with pytest.raises(
        expected_exception=ExportError,
        match="without reporting",
    ):
        install_restore_image(
            binary=helper,
            request=RestoreRequest(
                ipsw=tmp_path / "x.ipsw",
                bundle=tmp_path / "bundle",
                cpus=2,
                memory_gib=4,
                disk_gib=40,
            ),
        )
