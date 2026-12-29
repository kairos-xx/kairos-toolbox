# Copyright (c) 2026 Project contributors.
"""Tests for maire's declarative wizard expression language."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from maire.model import Answers
from maire.tree import (
    And,
    Eq,
    ExprError,
    HasValue,
    In,
    Not,
    Or,
    evaluate,
    from_json,
    to_json,
)

from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from maire.tree import Expr

    from tools.stationer.partition.json_types import JsonValue


def _answers() -> Answers:
    """Return representative answers for expression evaluation.

    Returns:
        Answers containing text, boolean, and checklist values.

    """
    return Answers(
        values={
            "accepted": False,
            "editors": ("code", "cursor"),
            "interpreter": "browse",
            "scope": "user",
        },
    )


@pytest.mark.parametrize(
    argnames=("expr", "expected"),
    argvalues=[
        (Eq(field="scope", value="user"), True),
        (Eq(field="accepted", value=True), False),
        (In(field="scope", values=("user", "system")), True),
        (In(field="scope", values=("system",)), False),
        (HasValue(field="accepted"), True),
        (HasValue(field="missing"), False),
        (Not(operand=Eq(field="scope", value="system")), True),
        (
            And(
                operands=(
                    Eq(field="scope", value="user"),
                    HasValue(field="editors"),
                ),
            ),
            True,
        ),
        (
            Or(
                operands=(
                    Eq(field="scope", value="system"),
                    Eq(field="interpreter", value="browse"),
                ),
            ),
            True,
        ),
    ],
)
def test_expression_nodes_evaluate(expr: Expr, expected: object) -> None:
    """Each node evaluates against typed answers.

    Args:
        expr: Expression under test.
        expected: Expected result.

    """
    expect(actual=evaluate(expr=expr, answers=_answers()), expected=expected)


def test_missing_field_is_false_not_error() -> None:
    """Comparing an unanswered field is a normal false condition."""
    expect(
        actual=evaluate(
            expr=Eq(field="missing", value=True),
            answers=Answers(values={}),
        ),
        expected=False,
    )


def test_has_value_distinguishes_false_from_empty() -> None:
    """A false checkbox is answered, while empty text and lists are not."""
    answers: Answers = Answers(
        values={"checkbox": False, "text": "", "items": ()},
    )
    expect(
        actual=evaluate(expr=HasValue(field="checkbox"), answers=answers),
        expected=True,
    )
    expect(
        actual=evaluate(expr=HasValue(field="text"), answers=answers),
        expected=False,
    )
    expect(
        actual=evaluate(expr=HasValue(field="items"), answers=answers),
        expected=False,
    )


def test_json_round_trip_for_nested_expression() -> None:
    """A nested expression survives its portable JSON representation."""
    expr: Expr = And(
        operands=(
            Eq(field="scope", value="user"),
            Or(
                operands=(
                    In(field="editor", values=("code", "cursor")),
                    Not(operand=HasValue(field="editor")),
                ),
            ),
        ),
    )
    expect(actual=from_json(data=to_json(expr=expr)), expected=expr)


@pytest.mark.parametrize(
    argnames="data",
    argvalues=[
        None,
        {},
        {"type": "unknown"},
        {"type": "eq", "field": "scope"},
        {"type": "in", "field": "scope", "values": [True]},
        {"type": "not", "operand": {"type": "unknown"}},
        {"type": "and", "operands": "not-a-list"},
    ],
)
def test_from_json_rejects_unknown_or_malformed_nodes(data: JsonValue) -> None:
    """Untrusted expression documents fail with a domain error.

    Args:
        data: Malformed JSON-shaped value.

    """
    with pytest.raises(expected_exception=ExprError) as raised:
        _ = from_json(data=data)
    check(condition=bool(str(object=raised.value)), reason="error was empty")
