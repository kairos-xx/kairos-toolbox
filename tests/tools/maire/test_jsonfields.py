# Copyright (c) 2026 Project contributors.
"""Tests for maire's typed JSON field accessors."""

from __future__ import annotations

import pytest
from maire.model.jsonfields import (
    FieldError,
    as_object,
    object_list,
    optional_text,
    text_mapping,
)

from tests.tools.stationer.helpers import expect


def test_optional_text_rejects_non_text() -> None:
    """A present optional field must still contain text."""
    with pytest.raises(expected_exception=FieldError, match="label"):
        _ = optional_text(document={"label": False}, field="label")


def test_object_list_handles_absent_and_malformed_values() -> None:
    """Object lists distinguish absence from malformed entries."""
    expect(actual=object_list(document={}, field="items"), expected=())
    with pytest.raises(expected_exception=FieldError, match="items"):
        _ = object_list(document={"items": ["wrong"]}, field="items")


def test_text_mapping_validates_and_copies_values() -> None:
    """Text mappings accept only objects whose values are strings."""
    expect(actual=text_mapping(document={}, field="labels"), expected={})
    expect(
        actual=text_mapping(
            document={"labels": {"primary": "Install"}},
            field="labels",
        ),
        expected={"primary": "Install"},
    )
    with pytest.raises(expected_exception=FieldError, match="labels"):
        _ = text_mapping(document={"labels": {"primary": 1}}, field="labels")


def test_as_object_rejects_non_objects() -> None:
    """Only decoded JSON objects pass the narrowing boundary."""
    expect(actual=as_object(value=["item"]), expected=None)
    expect(actual=as_object(value={"item": True}), expected={"item": True})
