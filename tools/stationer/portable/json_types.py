# Copyright (c) 2026 Project contributors.
"""Strict JSON values used by the Stationer portable backend."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
type JSONScalar = None | bool | int | float | str
type JSONValue = JSONScalar | Sequence[JSONValue] | Mapping[str, JSONValue]
type JSONObject = dict[str, JSONValue]
