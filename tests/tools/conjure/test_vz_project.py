"""Tests for Apple Silicon image declarations and the host-support rule."""

from __future__ import annotations

from pathlib import Path
from typing import Final, final

import pytest

from tools.conjure.qemu_images import ExportError, RegistrySpec
from tools.conjure.worker_project import (
    HostRequirement,
    QemuImageRequest,
    VzImageRequest,
    WorkerProject,
    select_images,
    supported_images,
)

from .helpers import expect


@final
class Constants:
    """Group module-level constants.

    Attributes:
        apple_silicon: Grouped module constant.

    """

    apple_silicon: Final[tuple[str, str]] = ("Darwin", "arm64")


def _vz(*, name: str = "macos-arm64-vz") -> VzImageRequest:
    """Create one Apple Silicon image declaration.

    Args:
        name: Output image name.

    Returns:
        A declaration with the default host requirement.

    """
    return VzImageRequest(name=name, ipsw=Path("restore.ipsw"))


def _project(*, tmp_path: Path) -> WorkerProject:
    """Create a project mixing a QEMU image and an Apple Silicon image.

    Args:
        tmp_path: Project destination.

    Returns:
        A project with one image of each backend.

    """
    return WorkerProject(
        destination=tmp_path,
        qemu_images=(
            QemuImageRequest(
                source=RegistrySpec(
                    name="linux-arm64",
                    registry="bento",
                    box="ubuntu-26.04",
                    version="202606.01.0",
                    provider="utm",
                    architecture="arm64",
                ),
            ),
        ),
        vz_images=(_vz(),),
    )


@pytest.mark.parametrize(
    argnames=("system", "machine", "expected"),
    argvalues=[
        ("Darwin", "arm64", True),
        ("Darwin", "x86_64", False),
        ("Linux", "arm64", False),
        ("Linux", "x86_64", False),
        ("Windows", "ARM64", False),
        ("Windows", "AMD64", False),
    ],
)
def test_only_macos_on_apple_silicon_satisfies_the_default_requirement(
    *,
    system: str,
    machine: str,
    expected: bool,
) -> None:
    """The default requirement is exactly macOS on arm64.

    Args:
        system: Host operating system name.
        machine: Host machine type.
        expected: Whether the host is supported.

    """
    expect(
        actual=_vz().host.accepts(system=system, machine=machine),
        expected=expected,
    )


def test_requirement_matches_any_listed_machine() -> None:
    """A requirement can list several machine types."""
    requirement: HostRequirement = HostRequirement(
        system="Linux",
        machines=("x86_64", "AMD64"),
        label="Linux on x86-64",
    )
    expect(
        actual=requirement.accepts(system="Linux", machine="AMD64"),
        expected=True,
    )
    expect(
        actual=requirement.accepts(system="Linux", machine="arm64"),
        expected=False,
    )


def test_unsupported_hosts_silently_lose_the_apple_silicon_image(
    tmp_path: Path,
) -> None:
    """An Intel Mac, Linux or Windows host never sees the arm64 image.

    Args:
        tmp_path: Project destination.

    """
    project: WorkerProject = _project(tmp_path=tmp_path)
    for system, machine in (
        ("Darwin", "x86_64"),
        ("Linux", "x86_64"),
        ("Windows", "AMD64"),
    ):
        selected: WorkerProject = supported_images(
            project=project,
            system=system,
            machine=machine,
        )
        expect(actual=selected.vz_images, expected=())
        expect(actual=selected.qemu_images, expected=project.qemu_images)


def test_apple_silicon_hosts_keep_the_image(tmp_path: Path) -> None:
    """A supported host keeps every declared image.

    Args:
        tmp_path: Project destination.

    """
    project: WorkerProject = _project(tmp_path=tmp_path)
    expect(
        actual=supported_images(
            project=project,
            system=Constants.apple_silicon[0],
            machine=Constants.apple_silicon[1],
        ),
        expected=project,
    )


def test_unnamed_selection_on_an_unsupported_host_is_not_an_error(
    tmp_path: Path,
) -> None:
    """Building everything on a PC just skips the Apple Silicon image.

    Args:
        tmp_path: Project destination.

    """
    selected: WorkerProject = select_images(
        project=_project(tmp_path=tmp_path),
        names=(),
        system="Linux",
        machine="x86_64",
    )
    expect(actual=selected.vz_images, expected=())
    expect(actual=len(selected.qemu_images), expected=1)


def test_naming_an_unsupported_image_explains_why(tmp_path: Path) -> None:
    """An explicit request for an unsupported image is reported.

    Args:
        tmp_path: Project destination.

    """
    with pytest.raises(
        expected_exception=ExportError,
        match="macos-arm64-vz needs macOS on Apple Silicon",
    ):
        _ = select_images(
            project=_project(tmp_path=tmp_path),
            names=("macos-arm64-vz",),
            system="Linux",
            machine="x86_64",
        )


def test_naming_a_supported_image_selects_only_it(tmp_path: Path) -> None:
    """A supported host can pick the Apple Silicon image by name.

    Args:
        tmp_path: Project destination.

    """
    selected: WorkerProject = select_images(
        project=_project(tmp_path=tmp_path),
        names=("macos-arm64-vz",),
        system=Constants.apple_silicon[0],
        machine=Constants.apple_silicon[1],
    )
    expect(
        actual=tuple(request.name for request in selected.vz_images),
        expected=("macos-arm64-vz",),
    )
    expect(actual=selected.qemu_images, expected=())


def test_unknown_names_list_only_images_the_host_can_use(
    tmp_path: Path,
) -> None:
    """The list of valid names never advertises an unsupported image.

    Args:
        tmp_path: Project destination.

    """
    with pytest.raises(expected_exception=ExportError) as caught:
        _ = select_images(
            project=_project(tmp_path=tmp_path),
            names=("nope",),
            system="Linux",
            machine="x86_64",
        )
    message: str = str(object=caught.value)
    expect(actual="linux-arm64" in message, expected=True)
    expect(actual="macos-arm64-vz" in message, expected=False)


def test_names_must_be_unique_across_backends(tmp_path: Path) -> None:
    """A QEMU and an Apple Silicon image cannot share a name.

    Args:
        tmp_path: Project destination.

    """
    with pytest.raises(
        expected_exception=ValueError,
        match="unique across backends",
    ):
        _ = WorkerProject(
            destination=tmp_path,
            qemu_images=_project(tmp_path=tmp_path).qemu_images,
            vz_images=(_vz(name="linux-arm64"),),
        )
