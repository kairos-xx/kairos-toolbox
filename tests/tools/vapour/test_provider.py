# Copyright (c) 2026 Project contributors.
"""Tests for the vapour provider-neutral abstraction layer."""

from __future__ import annotations

from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, ClassVar

import pytest
from vapour import terabox
from vapour.provider import (
    ProviderConfig,
    ProviderOptions,
    RemoteEntry,
    StorageError,
    StorageProvider,
    TransferProgress,
    create_provider,
    provider_names,
    register_provider,
)

from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from collections.abc import Callable


class FakeProvider(StorageProvider):
    """Minimal concrete provider used to exercise the registry.

    Attributes:
        name: Registered provider name, ``fake``.

    """

    name: ClassVar[str] = "fake"

    def check_connection(self) -> bool:
        """Report the fake backend as reachable.

        Returns:
            Always True.

        """
        return True

    def quota(self) -> dict[str, int]:
        """Return a fixed fake quota.

        Returns:
            Fixed quota mapping.

        """
        return {"total": 1}

    def ls(
        self,
        path: str = "",
        *,
        recursive: bool = False,
    ) -> list[RemoteEntry]:
        """Return no entries.

        Args:
            path: Ignored remote directory.
            recursive: Ignored traversal flag.

        Returns:
            Empty entry list.

        """
        del path
        del recursive
        return []

    def stat(self, path: str) -> RemoteEntry:
        """Return a fixed fake entry.

        Args:
            path: Remote path to describe.

        Returns:
            Fixed entry metadata.

        """
        return RemoteEntry(path=path, name=path, size=0, is_dir=False)

    def mkdir(self, path: str) -> None:
        """Accept directory creation silently.

        Args:
            path: Ignored directory path.

        """

    def upload(
        self,
        source: str | Path,
        destination: str,
        *,
        overwrite: bool = False,
        progress: Callable[[TransferProgress], None] | None = None,
    ) -> RemoteEntry:
        """Pretend to upload a file.

        Args:
            source: Ignored local file.
            destination: Remote path echoed in the result.
            overwrite: Ignored overwrite flag.
            progress: Ignored progress callback.

        Returns:
            Fixed entry metadata.

        """
        del source
        del overwrite
        del progress
        return RemoteEntry(
            path=destination,
            name=destination,
            size=0,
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
        """Pretend to download a file.

        Args:
            source: Ignored remote path.
            destination: Local path echoed back.
            overwrite: Ignored overwrite flag.
            progress: Ignored progress callback.

        Returns:
            The destination argument unchanged.

        """
        del source
        del overwrite
        del progress
        return Path(destination)

    def upload_directory(
        self,
        source: str | Path,
        destination: str,
        *,
        progress: Callable[[TransferProgress], None] | None = None,
    ) -> None:
        """Pretend to upload a directory.

        Args:
            source: Ignored local directory.
            destination: Ignored remote directory.
            progress: Ignored progress callback.

        """

    def download_directory(
        self,
        source: str,
        destination: str | Path,
        *,
        progress: Callable[[TransferProgress], None] | None = None,
    ) -> Path:
        """Pretend to download a directory.

        Args:
            source: Ignored remote directory.
            destination: Local path echoed back.
            progress: Ignored progress callback.

        Returns:
            The destination argument unchanged.

        """
        del source
        del progress
        return Path(destination)

    def move(self, source: str, destination: str) -> None:
        """Accept a move silently.

        Args:
            source: Ignored source.
            destination: Ignored destination.

        """

    def copy(self, source: str, destination: str) -> None:
        """Accept a copy silently.

        Args:
            source: Ignored source.
            destination: Ignored destination.

        """

    def delete(self, path: str, *, recursive: bool = False) -> None:
        """Accept a deletion silently.

        Args:
            path: Ignored remote path.
            recursive: Ignored recursive flag.

        """

    def version(self) -> str:
        """Return a fixed backend version.

        Returns:
            Fixed version string.

        """
        return "fake 1.0"


if "fake" not in provider_names():
    register_provider(provider=FakeProvider)


def test_remote_entry_defaults() -> None:
    """Entries default ``modified`` to None."""
    entry: RemoteEntry = RemoteEntry(
        path="a/b.txt",
        name="b.txt",
        size=3,
        is_dir=False,
    )
    expect(actual=entry.modified, expected=None)
    expect(actual=entry.size, expected=3)


def test_transfer_progress_percent() -> None:
    """Percent caps at 100 and survives a zero total."""
    empty: TransferProgress = TransferProgress(
        transferred=5,
        total=0,
        speed=0.0,
        elapsed=0.0,
        errors=0,
        transferring=0,
    )
    expect(actual=empty.percent, expected=0.0)
    half: TransferProgress = TransferProgress(
        transferred=50,
        total=100,
        speed=1.0,
        elapsed=1.0,
        errors=0,
        transferring=1,
    )
    expect(actual=half.percent, expected=50.0)
    over: TransferProgress = TransferProgress(
        transferred=250,
        total=100,
        speed=1.0,
        elapsed=1.0,
        errors=0,
        transferring=1,
    )
    expect(actual=over.percent, expected=100.0)


def test_provider_config_defaults() -> None:
    """Config carries neutral defaults and mutable parameter bags."""
    config: ProviderConfig = ProviderConfig()
    expect(actual=config.credential, expected="")
    expect(actual=config.root, expected="")
    expect(actual=config.executable, expected="")
    expect(actual=config.options.retries, expected=3)
    expect(actual=config.options.timeout, expected=None)
    expect(actual=config.parameters, expected={})
    tuned: ProviderConfig = ProviderConfig(
        credential="secret",
        root="root/dir",
        executable="/x/tool",
        options=ProviderOptions(timeout=5.0, retries=9),
        parameters={"domain": "example.org"},
    )
    expect(actual=tuned.parameters["domain"], expected="example.org")
    expect(actual=tuned.options.retries, expected=9)


def test_register_provider_returns_class() -> None:
    """Registration returns the class, enabling decorator use."""

    class SecondFake(FakeProvider):
        """Variant fake with a distinct registry name."""

        name: ClassVar[str] = "fake-second"

    expect(actual=register_provider(provider=SecondFake), expected=SecondFake)


def test_register_provider_rejects_duplicates() -> None:
    """Registering an existing name raises ``ValueError``."""
    with pytest.raises(expected_exception=ValueError, match="fake"):
        register_provider(provider=FakeProvider)


def test_create_provider_registered() -> None:
    """Creation builds the registered class with the given config."""
    config: ProviderConfig = ProviderConfig(root="base")
    provider: StorageProvider = create_provider(name="fake", config=config)
    check(
        condition=isinstance(provider, FakeProvider),
        reason="create_provider must build the registered class",
    )
    expect(actual=provider.config.root, expected="base")
    default: StorageProvider = create_provider(name="fake")
    expect(actual=default.config.root, expected="")


def test_create_provider_unknown() -> None:
    """Unknown names raise ``StorageError`` naming the available set."""
    with pytest.raises(expected_exception=StorageError, match="Unknown"):
        create_provider(name="no-such-backend")


def test_provider_names_sorted() -> None:
    """``provider_names`` returns a sorted name list."""
    names: list[str] = provider_names()
    check(
        condition=names == sorted(names) and "fake" in names,
        reason="provider_names must be sorted and contain the fake",
    )


def test_storage_provider_stores_config() -> None:
    """The base constructor records the given configuration."""
    provider: FakeProvider = FakeProvider(config=ProviderConfig(root="area"))
    expect(actual=provider.config.root, expected="area")


def test_abstract_method_bodies_are_inert() -> None:
    """Every abstract stub executes to an inert ``None`` body."""
    fake: FakeProvider = FakeProvider(config=ProviderConfig())
    calls: list[object] = [
        StorageProvider.check_connection(self=fake),
        StorageProvider.quota(self=fake),
        StorageProvider.ls(self=fake, path="x"),
        StorageProvider.stat(self=fake, path="x"),
        StorageProvider.mkdir(self=fake, path="x"),
        StorageProvider.upload(self=fake, source="a", destination="b"),
        StorageProvider.download(self=fake, source="a", destination="b"),
        StorageProvider.upload_directory(
            self=fake,
            source="a",
            destination="b",
        ),
        StorageProvider.download_directory(
            self=fake,
            source="a",
            destination="b",
        ),
        StorageProvider.move(self=fake, source="a", destination="b"),
        StorageProvider.copy(self=fake, source="a", destination="b"),
        StorageProvider.delete(self=fake, path="a"),
        StorageProvider.version(self=fake),
    ]
    check(
        condition=all(call is None for call in calls),
        reason="abstract method bodies must stay inert",
    )


def test_storage_error_is_runtime_error() -> None:
    """Storage failures surface as ``RuntimeError`` subclasses."""
    check(
        condition=StorageError.__base__ is RuntimeError,
        reason="StorageError must subclass RuntimeError",
    )


def test_lazy_provider_loading_resolves_terabox(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``create_provider('terabox')`` resolves through the bundled module.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """

    def resolved(cmd: str) -> str:
        """Return a fake executable path.

        Args:
            cmd: Executable name queried.

        Returns:
            Fake resolved path.

        """
        return f"/fake/{cmd}"

    monkeypatch.setattr(target=terabox, name="which", value=resolved)
    provider: StorageProvider = create_provider(
        name="terabox",
        config=ProviderConfig(credential="x"),
    )
    check(
        condition=provider.name == "terabox",
        reason="the terabox backend must resolve by name",
    )


def test_package_lazy_exports() -> None:
    """Package attributes resolve through the lazy export map."""
    package: ModuleType = import_module(name="vapour")
    expect(actual=package.format_bytes(value=1), expected="1.0 B")
    check(
        condition=isinstance(getattr(package, "terabox", None), ModuleType),
        reason="the bundled terabox submodule must resolve lazily",
    )
    check(
        condition=set(package.__all__)
        == {"__version__", "terabox"} | set(package.Constants.exports),
        reason="__all__ must advertise exactly the lazy exports",
    )
    dirnames: list[str] = list(package.__dir__())
    check(
        condition=len(dirnames) == len(set(dirnames)),
        reason="__dir__ must not repeat resolved names",
    )
    with pytest.raises(
        expected_exception=AttributeError,
        match="no attribute",
    ):
        _ = package.nonexistent
