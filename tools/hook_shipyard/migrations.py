"""Read explicit legacy sidecar names without guessing ownership."""

from __future__ import annotations

from importlib.resources import files
from json import loads
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from .models import JsonValue


def suffixes(*, kind: str) -> tuple[str, ...]:
    """Read safe, explicit compatibility suffixes from packaged resources.

    Args:
        kind: Receipts or locks compatibility list.

    Returns:
        Validated single-filename suffixes.

    Raises:
        ValueError: When compatibility metadata is malformed.

    """
    data: JsonValue = cast(
        typ="JsonValue",
        val=loads(
            s=files(
                anchor="hook_shipyard",
            )
            .joinpath("resources", "migrations.json")
            .read_text(encoding="utf-8"),
        ),
    )
    values: JsonValue = data.get(kind) if isinstance(data, dict) else None
    if not isinstance(values, list) or any(
        not isinstance(value, str)
        or not value.startswith(".")
        or any(character in value for character in "/\\\x00")
        for value in values
    ):
        msg: str = "Invalid private sidecar migration metadata"
        raise ValueError(msg)
    return tuple(value for value in values if isinstance(value, str))
