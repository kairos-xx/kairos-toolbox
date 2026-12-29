"""Test target aliases through real integration installer entry points."""

from __future__ import annotations

from pathlib import Path
from subprocess import CompletedProcess, run
from sys import executable

import pytest

from tests.tools.stationer.helpers import expect


@pytest.mark.parametrize(
    "script",
    ["mcp/tools/district/install.py", "hook/tools/district/install.py"],
)
@pytest.mark.parametrize(
    "options",
    [
        ["--target", "cursor", "claude-code"],
        ["--targets", "cursor", "claude-code"],
        ["--target", "cursor", "--targets", "claude-code", "cursor"],
    ],
)
def test_targets_install_and_uninstall(
    tmp_path: Path,
    script: str,
    options: list[str],
) -> None:
    """Install and remove both selected clients without touching user files.

    Args:
        tmp_path: Isolated native client configuration root.
        script: Actual consuming integration entry point.
        options: Singular, plural or mixed target selections.

    """
    root: Path = Path(__file__).resolve().parents[3]
    for operation in ([], ["--uninstall"]):
        result: CompletedProcess[str] = run(
            args=[
                executable,
                str(object=root / script),
                "--root",
                str(object=tmp_path),
                "--launcher",
                executable,
                *operation,
                *options,
            ],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        expect(actual=result.returncode, expected=0)
        expect(actual=result.stdout.count("cursor:"), expected=1)
        expect(actual=result.stdout.count("claude-code:"), expected=1)
