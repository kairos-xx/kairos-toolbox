# Copyright (c) 2026 Project contributors.
"""Install and uninstall a request through the standard actions."""

from __future__ import annotations

from typing import TYPE_CHECKING

from tools.maire.actions.alias import CreateAlias
from tools.maire.actions.place_payload import PlacePayload
from tools.maire.actions.runner import Runner
from tools.maire.model import Receipt

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from tools.maire.actions.base import Action, Context


def standard_actions() -> tuple[Action, ...]:
    """Return the steps every install runs, in order.

    Returns:
        Place the payload, then create the command aliases.

    """
    return (PlacePayload(), CreateAlias())


def install(
    *,
    context: Context,
    receipt: Path,
    dry_run: bool = False,
) -> Receipt:
    """Install a request and record how to undo it.

    Args:
        context: The install and its target.
        receipt: Where the receipt is kept; its sibling ``.journal`` file
            guards the run against a crash.
        dry_run: Plan without changing the target.

    Returns:
        The receipt.

    """
    return Runner(
        journal=receipt.with_suffix(suffix=".journal"),
        receipt=receipt,
    ).run(actions=standard_actions(), context=context, dry_run=dry_run)


def uninstall(*, context: Context, receipt: Path) -> Receipt:
    """Undo an install from its receipt, then delete the receipt.

    An interrupted install is recovered first.

    Args:
        context: The install and its target.
        receipt: The receipt :func:`install` wrote.

    Returns:
        The receipt that was undone.

    """
    table: Mapping[str, Action] = {a.name: a for a in standard_actions()}
    runner: Runner = Runner(
        journal=receipt.with_suffix(suffix=".journal"),
        receipt=receipt,
    )
    if runner.recover(actions=table, context=context):
        return Receipt(
            schema=0,
            name=context.request.name,
            version=context.request.version,
            scope=context.request.scope,
            effects=(),
            pending=(),
        )
    recorded: Receipt = Receipt.load(path=receipt)
    runner.uninstall(receipt=recorded, actions=table, context=context)
    receipt.unlink(missing_ok=True)
    return recorded
