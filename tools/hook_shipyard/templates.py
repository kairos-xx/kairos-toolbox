"""Render packaged consumer templates without evaluating executable code."""

from __future__ import annotations

from importlib.resources import files
from json import loads
from pathlib import PurePosixPath
from string import Template
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Mapping

    from .models import JsonValue


def render_template(
    *,
    package: str,
    name: str,
    values: Mapping[str, str],
) -> str:
    """Render a named resource with strict, literal placeholder substitution.

    Args:
        package: Trusted installed consumer package.
        name: Template resource relative to its templates directory.
        values: Explicit placeholder values; missing placeholders fail loudly.

    Returns:
        Rendered template text.

    Raises:
        ValueError: When the template path escapes its resource directory.

    """
    path: PurePosixPath = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "\\" in name:
        msg: str = "Template names must stay inside the resource directory"
        raise ValueError(msg)
    source: str = (
        files(anchor=package)
        .joinpath("templates", *path.parts)
        .read_text(
            encoding="utf-8",
        )
    )
    return Template(template=source).substitute(values).rstrip()


def template_messages(*, package: str, name: str) -> dict[str, str]:
    """Read a string-message mapping from a packaged JSON template.

    Args:
        package: Trusted consumer package.
        name: Template resource name.

    Returns:
        Validated string-message mapping.

    Raises:
        ValueError: When the template does not contain string messages.

    """
    decoded: JsonValue = cast(
        typ="JsonValue",
        val=loads(
            s=render_template(
                package=package,
                name=name,
                values={},
            ),
        ),
    )
    if not isinstance(decoded, dict) or any(
        not isinstance(value, str) for value in decoded.values()
    ):
        msg: str = "Message templates must contain a string mapping"
        raise ValueError(msg)
    return {
        key: value for key, value in decoded.items() if isinstance(value, str)
    }
