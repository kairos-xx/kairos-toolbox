# Copyright (c) 2026 Project contributors.
"""Mint a bearer token for remote MCP clients of the District dashboard."""

from __future__ import annotations

from sys import stderr, stdout
from typing import TYPE_CHECKING, Final, final

from district.pairing import PairingAuth, PairingKind
from district.public_link import public_base

if TYPE_CHECKING:
    from pathlib import Path


@final
class Constants:
    """Group token limits and wording.

    Attributes:
        default_days: Lifetime when ``--days`` is omitted.
        max_days: Longest lifetime a token may be given.
        days_words: Words in the ``--days N`` option.
        seconds_per_day: Seconds in one day.
        local_base: Origin advertised when no public URL is live.
        usage: One-line usage text.

    """

    default_days: Final[int] = 30
    max_days: Final[int] = 365
    days_words: Final[int] = 2
    seconds_per_day: Final[float] = 86400.0
    local_base: Final[str] = "http://127.0.0.1:8765"
    usage: Final[str] = "usage: district --mcp-token [--days 1-365]\n"


def run_cli(*, arguments: tuple[str, ...], home: Path) -> int:
    """Print a bearer token and the command that registers it.

    The token is the signed owner session value a paired browser holds,
    with a longer lifetime, so it carries full control: treat it like a
    password. It is valid until it expires or the signing key rotates.

    Args:
        arguments: Arguments after ``--mcp-token``.
        home: District state owner.

    Returns:
        Process exit status; ``2`` for invalid usage.

    """
    days: int = Constants.default_days
    if arguments:
        valid: bool = (
            len(arguments) == Constants.days_words
            and arguments[0] == "--days"
            and arguments[1].isdigit()
            and 1 <= int(arguments[1]) <= Constants.max_days
        )
        if not valid:
            _ = stderr.write(Constants.usage)
            return 2
        days = int(arguments[1])
    token: str = PairingAuth.for_home(home=home).mint(
        kind=PairingKind.session,
        ttl=days * Constants.seconds_per_day,
    )
    base: str = public_base(home=home) or Constants.local_base
    _ = stdout.write(
        f"District MCP bearer token (valid {days} days; treat it like "
        f"a password):\n{token}\n\n"
        "Register it with Claude Code:\n"
        f"  claude mcp add --transport http district {base}/mcp "
        f'--header "Authorization: Bearer {token}"\n',
    )
    return 0
