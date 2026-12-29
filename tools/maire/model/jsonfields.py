# Copyright (c) 2026 Project contributors.
"""Typed field access for decoded JSON documents.

Decoded JSON is untrusted and untyped. These helpers narrow one field at a
time and name the field when it is wrong, so callers can build precise
errors without ``isinstance`` ladders.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

    from tools.stationer.partition.json_types import JsonObject, JsonValue


class FieldError(ValueError):
    """Raised when a document field is missing or has the wrong shape."""


def require_text(
    *,
    document: Mapping[str, JsonValue],
    field: str,
    allow_empty: bool = False,
) -> str:
    """Return a text field.

    Args:
        document: Decoded JSON object.
        field: Field name.
        allow_empty: Accept an empty string.

    Returns:
        The text.

    Raises:
        FieldError: When the field is absent, not text, or empty.

    """
    value: JsonValue | None = document.get(field)
    if not isinstance(value, str) or not (value or allow_empty):
        msg: str = f"{field}: expected non-empty text, got {value!r}"
        raise FieldError(msg)
    return value


def optional_text(
    *,
    document: Mapping[str, JsonValue],
    field: str,
) -> str | None:
    """Return a text field that may be absent or ``null``.

    Args:
        document: Decoded JSON object.
        field: Field name.

    Returns:
        The text, or ``None``.

    Raises:
        FieldError: When the field is present but not text.

    """
    value: JsonValue | None = document.get(field)
    if value is None:
        return None
    if not isinstance(value, str):
        msg: str = f"{field}: expected text or null, got {value!r}"
        raise FieldError(msg)
    return value


def text_list(
    *,
    document: Mapping[str, JsonValue],
    field: str,
) -> tuple[str, ...]:
    """Return a list of text values; absent means empty.

    Args:
        document: Decoded JSON object.
        field: Field name.

    Returns:
        The values, in order.

    Raises:
        FieldError: When the field is not a list of text.

    """
    value: JsonValue | None = document.get(field)
    if value is None:
        return ()
    if not isinstance(value, list) or not all(
        isinstance(item, str) for item in value
    ):
        msg: str = f"{field}: expected a list of text, got {value!r}"
        raise FieldError(msg)
    return tuple(item for item in value if isinstance(item, str))


def object_list(
    *,
    document: Mapping[str, JsonValue],
    field: str,
) -> tuple[JsonObject, ...]:
    """Return a list of objects; absent means empty.

    Args:
        document: Decoded JSON object.
        field: Field name.

    Returns:
        The objects, in order.

    Raises:
        FieldError: When the field is not a list of objects.

    """
    value: JsonValue | None = document.get(field)
    if value is None:
        return ()
    if not isinstance(value, list) or not all(
        isinstance(item, dict) for item in value
    ):
        msg: str = f"{field}: expected a list of objects, got {value!r}"
        raise FieldError(msg)
    return tuple(item for item in value if isinstance(item, dict))


def text_mapping(
    *,
    document: Mapping[str, JsonValue],
    field: str,
) -> dict[str, str]:
    """Return an object whose values are all text; absent means empty.

    Args:
        document: Decoded JSON object.
        field: Field name.

    Returns:
        A new dictionary.

    Raises:
        FieldError: When the field is not an object of text values.

    """
    value: JsonValue | None = document.get(field)
    if value is None:
        return {}
    if not isinstance(value, dict) or not all(
        isinstance(item, str) for item in value.values()
    ):
        msg: str = f"{field}: expected an object of text, got {value!r}"
        raise FieldError(msg)
    return {key: item for key, item in value.items() if isinstance(item, str)}


def as_object(*, value: JsonValue) -> JsonObject | None:
    """Narrow a decoded JSON value to an object with text keys.

    Args:
        value: Result of decoding JSON.

    Returns:
        The same object typed as JSON, or ``None`` when it is not an
        object with text keys.

    """
    return value if isinstance(value, dict) else None
