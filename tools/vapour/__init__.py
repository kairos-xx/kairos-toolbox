"""Vapour public API: pluggable remote storage management.

The abstract layer in :mod:`vapour.provider` defines the contract; each
backend is an independent provider module loaded on first use. Symbols
resolve lazily so sibling tools inside the source tree can import
submodules such as ``tools.vapour.progress`` without requiring the
installed ``vapour`` distribution.
"""

from __future__ import annotations

from importlib import import_module
from types import FunctionType
from typing import TYPE_CHECKING, Final, cast, final

if TYPE_CHECKING:
    from types import ModuleType

    from .progress import (
        AnsiProgressRenderer,
        DashboardStyle,
        LineProgressRenderer,
        ProgressRenderer,
        ProgressTrack,
        RenderBoard,
        TransferJob,
        TransferWorker,
        format_bytes,
        format_duration,
        format_speed,
        widths_for,
    )
    from .provider import (
        FileTransfer,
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
    from .terabox import TeraBoxError, TeraBoxProvider
type _PublicAttribute = (
    type[
        AnsiProgressRenderer
        | DashboardStyle
        | FileTransfer
        | LineProgressRenderer
        | ProgressRenderer
        | ProgressTrack
        | ProviderConfig
        | ProviderOptions
        | RemoteEntry
        | RenderBoard
        | StorageError
        | StorageProvider
        | TeraBoxError
        | TeraBoxProvider
        | TransferJob
        | TransferProgress
        | TransferWorker[ProgressTrack]
    ]
    | FunctionType
    | ModuleType
)
__version__: Final[str] = "0.2.0"


@final
class Constants:
    """Group module-level constants.

    Attributes:
        exports: Grouped module constant.

    """

    exports: Final[dict[str, str]] = {
        "AnsiProgressRenderer": ".progress",
        "DashboardStyle": ".progress",
        "FileTransfer": ".provider",
        "LineProgressRenderer": ".progress",
        "ProgressRenderer": ".progress",
        "ProgressTrack": ".progress",
        "ProviderConfig": ".provider",
        "ProviderOptions": ".provider",
        "RemoteEntry": ".provider",
        "RenderBoard": ".progress",
        "StorageError": ".provider",
        "StorageProvider": ".provider",
        "TeraBoxError": ".terabox",
        "TeraBoxProvider": ".terabox",
        "TransferJob": ".progress",
        "TransferProgress": ".provider",
        "TransferWorker": ".progress",
        "create_provider": ".provider",
        "format_bytes": ".progress",
        "format_duration": ".progress",
        "format_speed": ".progress",
        "provider_names": ".provider",
        "register_provider": ".provider",
        "widths_for": ".progress",
    }


__all__: list[str] = [
    "AnsiProgressRenderer",
    "DashboardStyle",
    "FileTransfer",
    "LineProgressRenderer",
    "ProgressRenderer",
    "ProgressTrack",
    "ProviderConfig",
    "ProviderOptions",
    "RemoteEntry",
    "RenderBoard",
    "StorageError",
    "StorageProvider",
    "TeraBoxError",
    "TeraBoxProvider",
    "TransferJob",
    "TransferProgress",
    "TransferWorker",
    "__version__",
    "create_provider",
    "format_bytes",
    "format_duration",
    "format_speed",
    "provider_names",
    "register_provider",
    "terabox",
    "widths_for",
]


def __getattr__(name: str) -> _PublicAttribute:
    """Resolve one public symbol from its backing submodule.

    Args:
        name: Public attribute requested on the package.

    Returns:
        The resolved symbol.

    Raises:
        AttributeError: If the name is not exported.

    """
    module_name: str | None = Constants.exports.get(name)
    if module_name is None:
        if name != "terabox":
            msg: str = f"module {__name__!r} has no attribute {name!r}"
            raise AttributeError(msg)
        module: ModuleType = import_module(name=f".{name}", package=__name__)
        globals()[name] = module
        return module
    value: _PublicAttribute = cast(
        typ="_PublicAttribute",
        val=getattr(import_module(name=module_name, package=__name__), name),
    )
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    """List public package attributes including lazy exports.

    Returns:
        Sorted attribute names.

    """
    return sorted(set(globals()) | set(Constants.exports))
