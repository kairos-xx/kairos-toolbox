"""Preserve JSONC strings, comments and native server ownership boundaries."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from mcp_shipyard.client_json import document, edit

from tests.tools.stationer.helpers import expect

if TYPE_CHECKING:
    from mcp_shipyard.models import JsonObject


@pytest.mark.parametrize(
    "text",
    [
        '{"args":["--url","http://localhost/mcp","--token-env","API_KEY"]}',
        '{/* note */"args":["a", "b",],}',
        '\ufeff{"args":["a,]", "b//", "c/*x*/"]}',
    ],
)
def test_jsonc_string_separators(text: str) -> None:
    """Keep string separators while removing only actual trailing commas.

    Args:
        text: Native JSONC with comment-looking string values.

    """
    data: JsonObject = document(text=text)
    expect(actual=isinstance(data["args"], list), expected=True)
    expect(
        actual=document(
            text=edit(
                text=text,
                group="servers",
                name="example",
                entry={"command": "python"},
            ),
        )["args"],
        expected=data["args"],
    )


@pytest.mark.parametrize("text", ["{,}", '{"a":[,]}', '{"a":1,"a":2}'])
def test_jsonc_invalid_document(text: str) -> None:
    """Refuse invalid empty trailing commas and duplicate native keys.

    Args:
        text: Malformed native client input.

    """
    with pytest.raises(
        expected_exception=ValueError,
        match=r"comma|Duplicate",
    ):
        _ = document(text=text)
