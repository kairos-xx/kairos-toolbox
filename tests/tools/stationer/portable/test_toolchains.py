# Copyright (c) 2026 Project contributors.
"""Native toolchain discovery and Docker provisioning tests."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from tools.stationer.portable.models import Target
from tools.stationer.portable.toolchains import Toolchains

from .helpers import check, expect

if TYPE_CHECKING:
    import pytest

    from tools.stationer.portable.toolchains import ToolchainStatus


class ToolStatus(Protocol):
    """Describe one toolchain status consumed by these tests.

    Attributes:
        target: Target represented by the status.
        available: Whether its native toolchain is usable.

    """

    target: Target
    available: bool


def _no_tool(**_kwargs: object) -> None:
    """Report every tool as unavailable.

    Args:
        _kwargs: Lookup keyword arguments (ignored).

    """


def _all_tools(**kwargs: object) -> str:
    """Resolve every requested tool below ``/bin``.

    Args:
        kwargs: Lookup keyword arguments including ``cmd``.

    Returns:
        The fabricated tool path.

    """
    return f"/bin/{kwargs['cmd']}"


def _docker_only(**kwargs: object) -> str | None:
    """Resolve only ``docker``.

    Args:
        kwargs: Lookup keyword arguments including ``cmd``.

    Returns:
        The docker path, or ``None``.

    """
    return "/usr/bin/docker" if kwargs["cmd"] == "docker" else None


def test_statuses_report_missing_and_found_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every target reports availability from tool resolution.

    Args:
        monkeypatch: Fixture patching attributes.

    """
    monkeypatch.setattr(
        target="tools.stationer.portable.toolchains.which",
        name=_no_tool,
    )
    statuses: tuple[ToolchainStatus, ...] = Toolchains.statuses()
    expect(actual=len(statuses), expected=5)
    check(
        condition=not any(status.available for status in statuses),
        reason="missing tools make every target unavailable",
    )
    monkeypatch.setattr(
        target="tools.stationer.portable.toolchains.which",
        name=_all_tools,
    )
    monkeypatch.setattr(
        target="tools.stationer.portable.toolchains.platform",
        name="linux",
    )
    available: dict[Target, bool] = {
        status.target: status.available for status in Toolchains.statuses()
    }
    expect(actual=available[Target.LINUX_X86_64], expected=True)
    check(
        condition=available[Target.MACOS_UNIVERSAL2] is False,
        reason="macOS targets need a darwin host",
    )


def test_provision_writes_a_docker_wrapper_once(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Missing Linux compilers get a cached Docker wrapper.

    Args:
        monkeypatch: Fixture patching attributes.
        tmp_path: Isolated home directory.

    """
    expect(actual=Toolchains.provision(names=("clang",)), expected=None)
    monkeypatch.setattr(
        target="tools.stationer.portable.toolchains.which",
        name=_no_tool,
    )
    expect(
        actual=Toolchains.provision(names=("x86_64-linux-musl-gcc",)),
        expected=None,
    )
    monkeypatch.setattr(
        target="tools.stationer.portable.toolchains.which",
        name=_docker_only,
    )
    monkeypatch.setattr(target="pathlib.Path.home", name=lambda: tmp_path)
    wrapper: str | None = Toolchains.provision(
        names=("x86_64-linux-musl-gcc",),
    )
    check(condition=wrapper is not None, reason="a wrapper is provisioned")
    if wrapper is not None:
        path: Path = Path(wrapper)
        check(condition=path.is_file(), reason="the wrapper exists")
        content: str = path.read_text(encoding="utf-8")
        check(
            condition="linux/amd64" in content,
            reason="the wrapper targets the amd64 platform",
        )
        second: str | None = Toolchains.provision(
            names=("x86_64-linux-musl-gcc",),
        )
        expect(actual=second, expected=wrapper)
    arm: str | None = Toolchains.provision(names=("aarch64-linux-musl-gcc",))
    check(
        condition=(
            arm is not None
            and "linux/arm64" in Path(arm).read_text(encoding="utf-8")
        ),
        reason="arm64 compilers get an arm wrapper",
    )
