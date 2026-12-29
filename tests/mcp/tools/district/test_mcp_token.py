# Copyright (c) 2026 Project contributors.
"""Tests for the ``district --mcp-token`` command."""

from __future__ import annotations

from io import StringIO
from re import search
from typing import TYPE_CHECKING, cast

from district.cli import Cli
from district.core import District, SessionRepository
from district.pairing import PairingAuth
from district.public_link import publish_base

from mcp.tools.district import tokens as mcp_token
from mcp.tools.district.tokens import Constants, run_cli
from tests.tools.district.helpers import check, expect, present

if TYPE_CHECKING:
    from pathlib import Path
    from re import Match

    import pytest


def _capture(
    *,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[StringIO, StringIO]:
    """Redirect the command's module-level output streams.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Returns:
        The captured stdout and stderr buffers.

    """
    out: StringIO = StringIO()
    err: StringIO = StringIO()
    monkeypatch.setattr(target=mcp_token, name="stdout", value=out)
    monkeypatch.setattr(target=mcp_token, name="stderr", value=err)
    return out, err


def _token(*, text: str) -> str:
    """Extract the bearer token from the command's output.

    Args:
        text: Command output.

    Returns:
        The token.

    """
    found: Match[str] = present(
        value=search(pattern=r"\n(s\.[^\n]+)\n", string=text),
    )
    return found.group(1)


def test_prints_a_valid_owner_token_and_the_register_command(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The token authenticates as an owner session and names the URL.

    Args:
        tmp_path: Temporary directory supplied by pytest.
        monkeypatch: Pytest monkeypatch fixture.

    """
    publish_base(
        home=tmp_path,
        url="https://abc.example",
        lan_url="http://192.168.1.2:8765/",
    )
    out, _ = _capture(monkeypatch=monkeypatch)
    expect(actual=run_cli(arguments=(), home=tmp_path), expected=0)
    text: str = out.getvalue()
    token: str = _token(text=text)
    check(
        condition=PairingAuth.for_home(home=tmp_path).valid_session(
            cookie=token,
        ),
        reason="token is not a valid owner session",
    )
    check(
        condition=(
            "claude mcp add --transport http district "
            "https://abc.example/mcp" in text
        ),
        reason="register command missing the public URL",
    )
    check(condition="30 days" in text, reason="default lifetime missing")


def test_falls_back_to_the_local_origin_without_a_public_url(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With no exposure advertised the local dashboard origin is shown.

    Args:
        tmp_path: Temporary directory supplied by pytest.
        monkeypatch: Pytest monkeypatch fixture.

    """
    out, _ = _capture(monkeypatch=monkeypatch)
    expect(
        actual=run_cli(arguments=("--days", "7"), home=tmp_path),
        expected=0,
    )
    text: str = out.getvalue()
    check(condition=Constants.local_base + "/mcp" in text, reason="no base")
    check(condition="7 days" in text, reason="lifetime ignored")


def test_rejects_bad_usage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Out-of-range, non-numeric and unknown arguments exit with 2.

    Args:
        tmp_path: Temporary directory supplied by pytest.
        monkeypatch: Pytest monkeypatch fixture.

    """
    _, err = _capture(monkeypatch=monkeypatch)
    for arguments in (
        ("--days", "0"),
        ("--days", "366"),
        ("--days", "x"),
        ("--days",),
        ("--forever",),
    ):
        expect(actual=run_cli(arguments=arguments, home=tmp_path), expected=2)
    check(
        condition="usage: district --mcp-token" in err.getvalue(),
        reason="usage text missing",
    )


def test_cli_dispatches_the_flag(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The top-level CLI routes ``--mcp-token`` to the command.

    Args:
        tmp_path: Temporary directory supplied by pytest.
        monkeypatch: Pytest monkeypatch fixture.

    """
    out, _ = _capture(monkeypatch=monkeypatch)
    cli: Cli = Cli(
        service=District(repository=SessionRepository(home=tmp_path)),
    )
    status: int = cast(
        typ="int",
        val=cli.early(args=("--mcp-token", "--days", "2"), home=tmp_path),
    )
    expect(actual=status, expected=0)
    check(condition="2 days" in out.getvalue(), reason="not run")
