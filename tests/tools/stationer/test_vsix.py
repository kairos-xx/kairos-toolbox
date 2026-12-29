"""Verify deterministic VSIX packaging and installer isolation."""

from __future__ import annotations

from importlib import import_module
from json import dumps, loads
from sys import modules
from typing import TYPE_CHECKING, Protocol, cast
from unittest.mock import patch
from zipfile import ZipFile

import pytest

from tests.tools.stationer.helpers import check, expect
from tools.stationer.vsix import build, is_current
from tools.stationer.vsix import main as package_main

if TYPE_CHECKING:
    from pathlib import Path
    from types import ModuleType


class Entrypoint(Protocol):
    """Describe each standalone installer's noninteractive entry point."""

    def __call__(self, *, arguments: tuple[str, ...]) -> int:
        """Run an explicit mode.

        Args:
            arguments: CLI arguments without the executable name.

        Returns:
            Process exit status.

        """
        ...


class Installation(Protocol):
    """Describe the public installer action used by fixture editors."""

    def install(self, *, editor: object) -> None:
        """Install to an explicitly selected test editor.

        Args:
            editor: Disposable editor fixture.

        """
        ...


@pytest.mark.parametrize(
    "plugin",
    [
        "close_deleted_editors",
        "devin_remote_control",
        "open_selected_editor_panel",
        "simple_web_server",
    ],
)
def test_package_only_never_discovers_or_installs(plugin: str) -> None:
    """Build-only dispatch skips every editor discovery and install path.

    Args:
        plugin: Plugin owning the standalone installer.

    """
    module: ModuleType = import_module(name=f"plugins.{plugin}.install")
    main: Entrypoint = cast(typ="Entrypoint", val=module.main)
    with (
        patch(
            target=f"plugins.{plugin}.install.Installer.discover",
            side_effect=AssertionError("Build attempted editor discovery"),
        ),
        patch(target=f"plugins.{plugin}.install.run") as package,
    ):
        expect(actual=main(arguments=("--package-only",)), expected=0)
        package.assert_called_once()
        arguments: tuple[str, ...] = package.call_args.kwargs["args"]
        check(
            condition=arguments[-1].endswith(f"artifacts/plugins/{plugin}"),
            reason="Installer selected the wrong artifact root",
        )


def test_archives_match_source_and_repeat_identically(tmp_path: Path) -> None:
    """Package runtime bytes, escaped metadata and deterministic ZIP records.

    Args:
        tmp_path: Isolated source and output roots.

    """
    project: Path = tmp_path / "plugin"
    source: Path = project / "src"
    source.mkdir(parents=True)
    _ = (source / "package.json").write_text(
        data=dumps(
            obj={
                "name": "example",
                "version": "1.2.3",
                "publisher": "local",
                "displayName": "Example & useful",
                "main": "extension.js",
            },
        ),
    )
    _ = (source / "extension.js").write_text(
        data="exports.activate = () => {};",
    )
    _ = (source / ".env").write_text(data="PRIVATE=not-for-release")
    output: Path = tmp_path / "artifacts"
    archive, extension = build(project=project, output=output)
    before: tuple[bytes, bytes] = archive.read_bytes(), extension.read_bytes()
    _ = build(project=project, output=output)
    expect(
        actual=(archive.read_bytes(), extension.read_bytes()),
        expected=before,
    )
    with ZipFile(file=extension) as bundle:
        expect(
            actual=bundle.read(name="extension/extension.js"),
            expected=(source / "extension.js").read_bytes(),
        )
        expect(
            actual=loads(s=bundle.read(name="extension/package.json"))["name"],
            expected="example",
        )
        check(
            condition=b"Example &amp; useful"
            in bundle.read(
                name="extension.vsixmanifest",
            ),
            reason="Manifest metadata was not XML escaped",
        )
        check(
            condition=not any(".env" in name for name in bundle.namelist()),
            reason="Private dotfile leaked into archive",
        )


def test_freshness_uses_contents_and_detects_archive_tampering(
    tmp_path: Path,
) -> None:
    """Refuse changed source and mismatched runtime bytes at the same version.

    Args:
        tmp_path: Isolated source and artifact roots.

    """
    source: Path = tmp_path / "project" / "src"
    source.mkdir(parents=True)
    _ = (source / "package.json").write_text(
        data=dumps(
            obj={
                "name": "example",
                "version": "1.2.3",
                "publisher": "local",
            },
        ),
    )
    script: Path = source / "extension.js"
    _ = script.write_text(data="first")
    _, archive = build(project=source.parent, output=tmp_path / "artifacts")
    expect(
        actual=is_current(project=source.parent, archive=archive),
        expected=True,
    )
    _ = script.write_text(data="other")
    expect(
        actual=is_current(project=source.parent, archive=archive),
        expected=False,
    )
    _ = build(project=source.parent, output=archive.parent)
    expect(
        actual=is_current(project=source.parent, archive=archive),
        expected=True,
    )
    with ZipFile(file=archive, mode="a") as bundle:
        bundle.writestr(zinfo_or_arcname="extension/unexpected.js", data="bad")
    expect(
        actual=is_current(project=source.parent, archive=archive),
        expected=False,
    )
    expect(
        actual=is_current(project=tmp_path / "absent-source", archive=archive),
        expected=None,
    )


@pytest.mark.parametrize("explicit", [False, True])
def test_installer_refreshes_auto_selection_but_refuses_stale_override(
    tmp_path: Path,
    *,
    explicit: bool,
) -> None:
    """Never install a stale explicit archive or silently skip an auto rebuild.

    Args:
        tmp_path: Disposable plugin and artifact root.
        explicit: Whether the operator chose the archive explicitly.

    """
    module: ModuleType = import_module(
        name="plugins.close_deleted_editors.install",
    )
    project: Path = tmp_path / "plugins" / "close_deleted_editors"
    source: Path = project / "src"
    source.mkdir(parents=True)
    _ = (source / "package.json").write_text(
        data=dumps(
            obj={
                "name": "close-deleted-editors",
                "version": "1.0.0",
                "publisher": "local",
            },
        ),
    )
    output: Path = tmp_path / "artifacts/plugins/close_deleted_editors"
    _, archive = build(project=project, output=output)
    installer: Installation = cast(
        typ="Installation",
        val=module.Installer(
            project=project,
            package_path=archive if explicit else None,
        ),
    )
    editor: object = module.Editor(
        identifier="code",
        label="Test Editor",
        command="editor-test",
        extensions=tmp_path / "extensions",
    )
    with patch(target="plugins.close_deleted_editors.install.run") as process:
        process.return_value.returncode = 3
        if explicit:
            with pytest.raises(expected_exception=ValueError, match="stale"):
                installer.install(editor=editor)
            expect(actual=process.call_count, expected=1)
        else:
            installer.install(editor=editor)
            expect(actual=process.call_count, expected=3)
            calls: list[tuple[str, ...]] = [
                call.kwargs["args"] for call in process.call_args_list
            ]
            check(condition="--verify" in calls[0], reason="No source check")
            check(condition="--output" in calls[1], reason="No stale rebuild")
            check(
                condition="--install-extension" in calls[2],
                reason="Selected archive was not installed",
            )


@pytest.mark.parametrize(
    ("manifest", "error"),
    [
        ("[]", TypeError),
        (
            '{"name":"../escape","version":"1.0.0","publisher":"local"}',
            ValueError,
        ),
    ],
)
def test_invalid_manifests_produce_no_archives(
    tmp_path: Path,
    manifest: str,
    error: type[Exception],
) -> None:
    """Reject unsafe archive identifiers before creating output files.

    Args:
        tmp_path: Isolated source root.
        manifest: Invalid extension metadata.
        error: Expected validation failure.

    """
    source: Path = tmp_path / "src"
    source.mkdir()
    _ = (source / "package.json").write_text(data=manifest)
    with pytest.raises(expected_exception=error):
        _ = build(project=tmp_path, output=tmp_path / "output")
    check(
        condition=not (tmp_path / "output").exists(),
        reason="Partial output",
    )


def test_cli_build_verify_stale_and_source_unavailable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise documented CLI exit statuses without installing an extension.

    Args:
        tmp_path: Isolated source and output root.
        monkeypatch: Supplies explicit process arguments.

    """
    source: Path = tmp_path / "project/src"
    source.mkdir(parents=True)
    _ = (source / "package.json").write_text(
        data='{"name":"example","version":"1.0.0","publisher":"local"}',
    )
    base: list[str] = ["vsix", "--project", str(object=source.parent)]
    output: Path = tmp_path / "artifacts"
    monkeypatch.setattr(
        target=modules["sys"],
        name="argv",
        value=[*base, "--output", str(object=output)],
    )
    expect(actual=package_main(), expected=0)
    archive: Path = output / "example-1.0.0.vsix"
    monkeypatch.setattr(
        target=modules["sys"],
        name="argv",
        value=[*base, "--verify", str(object=archive)],
    )
    expect(actual=package_main(), expected=0)
    _ = (source / "changed.js").write_text(data="new source")
    expect(actual=package_main(), expected=3)
    monkeypatch.setattr(
        target=modules["sys"],
        name="argv",
        value=[
            "vsix",
            "--project",
            str(object=tmp_path / "absent"),
            "--verify",
            str(object=archive),
        ],
    )
    expect(actual=package_main(), expected=0)
    monkeypatch.setattr(target=modules["sys"], name="argv", value=base)
    with pytest.raises(expected_exception=SystemExit):
        _ = package_main()


@pytest.mark.parametrize("marker", ["{}", "bad JSON", "x" * 4097])
def test_untrusted_freshness_markers_are_never_accepted(
    tmp_path: Path,
    marker: str,
) -> None:
    """Treat missing, malformed and oversized marker data as stale.

    Args:
        tmp_path: Isolated source and archive root.
        marker: Invalid bounded marker content.

    """
    source: Path = tmp_path / "src"
    source.mkdir()
    archive: Path = tmp_path / "untrusted.vsix"
    with ZipFile(file=archive, mode="w") as bundle:
        bundle.writestr(
            zinfo_or_arcname="extension/.shipyard-source.json",
            data=marker,
        )
    expect(
        actual=is_current(project=tmp_path, archive=archive),
        expected=False,
    )


def test_source_symlink_cannot_publish_external_files(tmp_path: Path) -> None:
    """Reject source links rather than following files outside the source tree.

    Args:
        tmp_path: Isolated source and external file.

    """
    source: Path = tmp_path / "src"
    source.mkdir()
    _ = (source / "package.json").write_text(
        data='{"name":"example","version":"1.0.0","publisher":"local"}',
    )
    secret: Path = tmp_path / "outside.txt"
    _ = secret.write_text(data="private")
    (source / "linked.txt").symlink_to(target=secret)
    with pytest.raises(expected_exception=ValueError, match="symbolic"):
        _ = build(project=tmp_path, output=tmp_path / "artifacts")
