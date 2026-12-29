"""Provider-neutral remote storage abstraction for Vapour.

The abstract layer owns the shared vocabulary — entries, progress snapshots,
errors, construction settings, and the provider registry. Each backend is an
independent module defining a :class:`StorageProvider` subclass registered
under a short name; ``vapour.terabox`` is the bundled implementation.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from importlib import import_module
from typing import TYPE_CHECKING, ClassVar, Final, final

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


@dataclass(frozen=True, slots=True, kw_only=True)
class RemoteEntry:
    """Represent one file or directory on remote storage.

    Attributes:
        path: Path relative to the configured remote root.
        name: Filename or directory name.
        size: File size in bytes, or zero for directories.
        is_dir: Whether the entry is a directory.
        modified: Modification timestamp, if supplied by the backend.

    """

    path: str
    name: str
    size: int
    is_dir: bool
    modified: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class FileTransfer:
    """Represent one file moving inside a transfer batch.

    Attributes:
        name: Display label reported by the backend.
        size: Total file bytes, or zero when unknown.
        done: Bytes transferred so far.
        speed: Current per-file speed in bytes per second.

    """

    name: str
    size: int
    done: int
    speed: float


@dataclass(frozen=True, slots=True, kw_only=True)
class TransferProgress:
    """Represent one transfer statistics snapshot.

    Attributes:
        transferred: Bytes transferred so far.
        total: Total bytes scheduled for transfer.
        speed: Current transfer speed in bytes per second.
        elapsed: Elapsed transfer time in seconds.
        errors: Number of transfer errors reported.
        transferring: Number of active file transfers.
        files: Per-file transfer detail when the backend reports it.

    """

    transferred: int
    total: int
    speed: float
    elapsed: float
    errors: int
    transferring: int
    files: tuple[FileTransfer, ...] = ()

    @property
    def percent(self) -> float:
        """Return transfer completion percentage.

        Returns:
            Percentage in the inclusive range 0-100.

        """
        return (
            min(100.0, 100.0 * self.transferred / self.total)
            if self.total
            else 0.0
        )


class StorageError(RuntimeError):
    """Indicate a failed remote storage operation."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ProviderOptions:
    """Share tuning knobs across every provider.

    Attributes:
        timeout: Maximum seconds for each operation; None means unlimited.
        retries: Number of transfer retries.
        transfers: Concurrent file transfers.
        checkers: Concurrent remote metadata checks.

    """

    timeout: float | None = None
    retries: int = 3
    transfers: int = 2
    checkers: int = 4


@dataclass(frozen=True, slots=True, kw_only=True)
class ProviderConfig:
    """Collect provider-neutral construction settings.

    Attributes:
        credential: Session credential, or empty for provider-specific
            lookup such as an environment variable.
        root: Remote directory prefix applied to every operation.
        executable: Backend helper executable, or empty for the provider
            default.
        options: Tuning parameters shared by all providers.
        parameters: Provider-specific string settings, for example
            ``upload_threads`` or ``domain``.

    """

    credential: str = ""
    root: str = ""
    executable: str = ""
    options: ProviderOptions = field(default_factory=ProviderOptions)
    parameters: dict[str, str] = field(default_factory=dict)


class StorageProvider(ABC):
    """Define the uniform remote-storage contract each backend implements.

    Attributes:
        name: Registered provider name shared by every instance.
        config: Construction settings supplied at initialization.

    """

    name: ClassVar[str]
    config: ProviderConfig

    def __init__(self, *, config: ProviderConfig) -> None:
        """Store the construction settings for the provider.

        Args:
            config: Provider-neutral construction settings.

        """
        self.config = config

    @abstractmethod
    def check_connection(self) -> bool:
        """Check that the configured backend can access the account.

        Returns:
            True if the account is accessible.

        Raises:
            StorageError: If authentication or network access fails.

        """

    @abstractmethod
    def quota(self) -> dict[str, int]:
        """Return total, used, and available remote storage.

        Returns:
            Dictionary containing quota values in bytes.

        Raises:
            StorageError: If quota retrieval fails.

        """

    @abstractmethod
    def ls(
        self,
        path: str = "",
        *,
        recursive: bool = False,
    ) -> list[RemoteEntry]:
        """List files and folders in a remote directory.

        Args:
            path: Remote directory to inspect.
            recursive: Whether to traverse subdirectories.

        Returns:
            Remote file and directory entries.

        Raises:
            StorageError: If the listing fails or is malformed.

        """

    @abstractmethod
    def stat(self, path: str) -> RemoteEntry:
        """Retrieve metadata for one remote file or directory.

        Args:
            path: Remote file or directory path.

        Returns:
            Remote entry metadata.

        Raises:
            StorageError: If the remote entry cannot be inspected.

        """

    @abstractmethod
    def mkdir(self, path: str) -> None:
        """Create a remote directory and its missing parents.

        Args:
            path: Directory to create.

        Raises:
            StorageError: If creation fails.

        """

    @abstractmethod
    def upload(
        self,
        source: str | Path,
        destination: str,
        *,
        overwrite: bool = False,
        progress: Callable[[TransferProgress], None] | None = None,
    ) -> RemoteEntry:
        """Upload one local file with the backend's retry behavior.

        Args:
            source: Existing local file.
            destination: Full remote file path, including filename.
            overwrite: Whether an existing destination may be replaced.
            progress: Optional transfer progress callback.

        Returns:
            Metadata of the uploaded remote file.

        Raises:
            OSError: If the local source does not exist.
            ValueError: If the source violates provider limits.
            StorageError: If the transfer or verification fails.

        """

    @abstractmethod
    def download(
        self,
        source: str,
        destination: str | Path,
        *,
        overwrite: bool = False,
        progress: Callable[[TransferProgress], None] | None = None,
    ) -> Path:
        """Download one remote file to a local path.

        Args:
            source: Remote file path.
            destination: Local output filename.
            overwrite: Whether an existing local file may be replaced.
            progress: Optional transfer progress callback.

        Returns:
            Local downloaded file path.

        Raises:
            OSError: If the destination exists and overwrite is false.
            StorageError: If transfer or size verification fails.

        """

    @abstractmethod
    def upload_directory(
        self,
        source: str | Path,
        destination: str,
        *,
        progress: Callable[[TransferProgress], None] | None = None,
    ) -> None:
        """Copy a local directory to remote storage without deletions.

        Args:
            source: Existing local directory.
            destination: Remote destination directory.
            progress: Optional transfer progress callback.

        Raises:
            OSError: If the local directory does not exist.
            ValueError: If a contained file violates provider limits.
            StorageError: If the transfer fails.

        """

    @abstractmethod
    def download_directory(
        self,
        source: str,
        destination: str | Path,
        *,
        progress: Callable[[TransferProgress], None] | None = None,
    ) -> Path:
        """Copy a remote directory locally without deleting local files.

        Args:
            source: Remote source directory.
            destination: Local destination directory.
            progress: Optional transfer progress callback.

        Returns:
            Local destination directory.

        Raises:
            StorageError: If the transfer fails.

        """

    @abstractmethod
    def move(self, source: str, destination: str) -> None:
        """Move or rename a remote file.

        Args:
            source: Existing remote file.
            destination: Destination remote file path.

        Raises:
            StorageError: If the move fails.

        """

    @abstractmethod
    def copy(self, source: str, destination: str) -> None:
        """Copy a file within the remote storage.

        Args:
            source: Existing remote file.
            destination: Destination remote file path.

        Raises:
            StorageError: If the copy fails.

        """

    @abstractmethod
    def delete(self, path: str, *, recursive: bool = False) -> None:
        """Delete a remote file or directory.

        Args:
            path: Remote path to delete.
            recursive: Whether to delete a directory and all its contents.

        Raises:
            ValueError: If asked to delete the configured remote root.
            StorageError: If deletion fails.

        """

    @abstractmethod
    def version(self) -> str:
        """Return the installed backend version.

        Returns:
            Version information reported by the backend.

        Raises:
            StorageError: If the version cannot be determined.

        """


@final
class Constants:
    """Group module-level constants.

    Attributes:
        providers: Grouped module constant.
        bundled: Grouped module constant.

    """

    providers: Final[dict[str, type[StorageProvider]]] = {}
    bundled: Final[frozenset[str]] = frozenset({"terabox"})


def register_provider[ProviderT: StorageProvider](
    provider: type[ProviderT],
) -> type[ProviderT]:
    """Register a provider class under its ``name``.

    Args:
        provider: Concrete ``StorageProvider`` subclass.

    Returns:
        The same class, so the call works as a decorator.

    Raises:
        ValueError: If another provider already owns the name.

    """
    if provider.name in Constants.providers:
        msg: str = f"Provider name already registered: {provider.name}"
        raise ValueError(msg)
    Constants.providers[provider.name] = provider
    return provider


def provider_names() -> list[str]:
    """Return the registered and bundled provider names.

    Returns:
        Sorted provider names registered now or bundled with the package.

    """
    return sorted(set(Constants.providers) | Constants.bundled)


def create_provider(
    name: str,
    *,
    config: ProviderConfig | None = None,
) -> StorageProvider:
    """Build the provider registered under ``name``.

    Provider modules load lazily: the first lookup for ``name`` imports
    ``vapour.<name>`` when the registry does not already know it.

    Args:
        name: Registered provider name such as ``terabox``.
        config: Construction settings, or None for the defaults.

    Returns:
        Configured provider instance.

    Raises:
        StorageError: If no provider owns the name.

    """
    if name not in Constants.providers:
        try:
            import_module(name=f".{name}", package=__package__)
        except ModuleNotFoundError as exc:
            if exc.name != f"{__package__}.{name}":
                raise
    provider: type[StorageProvider] | None = Constants.providers.get(name)
    if provider is None:
        known: str = ", ".join(provider_names()) or "none"
        msg: str = f"Unknown storage provider: {name} (available: {known})"
        raise StorageError(msg)
    return provider(config=config or ProviderConfig())
