"""Discover native compiler toolchains."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from shutil import which
from sys import platform

from tools.stationer.portable.models import Target


@dataclass(frozen=True, slots=True, kw_only=True)
class ToolchainStatus:
    """Describe toolchain availability for one target.

    Attributes:
        target: Build target the status describes.
        available: Whether every required tool resolved.
        tools: Resolved tool paths, or the unmet specification.

    """

    target: Target
    available: bool
    tools: tuple[str, ...]


class Toolchains:
    """Discover compilers used by Stationer portable backend."""

    @staticmethod
    def statuses() -> tuple[ToolchainStatus, ...]:
        """Return availability for every target.

        Returns:
            One status per supported target.

        """
        requirements: dict[Target, tuple[str, ...]] = {
            Target.WINDOWS_X86_64: (
                "x86_64-w64-mingw32-gcc",
                "x86_64-w64-mingw32-windres",
            ),
            Target.WINDOWS_ARM64: (
                "aarch64-w64-mingw32-gcc",
                "aarch64-w64-mingw32-windres",
            ),
            Target.LINUX_X86_64: (
                "x86_64-linux-musl-gcc|x86_64-linux-gnu-gcc",
            ),
            Target.LINUX_ARM64: (
                "aarch64-linux-musl-gcc|aarch64-linux-gnu-gcc",
            ),
            Target.MACOS_UNIVERSAL2: ("clang", "lipo", "iconutil"),
        }
        statuses: list[ToolchainStatus] = []
        for target, specifications in requirements.items():
            found: list[str] = []
            available: bool = True
            for specification in specifications:
                alternatives: tuple[str, ...] = tuple(
                    specification.split(sep="|"),
                )
                resolved: str | None = next(
                    (
                        path
                        for alternative in alternatives
                        if (path := which(cmd=alternative)) is not None
                    ),
                    None,
                )
                if resolved is None:
                    available = False
                    found.append(specification)
                else:
                    found.append(resolved)
            if target is Target.MACOS_UNIVERSAL2 and platform != "darwin":
                available = False
            statuses.append(
                ToolchainStatus(
                    target=target,
                    available=available,
                    tools=tuple(found),
                ),
            )
        return tuple(statuses)

    @staticmethod
    def provision(*, names: tuple[str, ...]) -> str | None:
        """Create a Docker-backed Linux compiler when none is installed.

        Args:
            names: Missing compiler alternatives.

        Returns:
            Executable wrapper path, or ``None`` for unsupported tools.

        """
        linux_names: frozenset[str] = frozenset(
            {
                "x86_64-linux-musl-gcc",
                "x86_64-linux-gnu-gcc",
                "aarch64-linux-musl-gcc",
                "aarch64-linux-gnu-gcc",
            },
        )
        if not linux_names.intersection(names) or which(cmd="docker") is None:
            return None
        architecture: str = (
            "amd64" if names[0].startswith("x86_64") else "arm64"
        )
        cache: Path = (
            Path.home() / ".cache" / "stationer" / "toolchains" / names[0]
        )
        if not cache.is_file():
            template: Path = (
                Path(__file__).parent / "native" / "docker-compiler.sh.tmpl"
            )
            cache.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            _ = cache.write_text(
                data=template.read_text(encoding="utf-8").replace(
                    "__DOCKER_PLATFORM__",
                    f"linux/{architecture}",
                ),
                encoding="utf-8",
            )
            cache.chmod(mode=0o700)
        return str(object=cache)
