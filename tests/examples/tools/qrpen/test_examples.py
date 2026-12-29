# Copyright (c) 2026 Project contributors.
"""Tests for the example's embedded API helpers."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

from examples.tools.qrpen import run
from tests.tools.stationer.helpers import check

if TYPE_CHECKING:
    from pathlib import Path


def test_artifact_writers_run_end_to_end(tmp_path: Path) -> None:
    """The PNG and SVG writers produce real files.

    Args:
        tmp_path: Pytest temporary directory fixture.

    """
    run.write_png(content="https://example.com", target=tmp_path / "qr.png")
    run.write_svg(content="https://example.com", target=tmp_path / "qr.svg")
    check(
        condition=(tmp_path / "qr.png").is_file(),
        reason="write_png must produce qr.png",
    )
    check(
        condition=(tmp_path / "qr.svg").is_file(),
        reason="write_svg must produce qr.svg",
    )


def test_create_svg_rejects_binary(monkeypatch: pytest.MonkeyPatch) -> None:
    """The SVG helper refuses artifacts without string content.

    Args:
        monkeypatch: Pytest patching fixture.

    """

    def bytes_artifact(**_kwargs: object) -> SimpleNamespace:
        """Return a stub artifact with binary content.

        Args:
            _kwargs: Absorbed keyword arguments.

        Returns:
            A namespace carrying PNG-like bytes.

        """
        return SimpleNamespace(content=b"bytes")

    monkeypatch.setattr(
        target=run.QrApi,
        name="render_artifact",
        value=bytes_artifact,
    )
    with pytest.raises(
        expected_exception=TypeError,
        match="Expected string content for SVG",
    ):
        run.create_svg(content="anything")


def test_render_png_rejects_text(monkeypatch: pytest.MonkeyPatch) -> None:
    """The PNG helper refuses artifacts without binary content.

    Args:
        monkeypatch: Pytest patching fixture.

    """

    def text_artifact(**_kwargs: object) -> SimpleNamespace:
        """Return a stub artifact with text content.

        Args:
            _kwargs: Absorbed keyword arguments.

        Returns:
            A namespace carrying SVG-like text.

        """
        return SimpleNamespace(content="text")

    monkeypatch.setattr(
        target=run.QrApi,
        name="render_artifact",
        value=text_artifact,
    )
    with pytest.raises(
        expected_exception=TypeError,
        match="Expected bytes content for PNG",
    ):
        run.render_png(content="anything")
