# Copyright (c) 2026 Project contributors.
"""Layered configuration for the Exactus MCP service.

Precedence is: built-in defaults < ``~/.exactus-mcp/settings.toml``
< ``[tool.exactus_mcp]`` in the project ``pyproject.toml`` < explicit
loader overrides (CLI arguments). Every layer is validated into a typed
model, so a misspelled key or a wrongly typed value fails loudly instead
of silently reaching the service.
"""

from __future__ import annotations

from pathlib import Path
from tomllib import load as load_toml
from typing import TYPE_CHECKING, ClassVar, Final, final

from mcp_shipyard.hosting.settings import HostingSettings
from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from collections.abc import Mapping
type SettingValue = str | int | float | bool | list[str]


@final
class Constants:
    """Fixed values of the settings layer.

    Attributes:
        table: ``pyproject.toml`` table the service reads.
        user_file: Per-user settings file, second precedence layer.
        project_file: Project settings file, third precedence layer.
        default_image: Environment image reference.
        default_wheel: Where the packaged exactus wheel is looked for.
        upload_dir_mode: Permission bits of a per-run upload directory.
        version: Service version reported by health and MCP.

    """

    table: Final[str] = "exactus_mcp"
    user_file: Final[str] = "~/.exactus-mcp/settings.toml"
    project_file: Final[str] = "pyproject.toml"
    default_image: Final[str] = "exactus-mcp:0.6.1"
    default_wheel: Final[str] = (
        "../Exactus/dist/exactus-0.6.1-py3-none-any.whl"
    )
    upload_dir_mode: Final[int] = 0o777
    version: Final[str] = "0.1.0"


class ServiceSettings(HostingSettings):
    """Supply Exactus-specific defaults to the shared hosting settings.

    Attributes:
        wheel_path: Exactus wheel used by the application's deployment.
        image_name: Exactus job image.
        data_root: Existing Exactus state directory.
        require_pinned: Existing explicit development compatibility setting.
        uri_scheme: Existing Exactus URI scheme.
        uri_issuer: Existing invitation issuer.
        uri_audience: Existing invitation audience.
        environment_prefix: Existing owned environment name prefix.
        environment_label: Existing container ownership label.
        webhook_signature_header: Existing webhook signature header.

    """

    wheel_path: str = Constants.default_wheel
    image_name: str = Constants.default_image
    data_root: str = "~/.exactus-mcp"
    require_pinned: bool = False
    uri_scheme: str = "exactus"
    uri_issuer: str = "exactus-mcp"
    uri_audience: str = "exactus-agent"
    environment_prefix: str = "exactus"
    environment_label: str = "exactus.environment"
    webhook_signature_header: str = "X-Exactus-Signature"


class _Tools(BaseModel):
    """The ``[tool]`` table of a settings document.

    Attributes:
        exactus_mcp: Raw service settings of this layer.
        model_config: Pydantic settings: unknown keys ignored.

    """

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="ignore")
    exactus_mcp: dict[str, SettingValue] = Field(default_factory=dict)


class _Document(BaseModel):
    """A settings document as read from disk.

    Attributes:
        tool: The ``[tool]`` table.
        model_config: Pydantic settings: unknown keys ignored.

    """

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="ignore")
    tool: _Tools = Field(default_factory=_Tools)


def load_settings(
    *,
    project_file: Path | None = None,
    overrides: Mapping[str, SettingValue | None] | None = None,
) -> ServiceSettings:
    """Resolve the settings through every precedence layer.

    Args:
        project_file: ``pyproject.toml`` to read; the repository's when
            omitted.
        overrides: Highest-precedence values, typically CLI arguments;
            ``None`` values are ignored.

    Returns:
        The resolved settings.

    Raises:
        ValueError: When a layer names an unknown setting or gives a
            value of the wrong type.

    """
    values: dict[str, SettingValue] = {}
    for layer in (
        Path(Constants.user_file).expanduser(),
        project_file or Path(Constants.project_file),
    ):
        if layer.is_file():
            values.update(_read_layer(path=layer))
    values.update(
        {
            key: value
            for key, value in (overrides or {}).items()
            if value is not None
        },
    )
    return ServiceSettings.model_validate(obj=values)


def _read_layer(*, path: Path) -> dict[str, SettingValue]:
    """Read one settings layer's ``[tool.exactus_mcp]`` table.

    Args:
        path: TOML file to read.

    Returns:
        The raw, not yet fully validated, setting values.

    """
    with path.open(mode="rb") as stream:
        document: _Document = _Document.model_validate(obj=load_toml(stream))
    return document.tool.exactus_mcp
