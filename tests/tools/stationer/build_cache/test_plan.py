# Copyright (c) 2026 Project contributors.
"""Tests for preload and collect planning."""

from __future__ import annotations

from typing import Final, final

from tests.tools.stationer.helpers import check, expect
from tools.stationer.build_cache.pieces import Piece
from tools.stationer.build_cache.plan import (
    PreloadPlan,
    collect_plan,
    plan_preload,
)
from tools.stationer.partition.target import Platform


@final
class Constants:
    """Group module-level constants.

    Attributes:
        linux: Grouped module constant.
        pip: Grouped module constant.
        inno: Grouped module constant.
        python: Grouped module constant.

    """

    linux: Final[Platform] = Platform(os="linux", arch="amd64", abi="glibc")
    pip: Final[Piece] = Piece(
        kind="pip-cache",
        platform=linux,
        version="3.13",
        fingerprint="a" * 64,
    )
    inno: Final[Piece] = Piece(
        kind="inno",
        platform=linux,
        version="6.7.3",
        fingerprint="b" * 64,
    )
    python: Final[Piece] = Piece(
        kind="python",
        platform=linux,
        version="3.13.17",
        fingerprint="c" * 64,
    )


def test_preload_splits_hits_and_misses_in_order() -> None:
    """Pieces already in the catalog are hits; the rest are misses."""
    plan: PreloadPlan = plan_preload(
        needed=[Constants.pip, Constants.inno, Constants.python],
        available={Constants.pip.name, Constants.python.name},
    )
    expect(actual=plan.hits, expected=(Constants.pip, Constants.python))
    expect(actual=plan.misses, expected=(Constants.inno,))
    expect(actual=plan.fully_cached, expected=False)


def test_preload_collapses_duplicate_requests() -> None:
    """Asking twice for the same piece plans it once."""
    plan: PreloadPlan = plan_preload(
        needed=[Constants.pip, Constants.pip],
        available=set(),
    )
    expect(actual=plan.misses, expected=(Constants.pip,))


def test_nothing_needed_is_fully_cached() -> None:
    """An empty request needs no upload."""
    plan: PreloadPlan = plan_preload(needed=[], available=set())
    expect(actual=plan.fully_cached, expected=True)
    expect(actual=plan.offline_install, expected=False)


def test_offline_install_needs_the_pip_cache_to_hit() -> None:
    """Only a cached ``pip-cache`` piece lets pip run without an index."""
    cached: PreloadPlan = plan_preload(
        needed=[Constants.pip, Constants.inno],
        available={Constants.pip.name},
    )
    expect(actual=cached.offline_install, expected=True)
    missing: PreloadPlan = plan_preload(
        needed=[Constants.pip, Constants.inno],
        available={Constants.inno.name},
    )
    expect(actual=missing.offline_install, expected=False)
    other: PreloadPlan = plan_preload(
        needed=[Constants.inno],
        available={Constants.inno.name},
    )
    expect(actual=other.offline_install, expected=False)


def test_collect_plan_returns_only_new_pieces() -> None:
    """After a build, only pieces the catalog lacks are worth collecting."""
    produced: tuple[Piece, ...] = collect_plan(
        produced=[Constants.pip, Constants.inno, Constants.pip],
        available={Constants.inno.name},
    )
    expect(actual=produced, expected=(Constants.pip,))
    check(
        condition=collect_plan(
            produced=[Constants.pip],
            available={Constants.pip.name},
        )
        == (),
        reason="a second identical run must collect nothing",
    )
