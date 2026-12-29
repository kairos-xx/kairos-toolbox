"""JSON value type shared by the job service and its client."""

from __future__ import annotations

type JsonValue = (
    str | int | float | bool | None | list[JsonValue] | dict[str, JsonValue]
)
