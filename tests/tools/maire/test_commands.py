# Copyright (c) 2026 Project contributors.
"""The maire ``install``, ``uninstall`` and ``list`` commands, for real.

Everything runs against a throwaway layout on the local machine: the
payload is really placed, the launcher really runs, and uninstalling must
leave the layout empty again.
"""

from __future__ import annotations

from json import dumps, loads
from subprocess import CompletedProcess, run
from typing import TYPE_CHECKING

from tests.tools.stationer.helpers import check, expect
from tools.maire.cli import main

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def _layout(*, base: Path) -> tuple[str, ...]:
    """Return the layout flags rooted in a directory.

    Args:
        base: Throwaway directory.

    Returns:
        The ``--root``, ``--bin-dir`` and ``--receipts`` arguments.

    """
    return (
        "--root",
        str(object=base / "apps"),
        "--bin-dir",
        str(object=base / "bin"),
        "--receipts",
        str(object=base / "receipts"),
    )


def _payload(*, base: Path) -> tuple[Path, Path]:
    """Create a tiny runnable tool and its manifest.

    Args:
        base: Throwaway directory.

    Returns:
        The manifest and the payload directory.

    """
    payload: Path = base / "payload"
    package: Path = payload / "demo_tool"
    package.mkdir(parents=True)
    _ = (package / "__init__.py").write_text(data="", encoding="utf-8")
    _ = (package / "__main__.py").write_text(
        data='print("demo says hi")\n',
        encoding="utf-8",
    )
    manifest: Path = base / "install.json"
    _ = manifest.write_text(
        data=dumps(
            obj={
                "name": "demo-tool",
                "version": "1.2.3",
                "kind": "tool",
                "commands": ["demo-tool"],
                "module_path": "demo_tool",
            },
        ),
        encoding="utf-8",
    )
    return manifest, payload


def test_install_run_list_and_uninstall_round_trip(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A tool installs, runs, lists, and uninstalls without a trace.

    Args:
        tmp_path: Throwaway directory.
        capfd: Captures what the commands write.

    """
    manifest, payload = _payload(base=tmp_path)
    flags: tuple[str, ...] = _layout(base=tmp_path)
    expect(
        actual=main(
            arguments=(
                *flags,
                "install",
                str(object=manifest),
                "--payload",
                str(object=payload),
                "--dry-run",
            ),
        ),
        expected=0,
    )
    check(
        condition=not (tmp_path / "apps").exists(),
        reason="a dry run must not touch the machine",
    )
    _ = capfd.readouterr()
    expect(
        actual=main(
            arguments=(
                *flags,
                "install",
                str(object=manifest),
                "--payload",
                str(object=payload),
            ),
        ),
        expected=0,
    )
    done: dict[str, object] = loads(s=capfd.readouterr().out)
    expect(actual=done["actions"], expected=["PlacePayload", "CreateAlias"])
    ran: CompletedProcess[str] = run(
        args=[str(object=tmp_path / "bin" / "demo-tool")],
        capture_output=True,
        text=True,
        check=False,
    )
    expect(actual=ran.stdout.strip(), expected="demo says hi")
    expect(actual=main(arguments=(*flags, "list")), expected=0)
    expect(
        actual=loads(s=capfd.readouterr().out),
        expected=[{"name": "demo-tool", "version": "1.2.3"}],
    )
    expect(
        actual=main(
            arguments=(
                *flags,
                "install",
                str(object=manifest),
                "--payload",
                str(object=payload),
            ),
        ),
        expected=1,
    )
    check(
        condition="already installed" in capfd.readouterr().err,
        reason="a second install must be refused with a reason",
    )
    expect(
        actual=main(arguments=(*flags, "uninstall", "demo-tool")),
        expected=0,
    )
    leftovers: list[str] = [
        item.name
        for folder in ("apps", "bin", "receipts")
        for item in (tmp_path / folder).iterdir()
    ]
    expect(actual=leftovers, expected=[])


def test_bad_requests_fail_with_a_reason_and_status_one(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Unknown tools, hostile names and broken inputs are all refused.

    Args:
        tmp_path: Throwaway directory.
        capfd: Captures what the commands write.

    """
    flags: tuple[str, ...] = _layout(base=tmp_path)
    expect(actual=main(arguments=(*flags, "uninstall", "ghost")), expected=1)
    check(
        condition="not installed" in capfd.readouterr().err,
        reason="uninstalling an unknown tool must say so",
    )
    expect(
        actual=main(arguments=(*flags, "uninstall", "../evil")),
        expected=1,
    )
    check(
        condition="Invalid tool name" in capfd.readouterr().err,
        reason="a traversal name must be rejected",
    )
    missing: tuple[str, ...] = (
        *flags,
        "install",
        str(object=tmp_path / "none.json"),
        "--payload",
        str(object=tmp_path),
    )
    expect(actual=main(arguments=missing), expected=1)
    manifest, payload = _payload(base=tmp_path)
    _ = manifest.write_text(data='{"name": "x"}', encoding="utf-8")
    broken: tuple[str, ...] = (
        *flags,
        "install",
        str(object=manifest),
        "--payload",
        str(object=payload),
    )
    expect(actual=main(arguments=broken), expected=1)
    _ = manifest.write_text(data="[]", encoding="utf-8")
    expect(actual=main(arguments=broken), expected=1)
    expect(actual=main(arguments=(*flags,)), expected=0)
