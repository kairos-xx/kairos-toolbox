# Copyright (c) 2026 Project contributors.
"""Load and inspect a Stationer build manifest.

Stationer turns one Python project into distributable artifacts per
platform — Docker cells on Linux, PyInstaller bundles on macOS and
Windows — driven by a single TOML manifest.  Before anything is built,
:class:`ManifestLoader` validates the whole document into a
:class:`BuildConfiguration`: required keys, resolvable paths, per-platform
matrices.

This example feeds the manifest shipped at
``templates/stationer.example.toml`` beside this script through that
loader,
against a throwaway project tree containing the one file validation
demands (the entrypoint).  Only ``macos`` and ``linux`` are selected —
the ``windows`` section needs a real SSH identity file, which the example
deliberately skips.
"""

from __future__ import annotations

from pathlib import Path
from shutil import rmtree
from sys import stdout
from typing import Final, final

from tools.stationer.builder import BuildConfiguration, ManifestLoader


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
        / "stationer"
    )


def _line(*, text: str) -> None:
    """Write one example output line.

    Args:
        text: Line body to write.

    """
    _ = stdout.write(text + "\n")


def main() -> int:
    """Run the manifest-loading demonstration.

    Returns:
        Exit status.

    """
    _line(text="== Stationer: manifest inspection ==")
    example: Path = Constants.artifacts
    rmtree(path=example, ignore_errors=True)
    project: Path = example / "my_app"
    entrypoint: Path = project / "src" / "my_app" / "__main__.py"
    entrypoint.parent.mkdir(parents=True, exist_ok=True)
    entrypoint.write_text(
        data='"""Demo application entry point."""\n',
        encoding="utf-8",
    )
    _line(text=f"stub project staged at {project}")
    manifest: Path = (
        Path(__file__).resolve().parent
        / "templates"
        / "stationer.example.toml"
    )
    config: BuildConfiguration = ManifestLoader.load(
        manifest=manifest,
        project_root=project,
        platforms=("macos", "linux"),
    )
    _line(text="project:")
    _line(text=f"  name:       {config.project.name}")
    _line(text=f"  version:    {config.project.version}")
    _line(text=f"  identifier: {config.project.identifier}")
    _line(text=f"  entrypoint: {config.project.entrypoint}")
    _line(text=f"  console:    {config.project.console}")
    _line(text="linux (Docker cells):")
    _line(text=f"  glibc image:      {config.linux.image}")
    _line(text=f"  musl image:       {config.linux.musl_image}")
    _line(text=f"  docker platforms: {config.linux.docker_platforms}")
    _line(text=f"  maintainer:       {config.linux.maintainer}")
    _line(text="macos (PyInstaller):")
    _line(text=f"  python:           {config.macos.python}")
    _line(text=f"  signing identity: {config.macos.signing_identity}")
    _line(
        text=(
            "windows: skipped — needs an SSH identity file for the "
            "guest builder"
        ),
    )
    return 0
