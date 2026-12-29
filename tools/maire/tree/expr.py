# Copyright (c) 2026 Project contributors.
"""Portable expressions for wizard visibility and transitions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from maire.model import Answers, AnswerValue
    from tools.stationer.partition.json_types import JsonObject, JsonValue


class ExprError(ValueError):
    """Raised when serialized expression data is malformed."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Eq:
    """Compare one answer with one value.

    Attributes:
        field: Answer identifier.
        value: Expected value.

    """

    field: str
    value: AnswerValue


@dataclass(frozen=True, slots=True, kw_only=True)
class In:
    """Check whether a text answer is one of several values.

    Attributes:
        field: Answer identifier.
        values: Accepted text values.

    """

    field: str
    values: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class HasValue:
    """Check whether a field has a non-empty answer.

    ``False`` is an intentional checkbox answer and therefore counts as a
    value. Empty text and empty checklists do not.

    Attributes:
        field: Answer identifier.

    """

    field: str


@dataclass(frozen=True, slots=True, kw_only=True)
class Not:
    """Negate one expression.

    Attributes:
        operand: Expression to negate.

    """

    operand: Expr


@dataclass(frozen=True, slots=True, kw_only=True)
class And:
    """Require every operand to be true.

    Attributes:
        operands: Expressions evaluated from left to right.

    """

    operands: tuple[Expr, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class Or:
    """Require at least one operand to be true.

    Attributes:
        operands: Expressions evaluated from left to right.

    """

    operands: tuple[Expr, ...]


type Expr = Eq | In | HasValue | Not | And | Or


def evaluate(*, expr: Expr, answers: Answers) -> bool:
    """Evaluate an expression against current answers.

    Args:
        expr: Declarative condition.
        answers: Current wizard answers.

    Returns:
        The condition result. Missing fields compare false.

    """
    match expr:
        case Eq(field=field, value=expected):
            actual: AnswerValue | None = answers.get(field_id=field)
            return actual is not None and actual == expected
        case In(field=field, values=values):
            actual = answers.get(field_id=field)
            return isinstance(actual, str) and actual in values
        case HasValue(field=field):
            actual = answers.get(field_id=field)
            return actual is not None and not (
                isinstance(actual, str | tuple) and not actual
            )
        case Not(operand=operand):
            return not evaluate(expr=operand, answers=answers)
        case And(operands=operands):
            return all(
                evaluate(expr=operand, answers=answers) for operand in operands
            )
        case Or(operands=operands):
            return any(
                evaluate(expr=operand, answers=answers) for operand in operands
            )


def to_json(*, expr: Expr) -> JsonValue:
    """Serialize an expression into portable JSON data.

    Args:
        expr: Expression to serialize.

    Returns:
        JSON data suitable for native-wizard exporters.

    """
    match expr:
        case Eq(field=field, value=value):
            encoded: JsonValue = (
                [*value] if isinstance(value, tuple) else value
            )
            return {"type": "eq", "field": field, "value": encoded}
        case In(field=field, values=values):
            items: list[JsonValue] = [*values]
            return {"type": "in", "field": field, "values": items}
        case HasValue(field=field):
            return {"type": "has-value", "field": field}
        case Not(operand=operand):
            return {"type": "not", "operand": to_json(expr=operand)}
        case And(operands=operands):
            items = [to_json(expr=operand) for operand in operands]
            return {"type": "and", "operands": items}
        case Or(operands=operands):
            items = [to_json(expr=operand) for operand in operands]
            return {"type": "or", "operands": items}


def from_json(*, data: JsonValue) -> Expr:
    """Parse an expression from untrusted JSON data.

    Args:
        data: Decoded JSON value.

    Returns:
        Validated expression.

    Raises:
        ExprError: When the node is unknown or malformed.

    """
    if not isinstance(data, dict):
        msg: str = f"expression: expected an object, got {data!r}"
        raise ExprError(msg)
    node: JsonValue | None = data.get("type")
    match node:
        case "eq":
            return Eq(
                field=_text(document=data, field="field"),
                value=_answer(document=data, field="value"),
            )
        case "in":
            return In(
                field=_text(document=data, field="field"),
                values=_texts(document=data, field="values"),
            )
        case "has-value":
            return HasValue(field=_text(document=data, field="field"))
        case "not":
            if "operand" not in data:
                msg = "operand: field is required"
                raise ExprError(msg)
            return Not(operand=from_json(data=data["operand"]))
        case "and":
            return And(operands=_expressions(document=data, field="operands"))
        case "or":
            return Or(operands=_expressions(document=data, field="operands"))
        case _:
            msg = f"type: unknown expression node {node!r}"
            raise ExprError(msg)


def _text(*, document: JsonObject, field: str) -> str:
    """Read one non-empty text field.

    Args:
        document: Expression document.
        field: Field to read.

    Returns:
        Validated text.

    Raises:
        ExprError: When the field is absent, empty, or not text.

    """
    value: JsonValue | None = document.get(field)
    if not isinstance(value, str) or not value:
        msg: str = f"{field}: expected non-empty text, got {value!r}"
        raise ExprError(msg)
    return value


def _answer(*, document: JsonObject, field: str) -> AnswerValue:
    """Read one typed answer value.

    Args:
        document: Expression document.
        field: Field to read.

    Returns:
        Validated answer value.

    Raises:
        ExprError: When the value cannot be an answer.

    """
    value: JsonValue | None = document.get(field)
    if isinstance(value, bool | str):
        return value
    if isinstance(value, list) and all(
        isinstance(item, str) for item in value
    ):
        return tuple(item for item in value if isinstance(item, str))
    msg: str = f"{field}: expected text, boolean, or text list, got {value!r}"
    raise ExprError(msg)


def _texts(*, document: JsonObject, field: str) -> tuple[str, ...]:
    """Read one list of text values.

    Args:
        document: Expression document.
        field: Field to read.

    Returns:
        Values in source order.

    Raises:
        ExprError: When the field is not a text list.

    """
    value: JsonValue | None = document.get(field)
    if not isinstance(value, list) or not all(
        isinstance(item, str) for item in value
    ):
        msg: str = f"{field}: expected a text list, got {value!r}"
        raise ExprError(msg)
    return tuple(item for item in value if isinstance(item, str))


def _expressions(*, document: JsonObject, field: str) -> tuple[Expr, ...]:
    """Read one list of nested expressions.

    Args:
        document: Expression document.
        field: Field to read.

    Returns:
        Parsed expressions in source order.

    Raises:
        ExprError: When the field is not a list.

    """
    value: JsonValue | None = document.get(field)
    if not isinstance(value, list):
        msg: str = f"{field}: expected an expression list, got {value!r}"
        raise ExprError(msg)
    return tuple(from_json(data=item) for item in value)
