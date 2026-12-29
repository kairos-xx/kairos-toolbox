# Copyright (c) 2026 Project contributors.
"""JSON value types shared by the MCP server modules."""

from __future__ import annotations

type JsonValue = (
    bool
    | int
    | float
    | str
    | list["JsonValue"]
    | dict[str, "JsonValue"]
    | None
)
type JsonObject = dict[str, JsonValue]
