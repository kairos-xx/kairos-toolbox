# Copyright (c) 2026 MultiTunnel contributors.
"""Execute the dashboard's browserless JavaScript regression suite."""

from __future__ import annotations

from pathlib import Path
from shutil import which
from subprocess import CompletedProcess, run


def test_dashboard_javascript_behaviors() -> None:
    """Verify authenticated dashboard behavior using the Node test runner.

    Raises:
        RuntimeError: Node.js is not available in the test environment.
        AssertionError: A browserless dashboard regression test fails.

    """
    executable: str | None = which(cmd="node")
    if executable is None:
        msg: str = "Node.js is required to run dashboard security tests"
        raise RuntimeError(msg)
    regression_suite: Path = (
        Path(__file__).parent / "web" / "dashboard.test.mjs"
    )
    result: CompletedProcess[str] = run(
        args=[
            executable,
            "--experimental-test-coverage",
            "--test",
            str(object=regression_suite),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if result.returncode:
        msg = (
            "Dashboard JavaScript tests failed:\n"
            f"{result.stdout}\n{result.stderr}"
        )
        raise AssertionError(msg)
