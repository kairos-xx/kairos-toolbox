# Copyright (c) 2026 Project contributors.
"""Exercise the assertion helpers' success and failure paths."""

from __future__ import annotations

from .helpers import check, expect, present, section


def test_expect_reports_mismatch() -> None:
    """Expect raises ``AssertionError`` when values differ."""
    expect(actual=1, expected=1)
    raised: bool = False
    try:
        expect(actual=1, expected=2)
    except AssertionError:
        raised = True
    check(condition=raised, reason="mismatched values must fail")


def test_present_unwraps_values() -> None:
    """Present returns values and rejects ``None``."""
    expect(actual=present(value="x"), expected="x")
    raised: bool = False
    try:
        present(value=None)
    except AssertionError:
        raised = True
    check(condition=raised, reason="absent values must fail")


def test_section_validates_mappings() -> None:
    """Section returns dictionaries and rejects other values."""
    expect(actual=section(value={"a": 1}), expected={"a": 1})
    raised: bool = False
    try:
        section(value=[1])
    except TypeError:
        raised = True
    check(condition=raised, reason="non-mappings must fail")
