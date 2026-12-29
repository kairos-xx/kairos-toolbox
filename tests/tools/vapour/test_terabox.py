# Copyright (c) 2026 Project contributors.
"""Tests for the vapour TeraBox backend."""

from __future__ import annotations

from json import dumps
from os import write
from pathlib import Path
from subprocess import CompletedProcess, TimeoutExpired
from typing import TYPE_CHECKING

import pytest
from vapour import terabox
from vapour.provider import (
    ProviderConfig,
    ProviderOptions,
    RemoteEntry,
    StorageError,
    StorageProvider,
    TransferProgress,
)
from vapour.terabox import TeraBoxError, TeraBoxProvider

from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from collections.abc import Callable


def _found(cmd: str) -> str:
    """Answer executable lookups with a fixed fake path.

    Args:
        cmd: Executable name queried.

    Returns:
        Fake resolved path.

    """
    return f"/fake/{cmd}"


def _stat_stub(
    *,
    name: str,
    size: int,
    is_dir: bool,
) -> Callable[[str], RemoteEntry]:
    """Build a ``stat`` stub returning one fixed entry.

    Args:
        name: Entry filename.
        size: Entry size.
        is_dir: Directory flag.

    Returns:
        Stub matching the ``stat`` signature.

    """

    def stat(path: str) -> RemoteEntry:
        """Return the fixed entry.

        Args:
            path: Remote path echoed into the entry.

        Returns:
            Fixed entry metadata.

        """
        return RemoteEntry(path=path, name=name, size=size, is_dir=is_dir)

    return stat


def _missing(*_args: object, **_kwargs: object) -> None:
    """Answer executable lookups as if nothing were installed.

    Args:
        *_args: Ignored positional arguments.
        **_kwargs: Ignored keyword arguments.

    Returns:
        Always None.

    """
    return


def _environment(provider: TeraBoxProvider) -> dict[str, str]:
    """Read the provider's backend environment.

    Args:
        provider: Configured provider under test.

    Returns:
        Environment mapping passed to the rclone subprocess.

    """
    return provider.env


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> TeraBoxProvider:
    """Build a TeraBox provider against a fake executable lookup.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Returns:
        Provider configured with a credential and a fake binary.

    """
    monkeypatch.setattr(target=terabox, name="which", value=_found)
    return TeraBoxProvider(
        config=ProviderConfig(credential="cookie", root="root/dir"),
    )


def _stub_run(
    monkeypatch: pytest.MonkeyPatch,
    provider: TeraBoxProvider,
    *,
    stdout: str = "",
    returncode: int = 0,
) -> list[tuple[str, ...]]:
    """Record ``_run`` calls and answer with canned stdout.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        provider: Provider whose ``_run`` is replaced.
        stdout: Canned standard output.
        returncode: Canned exit status.

    Returns:
        Mutable list of positional argument tuples.

    """
    calls: list[tuple[str, ...]] = []

    def fake(
        *args: str,
        progress: Callable[[TransferProgress], None] | None = None,
    ) -> str:
        """Record the call and return canned output.

        Args:
            *args: rclone subcommand and arguments.
            progress: Ignored progress callback.

        Returns:
            Canned standard output.

        Raises:
            TeraBoxError: When the canned return code is non-zero.

        """
        del progress
        calls.append(args)
        if returncode:
            msg: str = f"failed: {args[0]}"
            raise TeraBoxError(msg)
        return stdout

    monkeypatch.setattr(target=provider, name="_run", value=fake)
    return calls


def test_init_requires_credential(monkeypatch: pytest.MonkeyPatch) -> None:
    """Missing cookie and environment raise ``ValueError``.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """
    monkeypatch.delenv(name="TERABOX_COOKIE", raising=False)
    with pytest.raises(expected_exception=ValueError, match="COOKIE"):
        TeraBoxProvider(config=ProviderConfig())


def test_init_uses_cookie_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """``TERABOX_COOKIE`` supplies the credential when config omits it.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """
    monkeypatch.setattr(target=terabox, name="which", value=_found)
    monkeypatch.setenv(name="TERABOX_COOKIE", value="env-cookie")
    provider: TeraBoxProvider = TeraBoxProvider(config=ProviderConfig())
    expect(
        actual=_environment(provider=provider)[
            "RCLONE_CONFIG_TERABOX_PYTHON_COOKIE"
        ],
        expected="env-cookie",
    )


def test_init_rejects_non_positive_options(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Zeroed concurrency or timeout values raise ``ValueError``.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """
    monkeypatch.setattr(target=terabox, name="which", value=_found)
    with pytest.raises(expected_exception=ValueError, match="positive"):
        TeraBoxProvider(
            config=ProviderConfig(
                credential="x",
                options=ProviderOptions(retries=0),
            ),
        )
    with pytest.raises(expected_exception=ValueError, match="positive"):
        TeraBoxProvider(
            config=ProviderConfig(
                credential="x",
                options=ProviderOptions(timeout=0.0),
            ),
        )
    with pytest.raises(expected_exception=ValueError, match="positive"):
        TeraBoxProvider(
            config=ProviderConfig(
                credential="x",
                parameters={"upload_threads": "0"},
            ),
        )


def test_init_missing_executable(monkeypatch: pytest.MonkeyPatch) -> None:
    """An unresolvable executable raises ``FileNotFoundError``.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """
    monkeypatch.setattr(target=terabox, name="which", value=_missing)
    with pytest.raises(
        expected_exception=FileNotFoundError,
        match="not found",
    ):
        TeraBoxProvider(config=ProviderConfig(credential="x"))


def test_init_sets_backend_environment(provider: TeraBoxProvider) -> None:
    """The backend environment carries type, cookie, and parameters.

    Args:
        provider: Configured provider fixture.

    """
    environment: dict[str, str] = _environment(provider=provider)
    expect(
        actual=environment["RCLONE_CONFIG_TERABOX_PYTHON_TYPE"],
        expected="terabox",
    )
    expect(
        actual=environment["RCLONE_CONFIG_TERABOX_PYTHON_UPLOAD_THREADS"],
        expected="2",
    )
    expect(
        actual=environment["RCLONE_CONFIG_TERABOX_PYTHON_COOKIE"],
        expected="cookie",
    )
    expect(actual=provider.root, expected="root/dir")
    expect(actual=provider.executable, expected="/fake/rclone-extra")


def test_init_domain_parameter(monkeypatch: pytest.MonkeyPatch) -> None:
    """A ``domain`` parameter lands in the backend environment.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """
    monkeypatch.setattr(target=terabox, name="which", value=_found)
    provider: TeraBoxProvider = TeraBoxProvider(
        config=ProviderConfig(
            credential="x",
            parameters={"domain": "example.org"},
        ),
    )
    expect(
        actual=_environment(provider=provider)[
            "RCLONE_CONFIG_TERABOX_PYTHON_DOMAIN"
        ],
        expected="example.org",
    )


def test_remote_paths_validate_and_join(
    monkeypatch: pytest.MonkeyPatch,
    provider: TeraBoxProvider,
) -> None:
    """Unsafe paths raise; valid paths join under the remote root.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        provider: Configured provider fixture.

    """
    calls: list[tuple[str, ...]] = _stub_run(
        monkeypatch=monkeypatch,
        provider=provider,
    )
    provider.mkdir(path="a/b")
    provider.mkdir(path="c\\d\\")
    expect(actual=calls[0][1], expected="terabox_python:root/dir/a/b")
    expect(actual=calls[1][1], expected="terabox_python:root/dir/c/d")


def test_remote_paths_reject_unsafe(provider: TeraBoxProvider) -> None:
    """Traversal, absolute, and colon paths raise ``ValueError``.

    Args:
        provider: Configured provider fixture.

    """
    for bad in ("../x", "./x", "/abs", "a:b", "\\abs"):
        with pytest.raises(expected_exception=ValueError, match="Invalid"):
            provider.delete(path=bad)


def test_check_connection(
    monkeypatch: pytest.MonkeyPatch,
    provider: TeraBoxProvider,
) -> None:
    """Connection checks invoke ``lsf`` on the root remote.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        provider: Configured provider fixture.

    """
    calls: list[tuple[str, ...]] = _stub_run(
        monkeypatch=monkeypatch,
        provider=provider,
    )
    expect(actual=provider.check_connection(), expected=True)
    expect(actual=calls[0][0], expected="lsf")
    expect(actual=calls[0][1], expected="terabox_python:root/dir")


def test_quota_parses_integer_fields(
    monkeypatch: pytest.MonkeyPatch,
    provider: TeraBoxProvider,
) -> None:
    """Quota keeps only the integer-valued known fields.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        provider: Configured provider fixture.

    """
    _stub_run(
        monkeypatch=monkeypatch,
        provider=provider,
        stdout=dumps(
            obj={
                "total": 10,
                "used": 3,
                "free": 7,
                "other": "x",
                "trashed": 0.5,
            },
        ),
    )
    expect(
        actual=provider.quota(),
        expected={"total": 10, "used": 3, "free": 7},
    )


def test_quota_rejects_non_object(
    monkeypatch: pytest.MonkeyPatch,
    provider: TeraBoxProvider,
) -> None:
    """A non-object quota response raises ``TeraBoxError``.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        provider: Configured provider fixture.

    """
    _stub_run(monkeypatch=monkeypatch, provider=provider, stdout="[1]")
    with pytest.raises(expected_exception=TeraBoxError, match="quota"):
        provider.quota()


def test_ls_parses_entries(
    monkeypatch: pytest.MonkeyPatch,
    provider: TeraBoxProvider,
) -> None:
    """Listings decode every entry field with fallbacks.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        provider: Configured provider fixture.

    """
    calls: list[tuple[str, ...]] = _stub_run(
        monkeypatch=monkeypatch,
        provider=provider,
        stdout=dumps(
            obj=[
                {
                    "Path": "root/dir/a.txt",
                    "Name": "a.txt",
                    "Size": 5,
                    "IsDir": False,
                    "ModTime": "2026-01-01T00:00:00Z",
                },
                {"Path": "root/dir/sub", "Name": "sub", "IsDir": True},
                {"Path": "root/dir/odd", "Name": "odd", "Size": "x"},
            ],
        ),
    )
    entries: list[RemoteEntry] = provider.ls(path="", recursive=True)
    expect(actual=len(entries), expected=3)
    expect(actual=entries[0].size, expected=5)
    expect(actual=entries[0].modified, expected="2026-01-01T00:00:00Z")
    expect(actual=entries[1].is_dir, expected=True)
    expect(actual=entries[1].modified, expected=None)
    expect(actual=entries[2].size, expected=0)
    check(
        condition="--recursive" in calls[0],
        reason="recursive listing must forward the flag",
    )


def test_ls_rejects_malformed_responses(
    monkeypatch: pytest.MonkeyPatch,
    provider: TeraBoxProvider,
) -> None:
    """Non-list and non-object entry payloads raise ``TeraBoxError``.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        provider: Configured provider fixture.

    """
    _stub_run(monkeypatch=monkeypatch, provider=provider, stdout="{}")
    with pytest.raises(expected_exception=TeraBoxError, match="listing"):
        provider.ls()
    _stub_run(monkeypatch=monkeypatch, provider=provider, stdout="[5]")
    with pytest.raises(expected_exception=TeraBoxError, match="entry"):
        provider.ls()


def test_stat_decodes_entry(
    monkeypatch: pytest.MonkeyPatch,
    provider: TeraBoxProvider,
) -> None:
    """Stat returns the decoded entry with a path-derived name.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        provider: Configured provider fixture.

    """
    _stub_run(
        monkeypatch=monkeypatch,
        provider=provider,
        stdout=dumps(obj={"Path": "x", "IsDir": False, "Size": 9}),
    )
    entry: RemoteEntry = provider.stat(path="dir/file.bin")
    expect(actual=entry.name, expected="file.bin")
    expect(actual=entry.size, expected=9)
    expect(actual=entry.path, expected="dir/file.bin")
    _stub_run(monkeypatch=monkeypatch, provider=provider, stdout="[]")
    with pytest.raises(expected_exception=TeraBoxError, match="Invalid"):
        provider.stat(path="x")


def test_simple_verbs_forward_to_rclone(
    monkeypatch: pytest.MonkeyPatch,
    provider: TeraBoxProvider,
) -> None:
    """mkdir, move, copy, delete, and version use the right verbs.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        provider: Configured provider fixture.

    """
    calls: list[tuple[str, ...]] = _stub_run(
        monkeypatch=monkeypatch,
        provider=provider,
        stdout="v1.70.0\nextra",
    )
    provider.mkdir(path="a/b")
    provider.move(source="a", destination="b")
    provider.copy(source="a", destination="b")
    provider.delete(path="a")
    provider.delete(path="d", recursive=True)
    verbs: list[str] = [call[0] for call in calls]
    expect(
        actual=verbs,
        expected=["mkdir", "moveto", "copyto", "deletefile", "purge"],
    )
    expect(actual=provider.version(), expected="v1.70.0")


def test_delete_refuses_root(provider: TeraBoxProvider) -> None:
    """Deleting the configured remote root raises ``ValueError``.

    Args:
        provider: Configured provider fixture.

    """
    with pytest.raises(expected_exception=ValueError, match="root"):
        provider.delete(path="")


def test_upload_requires_existing_file(
    provider: TeraBoxProvider,
    tmp_path: Path,
) -> None:
    """Missing local sources raise ``FileNotFoundError``.

    Args:
        provider: Configured provider fixture.
        tmp_path: Pytest temporary directory.

    """
    with pytest.raises(expected_exception=FileNotFoundError, match="not"):
        provider.upload(source=tmp_path / "none.bin", destination="none.bin")


def test_upload_rejects_empty_file(
    provider: TeraBoxProvider,
    tmp_path: Path,
) -> None:
    """Empty sources violate the free-tier size rule.

    Args:
        provider: Configured provider fixture.
        tmp_path: Pytest temporary directory.

    """
    empty: Path = tmp_path / "empty.bin"
    empty.write_bytes(data=b"")
    with pytest.raises(expected_exception=ValueError, match="Free"):
        provider.upload(source=empty, destination="e.bin")


def test_upload_rejects_existing_remote(
    monkeypatch: pytest.MonkeyPatch,
    provider: TeraBoxProvider,
    tmp_path: Path,
) -> None:
    """An existing destination without overwrite raises ``FileExistsError``.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        provider: Configured provider fixture.
        tmp_path: Pytest temporary directory.

    """
    source: Path = tmp_path / "f.bin"
    source.write_bytes(data=b"data")
    monkeypatch.setattr(
        target=provider,
        name="stat",
        value=_stat_stub(name="f.bin", size=4, is_dir=False),
    )
    with pytest.raises(
        expected_exception=FileExistsError,
        match="already exists",
    ):
        provider.upload(source=source, destination="f.bin")


def test_upload_reraises_unrelated_stat_error(
    monkeypatch: pytest.MonkeyPatch,
    provider: TeraBoxProvider,
    tmp_path: Path,
) -> None:
    """Stat failures unrelated to a missing file propagate.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        provider: Configured provider fixture.
        tmp_path: Pytest temporary directory.

    """
    source: Path = tmp_path / "f.bin"
    source.write_bytes(data=b"data")

    def failing(*, path: str) -> RemoteEntry:
        """Raise an unrelated backend failure.

        Args:
            path: Ignored remote path.

        Returns:
            Never returns.

        Raises:
            TeraBoxError: Always, simulating a network failure.

        """
        del path
        msg: str = "connection reset"
        raise TeraBoxError(msg)

    monkeypatch.setattr(target=provider, name="stat", value=failing)
    with pytest.raises(expected_exception=TeraBoxError, match="reset"):
        provider.upload(source=source, destination="f.bin")


def test_upload_success(
    monkeypatch: pytest.MonkeyPatch,
    provider: TeraBoxProvider,
    tmp_path: Path,
) -> None:
    """A complete upload copies, verifies size, and returns the entry.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        provider: Configured provider fixture.
        tmp_path: Pytest temporary directory.

    """
    source: Path = tmp_path / "f.bin"
    source.write_bytes(data=b"data")
    calls: list[tuple[str, ...]] = _stub_run(
        monkeypatch=monkeypatch,
        provider=provider,
    )

    def stat(path: str) -> RemoteEntry:
        """Answer missing on the existence probe, found afterwards.

        Args:
            path: Remote path to describe.

        Returns:
            The uploaded entry metadata.

        Raises:
            TeraBoxError: On the pre-upload existence probe.

        """
        if not calls:
            msg: str = "file not found"
            raise TeraBoxError(msg)
        return RemoteEntry(path=path, name="f.bin", size=4, is_dir=False)

    monkeypatch.setattr(target=provider, name="stat", value=stat)
    entry: RemoteEntry = provider.upload(
        source=source,
        destination="dir/f.bin",
    )
    expect(actual=entry.size, expected=4)
    expect(actual=calls[0][0], expected="copyto")


def test_upload_size_mismatch(
    monkeypatch: pytest.MonkeyPatch,
    provider: TeraBoxProvider,
    tmp_path: Path,
) -> None:
    """A post-upload size mismatch raises ``TeraBoxError``.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        provider: Configured provider fixture.
        tmp_path: Pytest temporary directory.

    """
    source: Path = tmp_path / "f.bin"
    source.write_bytes(data=b"data")
    _stub_run(monkeypatch=monkeypatch, provider=provider)

    def stat(path: str) -> RemoteEntry:
        """Report a wrong post-upload size.

        Args:
            path: Remote path to describe.

        Returns:
            Entry metadata with a mismatched size.

        """
        return RemoteEntry(path=path, name="f.bin", size=99, is_dir=False)

    monkeypatch.setattr(target=provider, name="stat", value=stat)
    with pytest.raises(expected_exception=TeraBoxError, match="mismatch"):
        provider.upload(source=source, destination="f.bin", overwrite=True)


def test_download_rejects_existing_target(
    provider: TeraBoxProvider,
    tmp_path: Path,
) -> None:
    """An existing target without overwrite raises ``FileExistsError``.

    Args:
        provider: Configured provider fixture.
        tmp_path: Pytest temporary directory.

    """
    target: Path = tmp_path / "here.bin"
    target.write_bytes(data=b"x")
    with pytest.raises(
        expected_exception=FileExistsError,
        match="already exists",
    ):
        provider.download(source="r.bin", destination=target)


def test_download_rejects_directory_source(
    monkeypatch: pytest.MonkeyPatch,
    provider: TeraBoxProvider,
    tmp_path: Path,
) -> None:
    """A directory source raises ``TeraBoxError``.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        provider: Configured provider fixture.
        tmp_path: Pytest temporary directory.

    """
    monkeypatch.setattr(
        target=provider,
        name="stat",
        value=_stat_stub(name="d", size=0, is_dir=True),
    )
    with pytest.raises(expected_exception=TeraBoxError, match="file"):
        provider.download(source="d", destination=tmp_path / "d")


def test_download_success(
    monkeypatch: pytest.MonkeyPatch,
    provider: TeraBoxProvider,
    tmp_path: Path,
) -> None:
    """A complete download verifies size and returns the local path.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        provider: Configured provider fixture.
        tmp_path: Pytest temporary directory.

    """
    target: Path = tmp_path / "out" / "f.bin"
    monkeypatch.setattr(
        target=provider,
        name="stat",
        value=_stat_stub(name="f.bin", size=4, is_dir=False),
    )

    def fake(
        *args: str,
        progress: Callable[[TransferProgress], None] | None = None,
    ) -> str:
        """Write the expected payload to the destination argument.

        Args:
            *args: rclone arguments; the third holds the local path.
            progress: Ignored progress callback.

        Returns:
            Empty output.

        """
        del progress
        Path(args[2]).write_bytes(data=b"data")
        return ""

    monkeypatch.setattr(target=provider, name="_run", value=fake)
    result: Path = provider.download(source="r/f.bin", destination=target)
    expect(actual=result, expected=target)


def test_upload_directory_checks_members(
    monkeypatch: pytest.MonkeyPatch,
    provider: TeraBoxProvider,
    tmp_path: Path,
) -> None:
    """Oversized members and missing dirs raise before any transfer.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        provider: Configured provider fixture.
        tmp_path: Pytest temporary directory.

    """
    with pytest.raises(
        expected_exception=NotADirectoryError,
        match="not found",
    ):
        provider.upload_directory(source=tmp_path / "none", destination="d")
    big: Path = tmp_path / "big"
    big.mkdir()
    (big / "empty.bin").write_bytes(data=b"")
    with pytest.raises(expected_exception=ValueError, match="size"):
        provider.upload_directory(source=big, destination="d")
    calls: list[tuple[str, ...]] = _stub_run(
        monkeypatch=monkeypatch,
        provider=provider,
    )
    (big / "empty.bin").unlink()
    (big / "ok.bin").write_bytes(data=b"ok")
    provider.upload_directory(source=big, destination="d")
    expect(actual=calls[0][0], expected="copy")


def test_download_directory_runs_copy(
    monkeypatch: pytest.MonkeyPatch,
    provider: TeraBoxProvider,
    tmp_path: Path,
) -> None:
    """Directory downloads create the target and run ``copy``.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        provider: Configured provider fixture.
        tmp_path: Pytest temporary directory.

    """
    calls: list[tuple[str, ...]] = _stub_run(
        monkeypatch=monkeypatch,
        provider=provider,
    )
    target: Path = provider.download_directory(
        source="remote/d",
        destination=tmp_path / "nested" / "d",
    )
    expect(actual=calls[0][0], expected="copy")
    check(condition=target.is_dir(), reason="target directory must exist")


def test_run_simple_success_and_failure(
    monkeypatch: pytest.MonkeyPatch,
    provider: TeraBoxProvider,
) -> None:
    """Runs return stdout and raise on non-zero exits.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        provider: Configured provider fixture.

    """
    outcomes: list[CompletedProcess[str]] = [
        CompletedProcess(args=[], returncode=0, stdout="ok", stderr=""),
        CompletedProcess(args=[], returncode=7, stdout="", stderr="bad"),
    ]

    def pop(**_kwargs: object) -> CompletedProcess[str]:
        """Return the next scripted outcome.

        Args:
            **_kwargs: Ignored call arguments.

        Returns:
            Scripted completed process.

        """
        return outcomes.pop(0)

    monkeypatch.setattr(target=terabox, name="run", value=pop)
    expect(actual=provider.version(), expected="ok")
    with pytest.raises(expected_exception=TeraBoxError, match="exit 7"):
        provider.version()


def test_run_simple_timeout(
    monkeypatch: pytest.MonkeyPatch,
    provider: TeraBoxProvider,
) -> None:
    """Timeouts translate into ``TeraBoxError``.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        provider: Configured provider fixture.

    """

    def timeout(**kwargs: object) -> CompletedProcess[str]:
        """Raise the subprocess timeout.

        Args:
            **kwargs: Ignored call arguments.

        Returns:
            Never returns.

        Raises:
            TimeoutExpired: Always.

        """
        del kwargs
        raise TimeoutExpired(cmd="x", timeout=1)

    monkeypatch.setattr(target=terabox, name="run", value=timeout)
    with pytest.raises(expected_exception=TeraBoxError, match="timed out"):
        provider.version()


def test_run_progress_reports_stats(
    monkeypatch: pytest.MonkeyPatch,
    provider: TeraBoxProvider,
    tmp_path: Path,
) -> None:
    """Progress runs stream stderr stats into the callback.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        provider: Configured provider fixture.
        tmp_path: Pytest temporary directory.

    """

    def fake(**kwargs: object) -> CompletedProcess[str]:
        """Emit noise plus one stats record to the stderr pipe.

        Args:
            **kwargs: Call arguments; ``stderr`` is the write fd.

        Returns:
            Successful completed process.

        Raises:
            TypeError: If the pipe descriptor is not an integer.

        """
        descriptor: object = kwargs["stderr"]
        if not isinstance(descriptor, int):
            msg: str = "stderr must be a file descriptor"
            raise TypeError(msg)
        write(descriptor, b"noise\n{}\n")
        write(
            descriptor,
            dumps(
                obj={
                    "stats": {
                        "bytes": 10,
                        "totalBytes": 20,
                        "speed": "fast",
                        "elapsedTime": 2.0,
                        "errors": 0,
                        "transferring": [
                            {
                                "name": "f",
                                "size": 20,
                                "bytes": 10,
                                "speed": 5.0,
                            },
                            {"size": 3},
                            "noise",
                        ],
                    },
                },
            ).encode()
            + b"\n",
        )
        return CompletedProcess(
            args=["x"],
            returncode=0,
            stdout="done",
            stderr="",
        )

    monkeypatch.setattr(target=terabox, name="run", value=fake)
    source: Path = tmp_path / "d"
    source.mkdir()
    (source / "f.bin").write_bytes(data=b"f")
    seen: list[TransferProgress] = []
    provider.upload_directory(
        source=source,
        destination="remote/d",
        progress=seen.append,
    )
    expect(actual=len(seen), expected=1)
    expect(actual=seen[0].transferred, expected=10)
    expect(actual=seen[0].percent, expected=50.0)
    expect(actual=seen[0].speed, expected=0.0)
    expect(actual=seen[0].transferring, expected=3)
    expect(actual=len(seen[0].files), expected=1)
    expect(actual=seen[0].files[0].name, expected="f")
    expect(actual=seen[0].files[0].done, expected=10)
    expect(actual=seen[0].files[0].speed, expected=5.0)


def test_run_progress_failure_and_timeout(
    monkeypatch: pytest.MonkeyPatch,
    provider: TeraBoxProvider,
    tmp_path: Path,
) -> None:
    """Progress failures and timeouts raise ``TeraBoxError``.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        provider: Configured provider fixture.
        tmp_path: Pytest temporary directory.

    """
    outcomes: list[CompletedProcess[str] | TimeoutExpired] = [
        CompletedProcess(args=[], returncode=3, stdout="", stderr=""),
        TimeoutExpired(cmd="x", timeout=1),
    ]

    def fake(**kwargs: object) -> CompletedProcess[str]:
        """Pop the scripted outcome for each run.

        Args:
            **kwargs: Call arguments.

        Returns:
            Scripted completed process.

        """
        del kwargs
        outcome: CompletedProcess[str] | TimeoutExpired = outcomes.pop(0)
        if isinstance(outcome, CompletedProcess):
            return outcome
        raise outcome

    monkeypatch.setattr(target=terabox, name="run", value=fake)
    source: Path = tmp_path / "d"
    source.mkdir()
    (source / "f.bin").write_bytes(data=b"f")
    with pytest.raises(expected_exception=TeraBoxError, match="exit 3"):
        provider.upload_directory(
            source=source,
            destination="d",
            progress=lambda _u: None,
        )
    with pytest.raises(expected_exception=TeraBoxError, match="timed out"):
        provider.upload_directory(
            source=source,
            destination="d",
            progress=lambda _u: None,
        )


def test_provider_is_registered(provider: TeraBoxProvider) -> None:
    """The backend registers itself and satisfies the abstract contract.

    Args:
        provider: Configured provider fixture.

    """
    check(
        condition=StorageProvider in type(provider).__mro__,
        reason="TeraBoxProvider must satisfy StorageProvider",
    )
    check(
        condition=TeraBoxError.__base__ is StorageError,
        reason="TeraBoxError must subclass StorageError",
    )
