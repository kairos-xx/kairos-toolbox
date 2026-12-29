"""Package District with its canonical root hook integration."""

from __future__ import annotations

from contextlib import contextmanager
from os import chdir
from pathlib import Path
from shutil import copytree, ignore_patterns
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

from setuptools import build_meta

if TYPE_CHECKING:
    from collections.abc import Generator
type Settings = dict[str, str | list[str]] | None


def build_wheel(
    wheel_directory: str,
    config_settings: Settings = None,
    metadata_directory: str | None = None,
) -> str:
    """Build a wheel from a self-contained temporary source tree.

    Args:
        wheel_directory: Output artifact directory.
        config_settings: Standard build backend settings.
        metadata_directory: Optional previously generated metadata.

    Returns:
        Built wheel filename.

    """
    output: str = str(object=Path(wheel_directory).resolve())
    metadata: str | None = (
        str(object=Path(metadata_directory).resolve())
        if metadata_directory
        else None
    )
    with staged():
        return build_meta.build_wheel(
            wheel_directory=output,
            config_settings=config_settings,
            metadata_directory=metadata,
        )


def build_sdist(
    sdist_directory: str,
    config_settings: Settings = None,
) -> str:
    """Build a source archive whose paths never escape the archive root.

    Args:
        sdist_directory: Output directory.
        config_settings: Standard build backend settings.

    Returns:
        Built source archive filename.

    """
    output: str = str(object=Path(sdist_directory).resolve())
    with staged():
        return build_meta.build_sdist(
            sdist_directory=output,
            config_settings=config_settings,
        )


def build_editable(
    wheel_directory: str,
    config_settings: Settings = None,
    metadata_directory: str | None = None,
) -> str:
    """Map editable imports directly to their canonical repository paths.

    Args:
        wheel_directory: Output directory.
        config_settings: Standard backend settings.
        metadata_directory: Optional prepared metadata.

    Returns:
        Editable wheel filename.

    """
    return build_meta.build_editable(
        wheel_directory=wheel_directory,
        config_settings=config_settings,
        metadata_directory=metadata_directory,
    )


def prepare_metadata_for_build_wheel(
    metadata_directory: str,
    config_settings: Settings = None,
) -> str:
    """Generate metadata in isolation without modifying hook source paths.

    Args:
        metadata_directory: Output metadata directory.
        config_settings: Standard backend settings.

    Returns:
        Metadata directory name.

    """
    output: str = str(object=Path(metadata_directory).resolve())
    with staged():
        return build_meta.prepare_metadata_for_build_wheel(
            metadata_directory=output,
            config_settings=config_settings,
        )


def prepare_metadata_for_build_editable(
    metadata_directory: str,
    config_settings: Settings = None,
) -> str:
    """Generate editable metadata against the canonical source tree.

    Args:
        metadata_directory: Output metadata directory.
        config_settings: Standard backend settings.

    Returns:
        Metadata directory name.

    """
    return build_meta.prepare_metadata_for_build_editable(
        metadata_directory=metadata_directory,
        config_settings=config_settings,
    )


@contextmanager
def staged() -> Generator[None]:
    """Stage both source roots inside one disposable packaging directory.

    Yields:
        A current directory with archive-relative package mappings.

    Raises:
        FileNotFoundError: When the canonical hook implementation is absent.

    """
    source: Path = Path(__file__).resolve().parent
    hooks: Path = source.parent.parent / "hook"
    if not (hooks / "tools" / "district").is_dir():
        hooks = source / "integrations" / "hook"
    if not (hooks / "tools" / "district").is_dir():
        msg: str = "District packaging requires hook/tools/district"
        raise FileNotFoundError(msg)
    previous: Path = Path.cwd()
    root: Path = (
        source.parent.parent
        if hooks == source.parent.parent / "hook"
        else source
    )
    workspace: Path = (
        root / "artifacts" / "hook" / "tools" / "district" / "build"
    )
    workspace.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(
        prefix="district-package-",
        dir=workspace,
    ) as directory:
        target: Path = Path(directory) / "source"
        _ = copytree(
            src=source,
            dst=target,
            ignore=ignore_patterns(
                "build",
                "dist",
                "artifacts",
                "*.egg-info",
                "__pycache__",
                ".*",
                "integrations",
            ),
        )
        _ = copytree(
            src=hooks,
            dst=target / "integrations" / "hook",
            ignore=ignore_patterns(
                "build",
                "dist",
                "artifacts",
                "*.egg-info",
                "__pycache__",
                ".*",
            ),
        )
        mcp_source: Path = source.parent.parent / "mcp"
        if not (mcp_source / "tools" / "district").is_dir():
            mcp_source = source / "integrations" / "mcp"
        _ = copytree(
            src=mcp_source,
            dst=target / "integrations" / "mcp",
            ignore=ignore_patterns(
                "build",
                "dist",
                "artifacts",
                "*.egg-info",
                "__pycache__",
                ".*",
                "external",
            ),
        )
        monitor: Path = source.parent.parent / "frontend/monitor/web"
        if not monitor.is_dir():
            monitor = source / "web/monitor"
        if monitor.resolve() != (source / "web/monitor").resolve():
            _ = copytree(src=monitor, dst=target / "web/monitor")
        project: Path = target / "pyproject.toml"
        _ = project.write_text(
            data=project.read_text(encoding="utf-8")
            .replace(
                '"hook" = "../../hook"',
                '"hook" = "integrations/hook"',
            )
            .replace(
                '"mcp" = "../../mcp"',
                '"mcp" = "integrations/mcp"',
            )
            .replace(
                '"../../artifacts/hook/tools/district/',
                '"build/',
            ),
            encoding="utf-8",
        )
        chdir(path=target)
        try:
            yield
        finally:
            chdir(path=previous)
