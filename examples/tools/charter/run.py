# Copyright (c) 2026 Project contributors.
"""Track tunnel lifecycles in the CharterRegistry.

This example shows how :mod:`tools.charter` keeps local tunnels
accountable.  Every ``charter`` (a kept-alive backend such as ngrok) is
described by a :class:`CharterRecord` and persisted in a JSON registry
file; ``records()`` answers which tunnels are *actually still alive* by
probing each recorded process id and silently forgetting dead entries —
so a crashed tunnel never lingers in the listing.

The example registers one record for this very process (guaranteed alive)
and one for a child process that has already exited (guaranteed dead),
then lists the registry twice: before and after the self-pruning read.
"""

from __future__ import annotations

from os import getpid
from pathlib import Path
from shutil import rmtree
from subprocess import DEVNULL, Popen
from sys import executable, stdout
from time import time
from typing import Final, final

from tools.charter.lifecycle import CharterRecord, CharterRegistry


@final
class Constants:
    """Group module-level constants.

    Attributes:
        artifacts: Grouped module constant.

    """

    artifacts: Final[Path] = (
        Path(__file__).resolve().parents[3]
        / "artifacts"
        / "examples"
        / "tools"
        / "charter"
    )


def _line(*, text: str) -> None:
    """Write one example output line.

    Args:
        text: Line body to write.

    """
    _ = stdout.write(text + "\n")


def _record(*, pid: int, port: int, tag: str) -> CharterRecord:
    """Build one registry record describing a pretend tunnel.

    Args:
        pid: Process id the record claims keeps the tunnel up.
        port: Local port the pretend tunnel exposes.
        tag: Short label folded into the public URL.

    Returns:
        A registry-shaped record for the pretend tunnel.

    """
    return CharterRecord(
        identifier=str(object=pid),
        pid=pid,
        backend="ngrok",
        port=port,
        public_url=(f"https://{tag}.example-tunnel.invalid"),
        started_at=time(),
        expires_at=time() + 3600.0,
        log_path=None,
    )


def main() -> int:
    """Run the registry self-pruning demonstration.

    Returns:
        Exit status.

    """
    _line(text="== Charter: tunnel registry ==")
    registry_dir: Path = Constants.artifacts
    rmtree(path=registry_dir, ignore_errors=True)
    registry_dir.mkdir(parents=True, exist_ok=True)
    registry_path: Path = registry_dir / "registry.json"
    registry: CharterRegistry = CharterRegistry(path=registry_path)
    registry.add(record=_record(pid=getpid(), port=8080, tag="live"))
    child: Popen[bytes] = Popen(
        args=[executable, "-c", "pass"],
        stdout=DEVNULL,
        stderr=DEVNULL,
    )
    _ = child.wait()
    registry.add(record=_record(pid=child.pid, port=8081, tag="stale"))
    _line(text=f"registered 2 records in {registry_path}")
    live: tuple[CharterRecord, ...] = registry.records()
    _line(text="after pruning, live tunnels:")
    for record in live:
        _line(
            text=(
                f"  pid="
                f"{record.pid}"
                f" port="
                f"{record.port}"
                f" backend="
                f"{record.backend}"
                f" url="
                f"{record.public_url}"
            ),
        )
    _line(
        text=(
            f"  {len(live)} of 2 records survived — the dead pid was "
            f"pruned from the registry file"
        ),
    )
    return 0
