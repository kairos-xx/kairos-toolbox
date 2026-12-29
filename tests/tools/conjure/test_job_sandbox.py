"""Tests for the locked-down container command builder."""

from __future__ import annotations

import pytest

from tools.conjure.job_sandbox import (
    SandboxError,
    SandboxLimits,
    build_run_command,
)

from .helpers import check, expect


def _command(*, mount: str | None = None) -> list[str]:
    """Build a command with default limits.

    Args:
        mount: Optional read-only host mount.

    Returns:
        The argument list.

    """
    return build_run_command(
        docker_command=("docker",),
        name="job-1",
        image="python@sha256:" + "a" * 64,
        command=("python", "main.py"),
        limits=SandboxLimits(mount=mount),
    )


def test_every_privilege_is_dropped() -> None:
    """The command removes network, capabilities and writable root."""
    arguments: list[str] = _command()
    for flag in ("--read-only", "--cap-drop", "--pids-limit", "--tmpfs"):
        check(condition=flag in arguments, reason=f"{flag} missing")
    expect(actual=arguments[arguments.index("--network") + 1], expected="none")
    expect(actual=arguments[arguments.index("--cap-drop") + 1], expected="ALL")
    expect(
        actual=arguments[arguments.index("--user") + 1],
        expected="65534:65534",
    )
    check(
        condition="no-new-privileges" in arguments,
        reason="privilege escalation not blocked",
    )


def test_swap_equals_memory() -> None:
    """Swap cannot exceed the memory limit."""
    arguments: list[str] = _command()
    expect(
        actual=arguments[arguments.index("--memory-swap") + 1],
        expected=arguments[arguments.index("--memory") + 1],
    )


def test_options_end_before_the_image() -> None:
    """The image and command follow ``--`` so they cannot be options."""
    arguments: list[str] = _command()
    expect(actual=arguments[-4:-3], expected=["--"])
    expect(actual=arguments[-2:], expected=["python", "main.py"])


def test_mount_is_read_only() -> None:
    """A host directory is mounted read-only at the workspace."""
    arguments: list[str] = _command(mount="/data/job")
    check(
        condition="/data/job:/workspace:ro" in arguments,
        reason="mount not read-only",
    )


@pytest.mark.parametrize(
    argnames=("cpus", "memory_mb", "pids"),
    argvalues=[
        (0.0, 512, 128),
        (99.0, 512, 128),
        (1.0, 0, 128),
        (1.0, 10**9, 128),
        (1.0, 512, 0),
        (1.0, 512, 10**6),
    ],
)
def test_out_of_range_limits_are_rejected(
    cpus: float,
    memory_mb: int,
    pids: int,
) -> None:
    """Limits outside the policy never construct.

    Args:
        cpus: CPU limit.
        memory_mb: Memory limit.
        pids: Process limit.

    """
    with pytest.raises(expected_exception=SandboxError, match="limit"):
        _ = SandboxLimits(cpus=cpus, memory_mb=memory_mb, pids=pids)


@pytest.mark.parametrize(argnames="name", argvalues=["", "-x", "a b", "a;b"])
def test_bad_names_are_rejected(name: str) -> None:
    """Container names must be plain identifiers.

    Args:
        name: Candidate name.

    """
    with pytest.raises(expected_exception=SandboxError, match="name"):
        _ = build_run_command(
            docker_command=("docker",),
            name=name,
            image="img",
            command=(),
            limits=SandboxLimits(),
        )


def test_option_like_images_are_rejected() -> None:
    """An image beginning with a dash is refused."""
    with pytest.raises(expected_exception=SandboxError, match="image"):
        _ = build_run_command(
            docker_command=("docker",),
            name="job",
            image="--privileged",
            command=(),
            limits=SandboxLimits(),
        )
