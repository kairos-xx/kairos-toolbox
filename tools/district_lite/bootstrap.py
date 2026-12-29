"""Build prepointed District clients independently of their broker's tools."""

from __future__ import annotations

from hashlib import sha256
from json import dumps
from pathlib import Path
from re import fullmatch, sub
from shlex import quote
from tempfile import TemporaryDirectory
from textwrap import dedent
from typing import TYPE_CHECKING, Final, final
from urllib.parse import SplitResult, urlsplit

from .archive import build_lite_archive

if TYPE_CHECKING:
    from mcp_shipyard.models import JsonObject


@final
class Constants:
    """Define the portable client artifact layout.

    Attributes:
        archive_name: Downloaded archive filename.
        preset_name: Configuration file inside the archive.
        entry: Client entry point.
        first_printable: Lowest non-whitespace ASCII URL character.

    """

    archive_name: Final[str] = "client.pyz"
    first_printable: Final[int] = 33
    preset_name: Final[str] = "preset.json"
    entry: Final[str] = dedent(
        text="""\
        from sys import exit as leave
        from tools.district_lite.access import main
        leave(main())
        """,
    )


def build_client(*, preset: JsonObject) -> bytes:
    """Build a deterministic client pointed at one scoped environment.

    Args:
        preset: Broker-issued environment, routes, expiry, and scoped token.

    Returns:
        Complete client archive bytes; never persisted in a shared directory.

    """
    with TemporaryDirectory() as scratch:
        target: Path = Path(scratch) / Constants.archive_name
        _ = build_lite_archive(
            destination=target,
            entry=Constants.entry,
            extras={Constants.preset_name: dumps(obj=preset).encode()},
        )
        return target.read_bytes()


def build_script(
    *,
    env_id: str,
    archive_url: str,
    digest: str | None = None,
) -> str:
    """Render a scoped bootstrap with private scratch and optional integrity.

    Args:
        env_id: Environment description, sanitized before entering a comment.
        archive_url: Broker-authorized client URL.
        digest: Expected artifact SHA-256; real broker routes supply it.

    Returns:
        POSIX installer that propagates the client's exit status and cleans up.

    Raises:
        ValueError: When the digest or download URL is malformed.

    """
    target: SplitResult = urlsplit(url=archive_url)
    if (
        target.scheme not in ("https", "http")
        or not target.hostname
        or target.username is not None
        or target.password is not None
        or target.fragment
        or any(
            ord(character) < Constants.first_printable
            for character in archive_url
        )
        or (
            target.scheme == "http"
            and target.hostname not in ("localhost", "127.0.0.1", "::1")
        )
    ):
        msg: str = "Bootstrap URL requires HTTPS or explicit loopback HTTP"
        raise ValueError(msg)
    if (
        digest is not None
        and fullmatch(pattern=r"[0-9a-f]{64}", string=digest) is None
    ):
        msg = "Bootstrap digest must be a SHA-256 hex value"
        raise ValueError(msg)
    verify: str = (
        "python3 -c 'from hashlib import sha256; from pathlib import Path; "
        "from sys import argv, exit; "
        "exit(0 if sha256(Path(argv[1]).read_bytes()).hexdigest() "
        '== argv[2] else 1)\' "$dir/client.pyz" ' + quote(s=digest)
        if digest is not None
        else ""
    )
    label: str = sub(pattern=r"[^A-Za-z0-9_.-]", repl="_", string=env_id)
    return dedent(
        text=f"""\
        #!/bin/sh
        # District lite client for environment {label}; the link expires.
        set -eu
        umask 077
        dir=$(mktemp -d "${{TMPDIR:-/tmp}}/district-access.XXXXXXXX")
        trap 'rm -rf -- "$dir"' EXIT HUP INT TERM
        curl -fsSL --proto '=https,http' --proto-redir '=https' \
          --connect-timeout 10 --max-time 60 \
          -o "$dir/client.pyz" -- {quote(s=archive_url)}
        {verify}
        python3 "$dir/client.pyz" "$@"
        """,
    )


def client_digest(*, preset: JsonObject) -> str:
    """Hash exactly the deterministic artifact the client endpoint serves.

    Args:
        preset: Scoped client configuration.

    Returns:
        SHA-256 digest of the served archive bytes.

    """
    return sha256(data=build_client(preset=preset)).hexdigest()
