"""Verify consumer installers select native targets and preserve user scope."""

from __future__ import annotations

from sys import executable
from typing import TYPE_CHECKING

import pytest
from hook_shipyard.installer import Integration, main

from hook.tools.district.cursor import CursorHooks
from tests.tools.stationer.helpers import expect

if TYPE_CHECKING:
    from pathlib import Path


def test_installer_round_trip(tmp_path: Path) -> None:
    """Exercise list, all, install and uninstall through the shared CLI.

    Args:
        tmp_path: Isolated native client root.

    """
    integration: Integration = Integration(
        name="district",
        targets={"cursor": CursorHooks},
        launcher=executable,
    )
    for options in (
        ["--list-targets"],
        ["--all"],
        ["--targets", "cursor", "--uninstall"],
    ):
        expect(
            actual=main(
                integration=integration,
                arguments=["--root", str(object=tmp_path), *options],
            ),
            expected=0,
        )


@pytest.mark.parametrize(
    "options",
    [
        [],
        ["--target", "unknown"],
        ["--target", "cursor", "--launcher", "/missing/launcher"],
    ],
)
def test_installer_refusals(tmp_path: Path, options: list[str]) -> None:
    """Reject missing choices and launchers before changing native hooks.

    Args:
        tmp_path: Isolated native client root.
        options: Invalid noninteractive request.

    """
    with pytest.raises(expected_exception=SystemExit) as error:
        _ = main(
            integration=Integration(
                name="district",
                targets={"cursor": CursorHooks},
                launcher=executable,
            ),
            arguments=["--root", str(object=tmp_path), *options],
        )
    expect(actual=error.value.code, expected=2)
