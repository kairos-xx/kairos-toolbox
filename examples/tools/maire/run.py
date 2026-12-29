# Copyright (c) 2026 Project contributors.
"""Plan a reversible package install with maire's ``--dry-run``.

Maire installs tools and plugins as *reversible steps*: every change an
install would make is first described in a receipt, so uninstalling is
just playing the receipt backwards.  ``install --dry-run`` produces that
plan — and the receipt — without touching the machine.

This example assembles the smallest legal package beside the
example's own ``artifacts/`` mirror directory:

* an ``install.json`` manifest (name, version, kind, commands);
* a payload directory holding the file the command launcher wraps;

then invokes the real ``maire`` CLI entry point with ``--dry-run`` and
per-example ``--root``/``--bin-dir``/``--receipts`` directories, so even a
non-dry-run variant would write only inside the example tree.
"""

from __future__ import annotations

from json import dumps
from pathlib import Path
from shutil import rmtree
from sys import stdout
from typing import Final, final

from maire.cli import main as maire_main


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
        / "maire"
    )


def _line(*, text: str) -> None:
    """Write one example output line.

    Args:
        text: Line body to write.

    """
    _ = stdout.write(text + "\n")


def main() -> int:
    """Run the dry-run install demonstration.

    Returns:
        Exit status.

    """
    _line(text="== Maire: reversible install (dry-run) ==")
    example: Path = Constants.artifacts
    rmtree(path=example, ignore_errors=True)
    example.mkdir(parents=True, exist_ok=True)
    payload: Path = example / "payload"
    payload.mkdir(parents=True, exist_ok=True)
    (payload / "example").write_text(
        data="#!/bin/sh\necho example-tool says hi\n",
        encoding="utf-8",
    )
    manifest: Path = example / "install.json"
    manifest.write_text(
        data=dumps(
            obj={
                "name": "example-tool",
                "version": "1.0.0",
                "kind": "tool",
                "commands": ["example"],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    _line(text=f"package payload + manifest staged in {example}")
    status: int = maire_main(
        arguments=(
            "install",
            str(object=manifest),
            "--payload",
            str(object=payload),
            "--dry-run",
            "--root",
            str(object=example / "apps"),
            "--bin-dir",
            str(object=example / "bin"),
            "--receipts",
            str(object=example / "receipts"),
        ),
    )
    _line(text=f"maire install --dry-run exit status: {status}")
    return status
