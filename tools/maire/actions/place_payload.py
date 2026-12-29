# Copyright (c) 2026 Project contributors.
"""Place the staged payload on the target."""

from __future__ import annotations

from typing import TYPE_CHECKING, final

from tools.maire.model import Effect

if TYPE_CHECKING:
    from tools.maire.actions.base import Context


@final
class PlacePayload:
    """Copy the payload directory to ``<root>/<name>``."""

    @property
    def name(self) -> str:
        """Return the action's receipt name.

        Returns:
            ``PlacePayload``.

        """
        return "PlacePayload"

    @staticmethod
    def invert(*, effect: Effect, context: Context) -> None:
        """Remove the placed payload.

        Args:
            effect: The recorded effect; empty when interrupted, in which
                case the destination is derived from the request.
            context: The install and its target.

        """
        context.target.remove(
            path=context.guard(
                path=effect.data.get(
                    "path",
                    f"{context.root}/{context.request.name}",
                ),
            ),
        )

    def apply(self, *, context: Context) -> Effect:
        """Replace any previous copy with the staged payload.

        Args:
            context: The install and its target.

        Returns:
            The effect recording the destination.

        """
        destination: str = context.guard(
            path=f"{context.root}/{context.request.name}",
        )
        context.target.remove(path=destination)
        context.target.place(
            source=context.request.payload_dir,
            destination=destination,
        )
        return Effect(action=self.name, data={"path": destination})
