"""Bound observation payloads before dispatching consumer effects."""

from __future__ import annotations

from io import StringIO
from json import dumps
from pathlib import Path

import pytest
from hook_shipyard.events import NativeEvent, NativeReply
from hook_shipyard.native import ConsumerBinding, dispatch

from tests.tools.stationer.helpers import expect


@pytest.mark.parametrize("padding", ["x" * 1048576, "é" * 524288])
def test_oversized_observation_has_no_effects(padding: str) -> None:
    """Reject oversized valid JSON, including multibyte input.

    Args:
        padding: Text exceeding the byte budget inside a JSON payload.

    """
    calls: list[NativeEvent] = []

    def observe(*, event: NativeEvent) -> NativeReply:
        """Record any unexpected consumer invocation.

        Args:
            event: Native lifecycle event.

        Returns:
            Empty observation response.

        """
        calls.append(event)
        return NativeReply()

    output: StringIO = StringIO()
    status: int = dispatch(
        binding=ConsumerBinding(
            provider="cursor",
            owner="test",
            flag="--hook",
        ),
        home=Path("unused"),
        reader=StringIO(
            initial_value=dumps(
                obj={"conversation_id": "session", "padding": padding},
                ensure_ascii=False,
            ),
        ),
        writer=output,
        observe=observe,
    )
    expect(actual=status, expected=0)
    expect(actual=calls, expected=[])
    expect(actual=output.getvalue(), expected="{}\n")
