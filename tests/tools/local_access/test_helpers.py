# Copyright (c) 2026 Project contributors.
"""Exercise successful and failing test assertion-helper contracts."""

from __future__ import annotations

import pytest

from .helpers import check, expect, present


def test_expect_matches_and_reports_mismatch() -> None:
    """Accept equal values and report both sides of an unequal comparison.

    Raises:
        AssertionError: If the helper incorrectly accepts a mismatched value.

    """
    expect(actual=42, expected=42)
    with pytest.raises(
        expected_exception=AssertionError,
        match=r"expected 42; got 24",
    ):
        expect(actual=24, expected=42)


def test_check_accepts_true_and_rejects_false() -> None:
    """Preserve the caller-provided explanation for false conditions.

    Raises:
        AssertionError: If the helper does not reject a false condition.

    """
    check(condition=True, reason="not used")
    with pytest.raises(
        expected_exception=AssertionError,
        match="specific failure reason",
    ):
        check(condition=False, reason="specific failure reason")


def test_present_preserves_values_and_rejects_none() -> None:
    """Narrow optional values without replacing their original content.

    Raises:
        AssertionError: If the helper accepts a missing value.

    """
    value: int = present(value=42)
    expect(actual=value, expected=42)
    with pytest.raises(
        expected_exception=AssertionError,
        match="expected a value; got None",
    ):
        present(value=None)
