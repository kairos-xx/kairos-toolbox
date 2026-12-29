"""Reject unsafe resource names and malformed packaged compatibility data."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from hook_shipyard import migrations as migration_module
from hook_shipyard import templates as template_module
from hook_shipyard.migrations import suffixes
from hook_shipyard.templates import render_template, template_messages

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path


@pytest.mark.parametrize("name", ["../outside.tmd", "/outside.tmd", "x\\y"])
def test_template_paths_stay_inside_resources(name: str) -> None:
    """Reject traversal before opening any resource.

    Args:
        name: Invalid relative template name.

    """
    with pytest.raises(expected_exception=ValueError, match="resource"):
        _ = render_template(package="hook_shipyard", name=name, values={})


def test_message_templates_require_string_maps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Refuse non-message data instead of silently coercing it.

    Args:
        monkeypatch: Isolates the packaged resource reader.

    """

    def invalid_template(
        *,
        package: str,
        name: str,
        values: Mapping[str, str],
    ) -> str:
        """Return a deliberately malformed message mapping.

        Args:
            package: Trusted package name.
            name: Resource name.
            values: Explicit substitutions.

        Returns:
            Invalid message data.

        """
        del package, name, values
        return '{"label": 4}'

    monkeypatch.setattr(
        target=template_module,
        name="render_template",
        value=invalid_template,
    )
    with pytest.raises(expected_exception=ValueError, match="string mapping"):
        _ = template_messages(package="hook_shipyard", name="labels.tmd")


def test_migration_names_cannot_escape_sidecars(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Refuse malformed compatibility metadata before selecting a ledger.

    Args:
        tmp_path: Isolated package resources.
        monkeypatch: Replaces only the resource anchor.

    """
    directory: Path = tmp_path / "resources"
    directory.mkdir()
    _ = (directory / "migrations.json").write_text(
        data='{"receipts": ["../foreign"]}',
    )

    def package_files(*, anchor: str) -> Path:
        """Return isolated compatibility resources.

        Args:
            anchor: Package name.

        Returns:
            Temporary package root.

        """
        del anchor
        return tmp_path

    monkeypatch.setattr(
        target=migration_module,
        name="files",
        value=package_files,
    )
    with pytest.raises(expected_exception=ValueError, match="migration"):
        _ = suffixes(kind="receipts")
