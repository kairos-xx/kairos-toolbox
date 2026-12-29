# Copyright (c) 2026 Project contributors.
"""Run actions with a write-ahead journal, rolling back on failure.

Every step is journaled before it runs (``intent``) and after it
finishes (``done``). A failure inverts the finished steps in reverse
order; a process killed mid-run leaves the journal behind, and
:meth:`Runner.recover` undoes whatever it recorded. The journal is
removed only once the receipt is durably saved and committed.
"""

from __future__ import annotations

from json import dumps, loads
from os import fsync
from typing import TYPE_CHECKING, Final, cast, final

from tools.maire.actions.base import ActionError
from tools.maire.model import Effect, Receipt
from tools.maire.model.receipt import Constants as ReceiptConstants

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from tools.maire.actions.base import Action, Context
    from tools.maire.model.receipt import JsonObject


@final
class Constants:
    """Fixed values of the runner.

    Attributes:
        recoverable: Failures a step may raise that trigger a rollback.

    """

    recoverable: Final[tuple[type[Exception], ...]] = (
        ActionError,
        OSError,
        RuntimeError,
        ValueError,
    )


@final
class Runner:
    """Apply actions reversibly."""

    def __init__(self, *, journal: Path, receipt: Path | None = None) -> None:
        """Bind the runner to its crash journal.

        Args:
            journal: File recording the run in progress.
            receipt: Where the finished receipt is saved before the run
                is committed; none keeps the receipt in memory only.

        """
        self._journal: Path = journal
        self._receipt: Path | None = receipt

    @staticmethod
    def uninstall(
        *,
        receipt: Receipt,
        actions: Mapping[str, Action],
        context: Context,
    ) -> None:
        """Invert a receipt's effects, last first.

        Args:
            receipt: What an earlier run recorded.
            actions: The steps by receipt name.
            context: The install and its target.

        Raises:
            ActionError: When an effect names an unknown action.

        """
        for effect in reversed(receipt.effects):
            action: Action | None = actions.get(effect.action)
            if action is None:
                msg: str = f"No action to undo {effect.action!r}"
                raise ActionError(msg)
            action.invert(effect=effect, context=context)

    def run(
        self,
        *,
        actions: Sequence[Action],
        context: Context,
        dry_run: bool = False,
    ) -> Receipt:
        """Apply the actions in order.

        Args:
            actions: Steps to apply.
            context: The install and its target.
            dry_run: Return the planned receipt without touching the
                target.

        Returns:
            The receipt of what was applied.

        Raises:
            ActionError: When an earlier run left a journal that must be
                recovered first.

        """
        if dry_run:
            return self._receipt_of(
                context=context,
                effects=[Effect(action=a.name, data={}) for a in actions],
            )
        if self._journal.exists():
            msg: str = f"{self._journal}: an interrupted run needs recover"
            raise ActionError(msg)
        done: list[Effect] = []
        for action in actions:
            self._note(entry={"phase": "intent", "action": action.name})
            try:
                effect: Effect = action.apply(context=context)
            except Constants.recoverable as error:
                self._undo(
                    pending=Effect(action=action.name, data={}),
                    finished=done,
                    actions={a.name: a for a in actions},
                    context=context,
                    failure=error,
                )
                self._journal.unlink(missing_ok=True)
                raise
            done.append(effect)
            self._note(
                entry={
                    "phase": "done",
                    "action": effect.action,
                    "data": {**effect.data},
                },
            )
        receipt: Receipt = self._receipt_of(context=context, effects=done)
        if self._receipt is not None:
            receipt.save(path=self._receipt)
        self._note(entry={"phase": "commit"})
        self._journal.unlink(missing_ok=True)
        return receipt

    def recover(
        self,
        *,
        actions: Mapping[str, Action],
        context: Context,
    ) -> bool:
        """Undo a run that was killed before it committed.

        Args:
            actions: The steps by receipt name.
            context: The install and its target.

        Returns:
            ``True`` when an uncommitted run was undone.

        """
        if not self._journal.exists():
            return False
        finished: list[Effect] = []
        pending: Effect | None = None
        committed: bool = False
        for line in self._journal.read_text(encoding="utf-8").splitlines():
            entry: JsonObject = cast(typ="JsonObject", val=loads(s=line))
            phase: object = entry.get("phase")
            name: str = str(object=entry.get("action", ""))
            if phase == "intent":
                pending = Effect(action=name, data={})
            elif phase == "done":
                pending = None
                finished.append(
                    Effect(
                        action=name,
                        data=cast(typ="dict[str, str]", val=entry["data"]),
                    ),
                )
            elif phase == "commit":
                committed = True
        if not committed:
            self._undo(
                pending=pending,
                finished=finished,
                actions=actions,
                context=context,
                failure=None,
            )
            if self._receipt is not None:
                self._receipt.unlink(missing_ok=True)
        self._journal.unlink(missing_ok=True)
        return not committed

    @staticmethod
    def _receipt_of(*, context: Context, effects: list[Effect]) -> Receipt:
        """Assemble the receipt of a run.

        Args:
            context: The install.
            effects: Effects in application order.

        Returns:
            The receipt.

        """
        return Receipt(
            schema=ReceiptConstants.schema_version,
            name=context.request.name,
            version=context.request.version,
            scope=context.request.scope,
            effects=tuple(effects),
            pending=(),
        )

    @staticmethod
    def _undo(
        *,
        pending: Effect | None,
        finished: list[Effect],
        actions: Mapping[str, Action],
        context: Context,
        failure: Exception | None,
    ) -> None:
        """Invert an interrupted step and the finished ones, in reverse.

        A failing inverse is attached to the primary failure as a note
        rather than replacing it.

        Args:
            pending: The step that was running, if any.
            finished: Completed steps in application order.
            actions: The steps by receipt name.
            context: The install and its target.
            failure: The error that caused the rollback, if any.

        """
        stack: list[Effect] = [
            *([pending] if pending is not None else []),
            *reversed(finished),
        ]
        for effect in stack:
            action: Action | None = actions.get(effect.action)
            try:
                if action is not None:
                    action.invert(effect=effect, context=context)
            except Constants.recoverable as error:
                if failure is not None:
                    failure.add_note(f"rollback of {effect.action}: {error}")

    def _note(self, *, entry: JsonObject) -> None:
        """Append one durable journal line.

        Args:
            entry: Journal record.

        """
        self._journal.parent.mkdir(parents=True, exist_ok=True)
        with self._journal.open(mode="a", encoding="utf-8") as stream:
            _ = stream.write(dumps(obj=entry, sort_keys=True) + "\n")
            stream.flush()
            fsync(fd=stream.fileno())
