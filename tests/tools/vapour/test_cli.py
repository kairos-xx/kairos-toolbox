# Copyright (c) 2026 Project contributors.
"""Tests for the vapour command-line interface."""

from __future__ import annotations

from pathlib import Path
from sys import modules
from typing import TYPE_CHECKING, ClassVar

import pytest
from vapour import cli
from vapour.cli import build_parser, main
from vapour.provider import (
    FileTransfer,
    ProviderConfig,
    RemoteEntry,
    StorageError,
    StorageProvider,
    TransferProgress,
)

from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from argparse import ArgumentParser
    from collections.abc import Callable


class CliProvider(StorageProvider):
    """Recording provider used to drive the CLI.

    Attributes:
        name: Registered provider name, ``cli-fake``.

    """

    name: ClassVar[str] = "cli-fake"

    def __init__(
        self,
        *,
        config: ProviderConfig,
        calls: list[tuple[str, tuple[str, ...]]] | None = None,
    ) -> None:
        """Store the call journal supplied by the test.

        Args:
            config: Construction settings.
            calls: Mutable journal shared with the test.

        """
        super().__init__(config=config)
        self.calls: list[tuple[str, tuple[str, ...]]] = (
            calls if calls is not None else []
        )

    def check_connection(self) -> bool:
        """Record the access check.

        Returns:
            Always True.

        """
        self._record(verb="check")
        return True

    def quota(self) -> dict[str, int]:
        """Return a fixed quota.

        Returns:
            Fixed quota mapping.

        """
        self._record(verb="quota")
        return {"total": 10, "used": 4}

    def ls(
        self,
        path: str = "",
        *,
        recursive: bool = False,
    ) -> list[RemoteEntry]:
        """Return one fixed entry.

        Args:
            path: Remote directory recorded in the journal.
            recursive: Traversal flag recorded in the journal.

        Returns:
            Single-element entry list.

        """
        self._record("ls", path, str(object=recursive))
        return [RemoteEntry(path=path, name="a.txt", size=4, is_dir=False)]

    def stat(self, path: str) -> RemoteEntry:
        """Return a fixed entry.

        Args:
            path: Remote path recorded in the journal.

        Returns:
            Fixed entry metadata.

        """
        self._record("stat", path)
        return RemoteEntry(path=path, name="a.txt", size=4, is_dir=False)

    def mkdir(self, path: str) -> None:
        """Record the directory creation.

        Args:
            path: Remote directory recorded in the journal.

        """
        self._record("mkdir", path)

    def upload(
        self,
        source: str | Path,
        destination: str,
        *,
        overwrite: bool = False,
        progress: Callable[[TransferProgress], None] | None = None,
    ) -> RemoteEntry:
        """Record an upload and emit one progress tick.

        Args:
            source: Local file recorded in the journal.
            destination: Remote path recorded in the journal.
            overwrite: Overwrite flag recorded in the journal.
            progress: Callback receiving one progress snapshot.

        Returns:
            Fixed entry metadata.

        """
        self._record(
            "upload",
            str(object=source),
            destination,
            str(object=overwrite),
        )
        if progress is not None:
            progress(
                TransferProgress(
                    transferred=2,
                    total=4,
                    speed=1.0,
                    elapsed=1.0,
                    errors=0,
                    transferring=1,
                    files=(
                        FileTransfer(name="f.bin", size=4, done=2, speed=1.0),
                    ),
                ),
            )
        return RemoteEntry(
            path=destination,
            name="f.bin",
            size=4,
            is_dir=False,
        )

    def download(
        self,
        source: str,
        destination: str | Path,
        *,
        overwrite: bool = False,
        progress: Callable[[TransferProgress], None] | None = None,
    ) -> Path:
        """Record a download.

        Args:
            source: Remote path recorded in the journal.
            destination: Local path echoed back.
            overwrite: Overwrite flag recorded in the journal.
            progress: Ignored progress callback.

        Returns:
            The destination argument unchanged.

        """
        del progress
        self._record(
            "download",
            source,
            str(object=destination),
            str(object=overwrite),
        )
        return Path(destination)

    def upload_directory(
        self,
        source: str | Path,
        destination: str,
        *,
        progress: Callable[[TransferProgress], None] | None = None,
    ) -> None:
        """Record a directory upload.

        Args:
            source: Local directory recorded in the journal.
            destination: Remote directory recorded in the journal.
            progress: Ignored progress callback.

        """
        del progress
        self._record("upload-dir", str(object=source), destination)

    def download_directory(
        self,
        source: str,
        destination: str | Path,
        *,
        progress: Callable[[TransferProgress], None] | None = None,
    ) -> Path:
        """Record a directory download.

        Args:
            source: Remote directory recorded in the journal.
            destination: Local path echoed back.
            progress: Ignored progress callback.

        Returns:
            The destination argument unchanged.

        """
        del progress
        self._record("download-dir", source, str(object=destination))
        return Path(destination)

    def move(self, source: str, destination: str) -> None:
        """Record a move.

        Args:
            source: Remote source recorded in the journal.
            destination: Remote destination recorded in the journal.

        """
        self._record("move", source, destination)

    def copy(self, source: str, destination: str) -> None:
        """Record a copy.

        Args:
            source: Remote source recorded in the journal.
            destination: Remote destination recorded in the journal.

        """
        self._record("copy", source, destination)

    def delete(self, path: str, *, recursive: bool = False) -> None:
        """Record a deletion.

        Args:
            path: Remote path recorded in the journal.
            recursive: Recursive flag recorded in the journal.

        """
        self._record("delete", path, str(object=recursive))

    def version(self) -> str:
        """Return a fixed backend version.

        Returns:
            Fixed version string.

        """
        self._record(verb="version")
        return "cli-fake 1.0"

    def _record(self, verb: str, *args: str) -> None:
        """Append one operation to the journal.

        Args:
            verb: Operation name.
            *args: Positional operands.

        """
        self.calls.append((verb, args))


@pytest.fixture
def journal(
    monkeypatch: pytest.MonkeyPatch,
) -> list[tuple[str, tuple[str, ...]]]:
    """Replace provider construction with a recording provider.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Returns:
        Mutable journal shared with the fake provider.

    """
    calls: list[tuple[str, tuple[str, ...]]] = []

    def factory(
        name: str,
        *,
        config: ProviderConfig | None = None,
    ) -> StorageProvider:
        """Build the recording provider.

        Args:
            name: Provider name recorded in the journal.
            config: Construction settings.

        Returns:
            Recording provider instance.

        """
        cfg: ProviderConfig = config or ProviderConfig()
        calls.append(
            (
                "provider",
                (
                    name,
                    cfg.root,
                    cfg.credential,
                    cfg.executable,
                    repr(sorted(cfg.parameters.items())),
                    repr(cfg.options.timeout),
                ),
            ),
        )
        return CliProvider(config=cfg, calls=calls)

    monkeypatch.setattr(target=cli, name="create_provider", value=factory)
    return calls


def test_build_parser_covers_commands() -> None:
    """The parser accepts every documented command."""
    parser: ArgumentParser = build_parser()
    for line in (
        "providers",
        "check",
        "quota",
        ("ls", "a", "--recursive"),
        ("stat", "a"),
        ("mkdir", "a"),
        ("upload", "s", "d", "--overwrite"),
        ("download", "s", "d", "--overwrite"),
        ("upload-dir", "s", "d"),
        ("download-dir", "s", "d"),
        ("move", "s", "d"),
        ("copy", "s", "d"),
        ("delete", "a", "--recursive"),
        "version",
        (
            "--provider",
            "x",
            "--param",
            "k=v",
            "--timeout",
            "5",
            "--json",
            "--progress",
            "check",
        ),
    ):
        parser.parse_args(args=[line] if isinstance(line, str) else list(line))


def test_main_without_command_prints_help(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A bare run prints usage and exits zero.

    Args:
        capsys: Pytest capture fixture.

    """
    expect(actual=main(arguments=()), expected=0)
    check(
        condition="usage:" in capsys.readouterr().out,
        reason="bare runs must print usage",
    )


def test_main_providers_lists_backends(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``providers`` prints the registered backend names.

    Args:
        capsys: Pytest capture fixture.

    """
    expect(actual=main(arguments=("providers",)), expected=0)
    check(
        condition="terabox" in capsys.readouterr().out,
        reason="the bundled terabox backend must be listed",
    )


def test_main_dispatches_simple_commands(
    journal: list[tuple[str, tuple[str, ...]]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Check, quota, ls, stat, mkdir, delete, and version dispatch.

    Args:
        journal: Shared call journal fixture.
        capsys: Pytest capture fixture.

    """
    expect(actual=main(arguments=("check",)), expected=0)
    expect(actual=main(arguments=("--json", "quota")), expected=0)
    expect(actual=main(arguments=("ls", "dir/", "--recursive")), expected=0)
    expect(actual=main(arguments=("--json", "ls")), expected=0)
    expect(actual=main(arguments=("stat", "dir/f.txt")), expected=0)
    expect(actual=main(arguments=("--json", "stat", "f")), expected=0)
    expect(actual=main(arguments=("mkdir", "new/dir")), expected=0)
    expect(
        actual=main(arguments=("delete", "old/dir", "--recursive")),
        expected=0,
    )
    expect(actual=main(arguments=("version",)), expected=0)
    verbs: list[str] = [call[0] for call in journal if call[0] != "provider"]
    expect(
        actual=verbs,
        expected=[
            "check",
            "quota",
            "ls",
            "ls",
            "stat",
            "stat",
            "mkdir",
            "delete",
            "version",
        ],
    )
    output: str = capsys.readouterr().out
    check(condition="ok" in output, reason="check must report success")
    check(
        condition='"total": 10' in output,
        reason="--json quota must emit JSON",
    )


def test_main_dispatches_transfers(
    journal: list[tuple[str, tuple[str, ...]]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Transfer commands wire progress and forward paths.

    Args:
        journal: Shared call journal fixture.
        capsys: Pytest capture fixture.

    """
    expect(
        actual=main(
            arguments=(
                "--progress",
                "upload",
                "local.bin",
                "remote/f.bin",
                "--overwrite",
            ),
        ),
        expected=0,
    )
    expect(
        actual=main(
            arguments=("--progress", "download", "remote/f.bin", "local.bin"),
        ),
        expected=0,
    )
    expect(actual=main(arguments=("upload-dir", "here", "there")), expected=0)
    expect(
        actual=main(arguments=("download-dir", "there", "here")),
        expected=0,
    )
    expect(actual=main(arguments=("move", "a", "b")), expected=0)
    expect(actual=main(arguments=("copy", "a", "b")), expected=0)
    verbs: list[str] = [call[0] for call in journal if call[0] != "provider"]
    expect(
        actual=verbs,
        expected=[
            "upload",
            "download",
            "upload-dir",
            "download-dir",
            "move",
            "copy",
        ],
    )
    check(
        condition="50.0%" in capsys.readouterr().err,
        reason="--progress must stream percentages to stderr",
    )


def test_main_progress_dashboard_renders_per_file_rows(
    journal: list[tuple[str, tuple[str, ...]]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``--progress`` on a TTY renders the shared per-file dashboard.

    Args:
        journal: Shared call journal fixture.
        monkeypatch: Pytest monkeypatch fixture.
        capsys: Pytest capture fixture.

    """
    del journal
    monkeypatch.setattr(
        target=modules["sys"].stderr,
        name="isatty",
        value=lambda: True,
    )
    expect(
        actual=main(
            arguments=("--progress", "upload", "local.bin", "remote/f.bin"),
        ),
        expected=0,
    )
    err: str = capsys.readouterr().err
    check(
        condition="TOTAL" in err and "f.bin" in err,
        reason="the dashboard must render total and per-file rows",
    )
    check(
        condition="↑" in err,
        reason="upload tracks must use the up direction marker",
    )


def test_main_provider_options_reach_config(
    journal: list[tuple[str, tuple[str, ...]]],
) -> None:
    """``--provider`` and options reach the construction settings.

    Args:
        journal: Shared call journal fixture.

    """
    expect(
        actual=main(
            arguments=(
                "--provider",
                "other",
                "--root",
                "base",
                "--credential",
                "tok",
                "--executable",
                "tool",
                "--param",
                "domain=example.org",
                "--param",
                "upload_threads=4",
                "--timeout",
                "9",
                "--retries",
                "8",
                "--transfers",
                "3",
                "--checkers",
                "6",
                "check",
            ),
        ),
        expected=0,
    )
    expect(
        actual=journal[0],
        expected=(
            "provider",
            (
                "other",
                "base",
                "tok",
                "tool",
                "[('domain', 'example.org'), ('upload_threads', '4')]",
                "9.0",
            ),
        ),
    )


def test_main_rejects_bad_param(capsys: pytest.CaptureFixture[str]) -> None:
    """A malformed ``--param`` fails with a nonzero exit.

    Args:
        capsys: Pytest capture fixture.

    """
    expect(actual=main(arguments=("--param", "broken", "check")), expected=1)
    check(
        condition="KEY=VALUE" in capsys.readouterr().err,
        reason="bad --param must explain the expected shape",
    )


def test_main_provider_errors_exit_one(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Provider failures print to stderr and exit one.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        capsys: Pytest capture fixture.

    """

    class FailingProvider(CliProvider):
        """Provider whose quota always fails."""

        def quota(self) -> dict[str, int]:
            """Raise a storage failure.

            Returns:
                Never returns.

            Raises:
                StorageError: Always.

            """
            msg: str = "backend exploded"
            raise StorageError(msg)

    def factory(
        name: str,
        *,
        config: ProviderConfig | None = None,
    ) -> StorageProvider:
        """Build the failing provider.

        Args:
            name: Ignored provider name.
            config: Construction settings.

        Returns:
            Failing provider instance.

        """
        del name
        return FailingProvider(config=config or ProviderConfig())

    monkeypatch.setattr(target=cli, name="create_provider", value=factory)
    expect(actual=main(arguments=("quota",)), expected=1)
    check(
        condition="backend exploded" in capsys.readouterr().err,
        reason="provider errors must surface on stderr",
    )


def test_main_unknown_provider_exits_one(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Unknown provider names fail with a nonzero exit.

    Args:
        capsys: Pytest capture fixture.

    """
    expect(
        actual=main(arguments=("--provider", "missing", "check")),
        expected=1,
    )
    check(
        condition="missing" in capsys.readouterr().err,
        reason="unknown providers must be named on stderr",
    )
