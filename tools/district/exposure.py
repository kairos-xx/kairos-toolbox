# Copyright (c) 2026 Project contributors.
"""Optional public exposure of the web dashboard through a managed charter.

The charter mechanics live in the standalone ``tools.charter`` package,
which District declares as an installer dependency. This module keeps it
out of the import graph until a public backend is selected, so direct-only
use does not initialize tunnel machinery.

Exposure choices are layered: built-in defaults, then the
``[tool.charter]`` table of the nearest ``pyproject.toml`` (a table the
self-contained charter tool also owns), then explicit overrides (the CLI
applies its flags this way). Backend mechanics such as executable paths
and timeouts are configured through the same table.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from importlib import import_module
from pathlib import Path
from tomllib import load as _toml_load
from typing import TYPE_CHECKING, Final, Protocol, cast

if TYPE_CHECKING:
    from collections.abc import Mapping
    from types import ModuleType

    from _typeshed import DataclassInstance
type Scalar = str | int | float | bool | None
type SettingValue = Scalar | list[SettingValue] | dict[str, SettingValue]
type SettingTable = dict[str, SettingValue]


class ExposureError(RuntimeError):
    """Public exposure of the web dashboard failed."""


class ExposureConstants:
    """Group public-exposure constants.

    Attributes:
        backends: Accepted ``--expose`` backend names: the charter
            backends (mirroring ``tools.charter.CharterConstants.backends``
            without importing the package) plus ``multitunnel``.
        keys: Accepted ``[tool.charter]`` keys.
        multitunnel: Backend name selecting a permanent multitunnel service.
        multitunnel_module: Module that reads multitunnel configuration.

    """

    backends: Final[frozenset[str]] = frozenset(
        {"direct", "ngrok", "pinggy", "tunnl", "runlocal", "multitunnel"},
    )
    keys: Final[frozenset[str]] = frozenset(
        {
            "backend",
            "ngrok_authtoken",
            "alias",
            "shorten",
            "multitunnel_config",
            "multitunnel_service",
        },
    )
    multitunnel: Final[str] = "multitunnel"
    multitunnel_module: Final[str] = "tools.charter.multitunnel.config"


class CharterHandle(Protocol):
    """The subset of ``tools.charter.Charter`` the dashboard needs.

    Attributes:
        public_url: Backend-assigned public HTTPS URL.

    """

    public_url: str

    def close(self) -> None:
        """Stop the charter backend process."""
        ...


class CharterSettings(Protocol):
    """The ``tools.charter.Settings`` attributes this module reads.

    Attributes:
        ngrok_authtoken: Configured ngrok account token, if any.

    """

    ngrok_authtoken: str | None


class MultitunnelService(Protocol):
    """The multitunnel service attributes this module reads.

    Attributes:
        name: Service name.
        public_url: Permanent HTTPS origin.
        upstream_port: Local port the gateway forwards to.

    """

    name: str
    public_url: str
    upstream_port: int


class MultitunnelConfig(Protocol):
    """The multitunnel configuration attributes this module reads.

    Attributes:
        services: Every configured service.

    """

    services: tuple[MultitunnelService, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class PublicEndpoint:
    """One running public endpoint for the dashboard.

    Attributes:
        url: Public URL to reach the dashboard, possibly shortened.
        charter_url: Backend-assigned URL before shortening.
        charter: Running charter; close it when the dashboard stops.

    """

    url: str
    charter_url: str
    charter: CharterHandle


@dataclass(frozen=True, slots=True, kw_only=True)
class Exposure:
    """Resolved public-exposure choices for ``district --web``.

    Attributes:
        backend: Charter backend: ``direct``, ``ngrok``, ``pinggy``,
            ``tunnl`` or ``runlocal``. ``direct`` disables exposure.
        ngrok_authtoken: ngrok account token; overrides
            ``[tool.charter]`` and the environment when set.
        alias: Requested short-link alias.
        shorten: Shorten the public URL through the configured shortener.
        multitunnel_config: multitunnel TOML file defining the service.
        multitunnel_service: Name of the permanent multitunnel service that
            publishes this host, so its public URL never changes.

    """

    backend: str = "direct"
    ngrok_authtoken: str | None = None
    alias: str | None = None
    shorten: bool = False
    multitunnel_config: str | None = None
    multitunnel_service: str | None = None


def discover_pyproject(*, start: Path) -> Path | None:
    """Return the nearest ``pyproject.toml`` at or above ``start``.

    Args:
        start: Directory or file to begin searching from.

    Returns:
        The discovered file, or ``None`` when none exists.

    """
    directory: Path = start if start.is_dir() else start.parent
    current: Path = directory.resolve()
    while True:
        candidate: Path = current / "pyproject.toml"
        if candidate.is_file():
            return candidate
        if current.parent == current:
            return None
        current = current.parent


def load_exposure(
    *,
    pyproject: Path | None = None,
    overrides: Mapping[str, SettingValue] | None = None,
) -> Exposure:
    """Resolve exposure choices from ``pyproject.toml`` and overrides.

    Reads the ``[tool.charter]`` table of the nearest ``pyproject.toml``
    (searched upward from the current directory), then applies non-``None``
    overrides on top.

    Args:
        pyproject: Explicit project file; discovered when omitted.
        overrides: Field-name overrides; ``None`` values are ignored.

    Returns:
        Resolved immutable exposure choices.

    Raises:
        ValueError: If an unknown key is present or ``backend`` names an
            unknown backend.
        TypeError: If ``[tool.charter]`` is not a table or a value has the
            wrong type.

    """
    raw: SettingTable = {}
    discovered: Path | None = pyproject or discover_pyproject(start=Path.cwd())
    if discovered is not None and discovered.is_file():
        raw.update(_project_values(pyproject=discovered))
    for name, value in (overrides or {}).items():
        if value is None:
            continue
        if name not in ExposureConstants.keys:
            msg: str = f"Unknown exposure setting: {name}"
            raise ValueError(msg)
        raw[name] = value
    return _exposure(raw=raw)


def _project_values(*, pyproject: Path) -> SettingTable:
    """Extract validated keys from ``[tool.charter]``.

    Args:
        pyproject: Project file to read.

    Returns:
        Field-name to raw value mapping.

    Raises:
        ValueError: If an unknown key is present.
        TypeError: If the table is not a table.

    """
    with pyproject.open(mode="rb") as stream:
        root: SettingTable = cast(typ="SettingTable", val=_toml_load(stream))
    tool: SettingValue = root.get("tool")
    if not isinstance(tool, dict):
        return {}
    charter: SettingValue = cast(typ="SettingTable", val=tool).get("charter")
    if charter is None:
        return {}
    if not isinstance(charter, dict):
        msg: str = "tool.charter must be a table."
        raise TypeError(msg)
    values: SettingTable = {}
    for key, value in charter.items():
        if key in ExposureConstants.keys:
            values[key] = value
    return values


def _exposure(*, raw: SettingTable) -> Exposure:
    """Build the resolved exposure choices from raw values.

    Args:
        raw: Merged settings table.

    Returns:
        Typed exposure choices.

    Raises:
        ValueError: If ``backend`` names an unknown backend.
        TypeError: If a value has the wrong type.

    """
    backend: str = _string(raw=raw, key="backend", default="direct")
    if backend not in ExposureConstants.backends:
        msg: str = "backend must be one of " + ", ".join(
            sorted(ExposureConstants.backends),
        )
        raise ValueError(msg)
    exposure: Exposure = Exposure(
        backend=backend,
        ngrok_authtoken=_optional_str(raw=raw, key="ngrok_authtoken"),
        alias=_optional_str(raw=raw, key="alias"),
        shorten=_boolean(raw=raw, key="shorten", default=False),
        multitunnel_config=_optional_str(raw=raw, key="multitunnel_config"),
        multitunnel_service=_optional_str(raw=raw, key="multitunnel_service"),
    )
    if backend == ExposureConstants.multitunnel and not (
        exposure.multitunnel_config and exposure.multitunnel_service
    ):
        msg = (
            "the multitunnel backend needs multitunnel_config and "
            "multitunnel_service"
        )
        raise ValueError(msg)
    return exposure


def _boolean(*, raw: SettingTable, key: str, default: bool) -> bool:
    """Return a boolean field or its default.

    Args:
        raw: Field values.
        key: Field name.
        default: Fallback when the key is absent.

    Returns:
        Resolved flag.

    Raises:
        TypeError: If the value is not boolean.

    """
    value: SettingValue = raw.get(key, default)
    if not isinstance(value, bool):
        msg: str = f"{key} must be a boolean."
        raise TypeError(msg)
    return value


def _string(*, raw: SettingTable, key: str, default: str) -> str:
    """Return a string field or its default.

    Args:
        raw: Field values.
        key: Field name.
        default: Fallback when the key is absent.

    Returns:
        Resolved string.

    Raises:
        TypeError: If the value is not a string.

    """
    value: SettingValue = raw.get(key, default)
    if not isinstance(value, str):
        msg: str = f"{key} must be a string."
        raise TypeError(msg)
    return value


def _optional_str(*, raw: SettingTable, key: str) -> str | None:
    """Return an optional string field.

    Args:
        raw: Field values.
        key: Field name.

    Returns:
        Resolved string or ``None``.

    Raises:
        TypeError: If the value is not a string.

    """
    value: SettingValue = raw.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        msg: str = f"{key} must be a string or null."
        raise TypeError(msg)
    return value


def charter_api() -> ModuleType:
    """Import ``tools.charter`` lazily for charter startup.

    Returns:
        The ``tools.charter`` module.

    Raises:
        ExposureError: If ``tools.charter`` is unavailable, for example on
            an installed ``district`` build.

    """
    try:
        return import_module(name="tools.charter")
    except ImportError as error:
        msg: str = (
            "Public dashboard exposure requires the tools.charter package; "
            "run `district --web` from a source checkout that provides it."
        )
        raise ExposureError(msg) from error


def _charter_settings(
    *,
    api: ModuleType,
    exposure: Exposure,
) -> DataclassInstance:
    """Load ``tools.charter`` settings merged with the exposure choices.

    Backend mechanics (executables, timeouts, shortener) come from
    ``[tool.charter]``; the backend and ngrok token come from ``exposure``.

    Args:
        api: The lazily imported ``tools.charter`` module.
        exposure: Resolved exposure choices.

    Returns:
        Merged ``tools.charter.Settings`` value.

    """
    loaded: CharterSettings = cast(
        typ="CharterSettings",
        val=api.SettingsLoader.load(),
    )
    return replace(
        cast(typ="DataclassInstance", val=loaded),
        backend=exposure.backend,
        ngrok_authtoken=exposure.ngrok_authtoken or loaded.ngrok_authtoken,
    )


@dataclass(slots=True, kw_only=True)
class StaticCharter:
    """A permanent public route whose tunnel another supervisor runs.

    Attributes:
        public_url: The service's permanent HTTPS origin.

    """

    public_url: str

    def close(self) -> None:
        """Leave the supervised tunnel running."""


@dataclass(frozen=True, slots=True, kw_only=True)
class MultitunnelRoute:
    """The permanent route of one multitunnel service.

    Attributes:
        url: Permanent HTTPS origin of the service.
        port: Local port the service's gateway forwards to.

    """

    url: str
    port: int


def multitunnel_route(*, exposure: Exposure) -> MultitunnelRoute | None:
    """Resolve the permanent route of the configured multitunnel service.

    Args:
        exposure: Resolved exposure choices.

    Returns:
        The service's URL and upstream port, or ``None`` for any other
        backend.

    Raises:
        ExposureError: When the configuration cannot be read or does not
            define the named service.

    """
    if exposure.backend != ExposureConstants.multitunnel:
        return None
    if not (exposure.multitunnel_config and exposure.multitunnel_service):
        msg: str = (
            "the multitunnel backend needs --multitunnel-config and "
            "--multitunnel-service (or the matching [tool.charter] keys)"
        )
        raise ExposureError(msg)
    module: ModuleType = import_module(
        name=ExposureConstants.multitunnel_module,
    )
    path: Path = Path(exposure.multitunnel_config or "").expanduser()
    try:
        config: MultitunnelConfig = cast(
            typ="MultitunnelConfig",
            val=module.read_config(path=path),
        )
    except (OSError, ValueError) as error:
        msg = f"multitunnel configuration {path} is unusable: {error}"
        raise ExposureError(msg) from error
    for service in config.services:
        if service.name == exposure.multitunnel_service:
            return MultitunnelRoute(
                url=service.public_url,
                port=service.upstream_port,
            )
    msg = f"multitunnel service {exposure.multitunnel_service!r} not found"
    raise ExposureError(msg)


def fixed_port(*, exposure: Exposure | None) -> int:
    """Return the local port a permanent route requires, if any.

    Args:
        exposure: Resolved choices, or ``None`` for the configured ones.

    Returns:
        The service's upstream port, or ``0`` when any port will do.

    """
    route: MultitunnelRoute | None = multitunnel_route(
        exposure=exposure or load_exposure(),
    )
    return 0 if route is None else route.port


def open_exposure(
    *,
    port: int,
    exposure: Exposure | None = None,
) -> PublicEndpoint | None:
    """Open a public endpoint for one local dashboard port.

    Args:
        port: Local port the dashboard listens on.
        exposure: Resolved choices; loaded from ``pyproject.toml`` when
            omitted.

    Returns:
        The running public endpoint, or ``None`` for ``direct``.

    Raises:
        ExposureError: If the backend fails to start or shortening fails.
        ValueError: If settings resolve to an invalid configuration.

    """
    resolved: Exposure = exposure or load_exposure()
    if resolved.backend == "direct":
        return None
    if (route := multitunnel_route(exposure=resolved)) is not None:
        if route.port != port:
            msg: str = (
                f"multitunnel service forwards to port {route.port}, "
                f"but the dashboard listens on {port}"
            )
            raise ExposureError(msg)
        return PublicEndpoint(
            url=route.url,
            charter_url=route.url,
            charter=StaticCharter(public_url=route.url),
        )
    api: ModuleType = charter_api()
    settings: DataclassInstance = _charter_settings(api=api, exposure=resolved)
    charter_errors: tuple[type[BaseException], ...] = (
        cast(typ="type[BaseException]", val=api.CharterError),
    )
    try:
        charter: CharterHandle = cast(
            typ="CharterHandle",
            val=api.open_charter(port=port, settings=settings),
        )
        url: str = charter.public_url
        if resolved.shorten:
            url = cast(
                typ="str",
                val=api.shorten_url(
                    url=url,
                    alias=resolved.alias,
                    settings=settings,
                ),
            )
    except charter_errors as error:
        raise ExposureError(str(object=error)) from error
    return PublicEndpoint(
        url=url,
        charter_url=charter.public_url,
        charter=charter,
    )
