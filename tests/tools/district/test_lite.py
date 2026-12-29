# Copyright (c) 2026 Project contributors.
"""District lite archive, shell, and host-token contract tests."""

from __future__ import annotations

from io import StringIO
from typing import TYPE_CHECKING
from unittest.mock import patch

from tools.district_lite.cli import HostDescriptor, main, run

from .helpers import check, expect

if TYPE_CHECKING:
    from collections.abc import Mapping


class Execution:
    """Record the command that would replace the lite process."""

    def __init__(self) -> None:
        """Initialize an empty execution record."""
        self.command: tuple[str, ...] = ()
        self.environment: dict[str, str] = {}

    def __call__(
        self,
        executable: str,
        command: tuple[str, ...],
        environment: Mapping[str, str],
    ) -> int:
        """Record the injected process replacement.

        Args:
            executable: Resolved executable path (ignored).
            command: Full argv the lite process would execute.
            environment: Environment the child process would inherit.

        Returns:
            Stand-in exit status for the replaced process.

        """
        _ = executable
        self.command = command
        self.environment = dict(environment)
        return 0


def _missing(_name: str) -> None:
    """Return no installed full District command.

    Args:
        _name: Executable name being resolved (ignored).

    """


def _unused_id(_size: int) -> str:
    """Return a stable id when creation is not expected.

    Args:
        _size: Requested byte count (ignored).

    Returns:
        A fixed id that fails the test if it is ever used.

    """
    return "unused"


def _created_id(size: int) -> str:
    """Return a six-character id for the three-byte request.

    Args:
        size: Requested byte count.

    Returns:
        ``"a1b2c3"`` for the expected size, ``"wrong"`` otherwise.

    """
    expected_size: int = len(bytes.fromhex("a1b2c3"))
    return "a1b2c3" if size == expected_size else "wrong"


def test_host_descriptor_round_trips_ip_port_and_metadata() -> None:
    """The compact token preserves its versioned future route hint."""
    expected: HostDescriptor = HostDescriptor(
        address="203.0.113.8",
        port=443,
        metadata={"name": "sandbox", "transport": "reserved"},
    )
    token: str = expected.encode()
    check(condition=token.startswith("dlh1."), reason="token is versioned")
    expect(actual=HostDescriptor.decode(token=token), expected=expected)


def test_lite_delegates_to_installed_district_with_optional_host() -> None:
    """An installed receiver enters the id and retains its route descriptor."""
    descriptor: HostDescriptor = HostDescriptor(
        address="2001:db8::8",
        port=8022,
        metadata={"name": "remote-sandbox"},
    )
    execution: Execution = Execution()
    status: int = run(
        arguments=("--host", descriptor.encode(), "abc123"),
        environment={"SHELL": "/bin/zsh"},
        lookup=lambda name: (
            "/usr/local/bin/district" if name == "district" else None
        ),
        execute=execution,
        create_id=_unused_id,
    )
    expect(actual=status, expected=0)
    expect(
        actual=execution.command,
        expected=("/usr/local/bin/district", "abc123"),
    )
    expect(actual=execution.environment["DISTRICT_ID"], expected="abc123")
    expect(
        actual=execution.environment["DISTRICT_HOST"],
        expected=descriptor.encode(),
    )


def test_lite_creates_six_character_id_and_falls_back_to_shell() -> None:
    """Without an id or full District, lite opens a marked native shell."""
    execution: Execution = Execution()
    status: int = run(
        arguments=(),
        environment={"SHELL": "/bin/zsh"},
        lookup=_missing,
        execute=execution,
        create_id=_created_id,
    )
    expect(actual=status, expected=0)
    expect(actual=execution.command, expected=("/bin/zsh", "-l"))
    expect(actual=execution.environment["DISTRICT_ID"], expected="a1b2c3")
    expect(actual=execution.environment["DISTRICT_LITE"], expected="1")


def test_lite_describe_and_invalid_tokens_do_not_enter_shell() -> None:
    """Description is machine-readable and invalid input fails closed."""
    stream: StringIO = StringIO()
    with patch(target="tools.district_lite.cli.stdout", new=stream):
        status: int = run(
            arguments=("abc123", "--describe"),
            environment={},
            lookup=_missing,
            execute=Execution(),
            create_id=_unused_id,
        )
    expect(actual=status, expected=0)
    check(
        condition='"id": "abc123"' in stream.getvalue(),
        reason="description includes the resolved id",
    )
    with patch(target="tools.district_lite.cli.stderr", new=StringIO()):
        expect(
            actual=main(arguments=("--host", "not-a-token", "abc123")),
            expected=2,
        )
