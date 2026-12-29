"""Verify qualification evidence and Conjure failure propagation."""

from json import loads
from pathlib import Path
from unittest.mock import patch

import pytest

from tools.conjure.models import CommandResult
from tools_pipelines.conjure.district_qualification import main


def equal(*, first: object, second: object) -> None:
    """Fail when observed evidence differs from the expected value.

    Args:
        first: Observed value.
        second: Expected value.

    """
    if first != second:
        pytest.fail(reason=f"{first!r} != {second!r}")


@pytest.mark.parametrize("status", [0, 7])
def test_qualification_report(*, tmp_path: Path, status: int) -> None:
    """Persist evidence and preserve the underlying command status.

    Args:
        tmp_path: Isolated report directory.
        status: Simulated District command status.

    """
    output: Path = tmp_path / "report.json"
    result: CommandResult = CommandResult(
        command=("district",),
        return_code=status,
        stdout="probe evidence",
        stderr="diagnostic",
    )
    with patch(
        target="tools.conjure.local.LocalRunner.run",
        return_value=result,
    ) as execute:
        equal(
            first=main(arguments=["--output", str(object=output)]),
            second=status,
        )
        equal(
            first=execute.call_args.kwargs["command"][-4:],
            second=(
                "test",
                "integration",
                "synthetic",
                "all",
            ),
        )
        equal(
            first=execute.call_args.kwargs["timeout_seconds"],
            second=300.0,
        )
    equal(
        first=loads(s=output.read_text(encoding="utf-8"))["return_code"],
        second=status,
    )
    equal(
        first=output.with_suffix(suffix=".json.partial").exists(),
        second=False,
    )


def test_invalid_timeout() -> None:
    """Reject an unbounded execution request before starting Conjure."""
    with pytest.raises(expected_exception=SystemExit):
        main(arguments=["--timeout", "0"])
