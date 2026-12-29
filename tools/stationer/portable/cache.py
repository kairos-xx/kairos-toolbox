"""Stationer portable backend cache management."""

from __future__ import annotations

from os import environ
from os import name as os_name
from pathlib import Path
from shutil import rmtree
from sys import platform
from typing import final


@final
class Cache:
    """Locate and clean Stationer portable backend application caches."""

    @classmethod
    def clean(cls, *, name: str) -> None:
        """Remove an application's Stationer portable backend cache.

        Args:
            name: Application name.

        """
        rmtree(path=cls.root(name=name), ignore_errors=True)

    @staticmethod
    def root(*, name: str) -> Path:
        """Return platform-appropriate cache root.

        Args:
            name: Application name.

        Returns:
            The cache directory, created on demand by callers.

        """
        if os_name == "nt":
            return (
                Path(
                    environ.get(
                        "LOCALAPPDATA",
                        Path.home() / "AppData" / "Local",
                    ),
                )
                / name
            )
        if platform == "darwin":
            return Path.home() / "Library" / "Caches" / name
        return (
            Path(environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / name
        )
