# Copyright (c) 2026 Project contributors.
"""The installable payload contains exactly what the broker imports."""

from __future__ import annotations

from pathlib import Path
from textwrap import dedent

from mcp_shipyard.hosting.payload import StagedPayload, stage_payload

from tests.tools.stationer.helpers import check, expect


def _write(*, base: Path, relative: str, text: str) -> None:
    """Create a source file in a fake repository.

    Args:
        base: Fake repository root.
        relative: Path of the file below it.
        text: File content.

    """
    target: Path = base / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    _ = target.write_text(data=text, encoding="utf-8")


def test_only_the_import_closure_is_staged(tmp_path: Path) -> None:
    """Absolute and relative imports are followed; unrelated code is not.

    Args:
        tmp_path: Throwaway directory.

    """
    repo: Path = tmp_path / "repo"
    _write(base=repo, relative="mcp/__init__.py", text="")
    _write(base=repo, relative="mcp/external/exactus/__init__.py", text="")
    _write(
        base=repo,
        relative="mcp/external/exactus/__main__.py",
        text=(
            dedent(
                text="""\
    from mcp.external.exactus.core import run
    from tools.shared import helper
    import requests
    """,
            )
        ),
    )
    _write(
        base=repo,
        relative="mcp/external/exactus/core.py",
        text="from . import util\nfrom .util import Thing\nrun = 1\n",
    )
    _write(
        base=repo,
        relative="mcp/external/exactus/util.py",
        text="import json\n",
    )
    _write(base=repo, relative="tools/__init__.py", text="")
    _write(
        base=repo,
        relative="tools/shared/__init__.py",
        text="from tools.shared.inner import helper\n",
    )
    _write(base=repo, relative="tools/shared/inner.py", text="helper = 1\n")
    _write(base=repo, relative="tools/unrelated/big.py", text="x = 1\n")
    _write(
        base=repo,
        relative="pyproject.toml",
        text='[project]\ndependencies = ["requests>=2.31"]\n',
    )
    staged: StagedPayload = stage_payload(
        entry="mcp.external.exactus.__main__",
        repo=repo,
        destination=tmp_path / "out",
    )
    expect(
        actual=staged.files,
        expected=(
            "mcp/__init__.py",
            "mcp/external/exactus/__init__.py",
            "mcp/external/exactus/__main__.py",
            "mcp/external/exactus/core.py",
            "mcp/external/exactus/util.py",
            "tools/__init__.py",
            "tools/shared/__init__.py",
            "tools/shared/inner.py",
        ),
    )
    expect(
        actual=staged.requirements,
        expected=("python-multipart", "requests>=2.31"),
    )
    expect(
        actual=(tmp_path / "out" / "requirements.txt").read_text(
            encoding="utf-8",
        ),
        expected="python-multipart\nrequests>=2.31\n",
    )
    check(
        condition=not (tmp_path / "out" / "tools" / "unrelated").exists(),
        reason="unrelated source must not be staged",
    )


def test_the_real_broker_stages_a_runnable_closure(tmp_path: Path) -> None:
    """The repository's own broker stages with its real requirements.

    Args:
        tmp_path: Throwaway directory.

    """
    repo: Path = Path(__file__).resolve().parents[4]
    staged: StagedPayload = stage_payload(
        entry="mcp.external.exactus.__main__",
        repo=repo,
        destination=tmp_path,
    )
    check(
        condition="mcp/external/exactus/__main__.py" in staged.files
        and "mcp/external/exactus/runtime.py" in staged.files
        and "tools/conjure/job_security.py" in staged.files,
        reason="the broker's core modules must be staged",
    )
    check(
        condition=not any("node_modules" in name for name in staged.files),
        reason="the payload must not carry node_modules",
    )
    names: set[str] = {line.split(sep=">")[0] for line in staged.requirements}
    check(
        condition={"fastapi", "uvicorn", "python-multipart"} <= names,
        reason=f"web requirements missing: {staged.requirements}",
    )
