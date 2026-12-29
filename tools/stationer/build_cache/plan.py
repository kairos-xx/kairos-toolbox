# Copyright (c) 2026 Project contributors.
"""Plan which build pieces to preload into a guest and which to collect."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence
    from collections.abc import Set as AbstractSet

    from tools.stationer.build_cache.pieces import Piece


@dataclass(frozen=True, slots=True, kw_only=True)
class PreloadPlan:
    """Split the pieces a build needs into cached and missing ones.

    Attributes:
        hits: Needed pieces the catalog already holds, in request order.
        misses: Needed pieces the catalog lacks, in request order.

    """

    hits: tuple[Piece, ...]
    misses: tuple[Piece, ...]

    @property
    def fully_cached(self) -> bool:
        """Return whether nothing has to be fetched from the network.

        Returns:
            ``True`` when every needed piece is a hit.

        """
        return not self.misses

    @property
    def offline_install(self) -> bool:
        """Return whether pip can install without reaching an index.

        Returns:
            ``True`` when a ``pip-cache`` piece is needed and none of the
            needed ``pip-cache`` pieces is missing.

        """
        return any(
            piece.kind == "pip-cache" for piece in self.hits
        ) and not any(piece.kind == "pip-cache" for piece in self.misses)


def _unique(*, pieces: Sequence[Piece]) -> tuple[Piece, ...]:
    """Drop repeated pieces, keeping first-seen order.

    Args:
        pieces: Pieces that may repeat.

    Returns:
        The pieces with one entry per catalog name.

    """
    seen: dict[str, Piece] = {}
    for piece in pieces:
        _ = seen.setdefault(piece.name, piece)
    return tuple(seen.values())


def plan_preload(
    *,
    needed: Sequence[Piece],
    available: AbstractSet[str],
) -> PreloadPlan:
    """Decide which needed pieces to upload and which are still missing.

    Args:
        needed: Pieces the next build wants in the guest.
        available: Component names the catalog already holds.

    Returns:
        The hit and miss split.

    """
    unique: tuple[Piece, ...] = _unique(pieces=needed)
    return PreloadPlan(
        hits=tuple(piece for piece in unique if piece.name in available),
        misses=tuple(piece for piece in unique if piece.name not in available),
    )


def collect_plan(
    *,
    produced: Sequence[Piece],
    available: AbstractSet[str],
) -> tuple[Piece, ...]:
    """Decide which pieces a finished build should add to the catalog.

    Args:
        produced: Pieces the guest now holds.
        available: Component names the catalog already holds.

    Returns:
        Pieces the catalog lacks, in first-seen order.

    """
    return tuple(
        piece
        for piece in _unique(pieces=produced)
        if piece.name not in available
    )
