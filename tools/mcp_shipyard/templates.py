"""Load packaged MCP templates as data without executing application code."""

from __future__ import annotations

from importlib.resources import files
from json import loads
from pathlib import PurePosixPath
from string import Template
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Mapping

    from .models import JsonObject, JsonValue


def render_template(
    *,
    package: str,
    name: str,
    values: Mapping[str, str] | None = None,
) -> str:
    """Render a strict packaged text template.

    Args:
        package: Trusted resource-owning Python package.
        name: Relative template name with the tmd extension.
        values: Explicit literal substitutions; missing placeholders fail.

    Returns:
        Rendered template text.

    Raises:
        ValueError: When a resource name escapes its template directory.

    """
    path: PurePosixPath = PurePosixPath(name)
    if (
        path.is_absolute()
        or ".." in path.parts
        or "\\" in name
        or (path.suffix != ".tmd")
    ):
        msg: str = "Expected a tmd file inside the packaged template directory"
        raise ValueError(msg)
    source: str = (
        files(anchor=package)
        .joinpath("templates", *path.parts)
        .read_text(
            encoding="utf-8",
        )
    )
    return Template(template=source).substitute(values or {}).rstrip()


def load_catalog(*, package: str, name: str) -> tuple[JsonObject, ...]:
    """Load a JSON template catalog without interpreting it as source.

    Args:
        package: Trusted catalog-owning package.
        name: Packaged catalog template.

    Returns:
        Validated object entries in their declared order.

    Raises:
        TypeError: When the catalog is not an array of objects.

    """
    decoded: JsonValue = cast(
        typ="JsonValue",
        val=loads(
            s=render_template(
                package=package,
                name=name,
            ),
        ),
    )
    if not isinstance(decoded, list) or any(
        not isinstance(value, dict) for value in decoded
    ):
        msg: str = "Template catalogs must be arrays of objects"
        raise TypeError(msg)
    return tuple(value for value in decoded if isinstance(value, dict))
