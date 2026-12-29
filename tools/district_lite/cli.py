# Copyright (c) 2026 Project contributors.
"""CLI logic for the dependency-free District lite shell and token codec."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from base64 import urlsafe_b64decode, urlsafe_b64encode
from dataclasses import dataclass
from ipaddress import ip_address
from json import dumps, loads
from os import environ, execvpe
from pathlib import Path
from platform import system
from re import fullmatch
from secrets import token_hex
from shutil import which
from sys import argv, stderr, stdout
from typing import TYPE_CHECKING, Final, Protocol, cast
from zlib import compress, decompressobj

from .jobs import main as job_main
from .remote import Receiver

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping


class Decompressor(Protocol):
    """Describe the streaming zlib decompressor surface used here."""

    @property
    def eof(self) -> bool:
        """Whether the compressed stream ended.

        Returns:
            Whether every compressed byte was consumed.

        """
        ...

    @property
    def unused_data(self) -> bytes:
        """Bytes after the compressed stream's end.

        Returns:
            Bytes following the end of the compressed stream.

        """
        ...

    def decompress(self, data: bytes, /, max_length: int = 0) -> bytes:
        """Return decompressed bytes from one compressed chunk.

        Args:
            data: Compressed bytes to decode.
            max_length: Optional output byte limit.

        Returns:
            Decompressed bytes for the chunk.

        """
        ...


class Constants:
    """Group lite-shell protocol and validation constants.

    Attributes:
        protocol_prefix: Versioned prefix every host token must carry.
        token_limit: Maximum accepted host-token length in characters.
        document_limit: Maximum decompressed descriptor size in bytes.
        metadata_limit: Maximum number of host metadata entries.
        metadata_value_limit: Maximum host metadata value length.
        maximum_port: Highest valid TCP/UDP port number.
        id_pattern: Regular expression a shell id must fully match.
        metadata_key_pattern: Regular expression a metadata key must match.
        hostname_pattern: Regular expression a DNS hostname must match.

    """

    protocol_prefix: Final[str] = "dlh1."
    token_limit: Final[int] = 4096
    document_limit: Final[int] = 8192
    metadata_limit: Final[int] = 16
    metadata_value_limit: Final[int] = 256
    maximum_port: Final[int] = 65_535
    id_pattern: Final[str] = r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}"
    metadata_key_pattern: Final[str] = r"[a-zA-Z][a-zA-Z0-9_.-]{0,63}"
    hostname_pattern: Final[str] = (
        r"(?=.{1,253}\Z)(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}"
        r"[a-zA-Z0-9])?\.)*[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}"
        r"[a-zA-Z0-9])?"
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class HostDescriptor:
    """Versioned route hint reserved for a future authenticated tunnel.

    Attributes:
        address: IP address the route hint points at.
        port: TCP/UDP port the route hint points at.
        metadata: Bounded key-value annotations carried by the hint.

    """

    address: str
    port: int
    metadata: dict[str, str]

    @classmethod
    def decode(cls, *, token: str) -> HostDescriptor:
        """Decode and validate one bounded, untrusted host descriptor.

        Args:
            token: Versioned ``dlh1`` token to decode.

        Returns:
            Validated host descriptor.

        Raises:
            ValueError: When the token is malformed, oversized, or
                unsupported.
            TypeError: When the decoded document has non-text metadata or
                a missing route.

        """
        if (
            not token.startswith(Constants.protocol_prefix)
            or len(token) > Constants.token_limit
        ):
            msg: str = "invalid District lite host token"
            raise ValueError(msg)
        payload: str = token.removeprefix(Constants.protocol_prefix)
        padding: str = "=" * (-len(payload) % 4)
        compressed: bytes = urlsafe_b64decode(s=payload + padding)
        decoder: Decompressor = decompressobj()
        raw: bytes = decoder.decompress(
            compressed,
            max_length=Constants.document_limit + 1,
        )
        if (
            len(raw) > Constants.document_limit
            or not decoder.eof
            or decoder.unused_data
        ):
            msg = "invalid or oversized District lite host token"
            raise ValueError(msg)
        document: dict[str, object] = cast(
            typ="dict[str, object]",
            val=loads(s=raw.decode(encoding="utf-8")),
        )
        metadata_value: object = document.get("metadata", {})
        if document.get("v") != 1 or not isinstance(metadata_value, dict):
            msg = "unsupported District lite host token"
            raise ValueError(msg)
        metadata_items: dict[object, object] = cast(
            typ="dict[object, object]",
            val=metadata_value,
        )
        metadata: dict[str, str] = {}
        for key, value in metadata_items.items():
            if not isinstance(key, str) or not isinstance(value, str):
                msg = "District lite host metadata must be text"
                raise TypeError(msg)
            metadata[key] = value
        address: object = document.get("address")
        port: object = document.get("port")
        if not isinstance(address, str) or not isinstance(port, int):
            msg = "District lite host token is missing its route"
            raise TypeError(msg)
        descriptor: HostDescriptor = cls(
            address=address,
            port=port,
            metadata=metadata,
        )
        descriptor.validate()
        return descriptor

    def validate(self) -> None:
        """Reject malformed or unreasonably large untrusted route hints.

        Raises:
            ValueError: When the address, port, or metadata is invalid.

        """
        try:
            _ = ip_address(address=self.address)
        except ValueError as error:
            if (
                fullmatch(
                    pattern=Constants.hostname_pattern,
                    string=self.address,
                )
                is None
            ):
                msg = f"invalid host address: {self.address!r}"
                raise ValueError(msg) from error
        if not 1 <= self.port <= Constants.maximum_port:
            msg: str = "host port must be between 1 and 65535"
            raise ValueError(msg)
        if len(self.metadata) > Constants.metadata_limit:
            msg = "host metadata has too many entries"
            raise ValueError(msg)
        for key, value in self.metadata.items():
            if (
                fullmatch(pattern=Constants.metadata_key_pattern, string=key)
                is None
            ):
                msg = f"invalid host metadata key: {key!r}"
                raise ValueError(msg)
            if len(value) > Constants.metadata_value_limit:
                msg = f"host metadata value is too long: {key!r}"
                raise ValueError(msg)

    def encode(self) -> str:
        """Return the canonical compressed, URL-safe host descriptor.

        Returns:
            Versioned ``dlh1`` token encoding this descriptor.

        """
        self.validate()
        document: bytes = dumps(
            obj={
                "v": 1,
                "address": self.address,
                "port": self.port,
                "metadata": self.metadata,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode(encoding="utf-8")
        encoded: str = urlsafe_b64encode(s=compress(document)).decode(
            encoding="ascii",
        )
        return Constants.protocol_prefix + encoded.rstrip("=")


def parser() -> ArgumentParser:
    """Build the small standalone command-line contract.

    Returns:
        Parser for the ``district-lite`` arguments.

    """
    result: ArgumentParser = ArgumentParser(
        prog="district-lite",
        description=(
            "Enter a dependency-free District shell. A --host token is a "
            "validated route hint; it does not enable a tunnel yet."
        ),
    )
    _ = result.add_argument(
        "district_id",
        nargs="?",
        help="shell id to enter; omitted creates a new six-character id",
    )
    _ = result.add_argument(
        "--host",
        help="dlh1 address, port and metadata token",
    )
    _ = result.add_argument(
        "--encode-host",
        nargs=2,
        metavar=("IP", "PORT"),
        help="print a host descriptor instead of entering a shell",
    )
    _ = result.add_argument(
        "--meta",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="metadata added by --encode-host",
    )
    _ = result.add_argument(
        "--describe",
        action="store_true",
        help="print the resolved shell route as JSON without entering it",
    )
    _ = result.add_argument(
        "--connect",
        action="store_true",
        help="redeem and persist the invitation without opening a shell",
    )
    _ = result.add_argument(
        "command",
        nargs="*",
        help="remote command run with a saved receiver grant",
    )
    return result


def metadata(*, values: list[str]) -> dict[str, str]:
    """Parse repeatable key-value metadata arguments.

    Args:
        values: Raw ``KEY=VALUE`` arguments.

    Returns:
        Parsed metadata mapping.

    Raises:
        ValueError: When a value is missing its ``=`` separator.

    """
    result: dict[str, str] = {}
    for value in values:
        key, separator, item = value.partition("=")
        if not separator:
            msg: str = f"metadata must use KEY=VALUE: {value!r}"
            raise ValueError(msg)
        result[key] = item
    return result


def session_id(*, requested: str | None, create: Callable[[int], str]) -> str:
    """Validate an existing id or create the canonical short id.

    Args:
        requested: Caller-supplied id, or ``None`` to create one.
        create: Hex-id factory receiving the requested byte count.

    Returns:
        The validated requested id or a freshly created one.

    Raises:
        ValueError: When the resolved id fails the id pattern.

    """
    value: str = create(3) if requested is None else requested
    if fullmatch(pattern=Constants.id_pattern, string=value) is None:
        msg: str = f"invalid District shell id: {value!r}"
        raise ValueError(msg)
    return value


def shell_command(*, environment: Mapping[str, str]) -> tuple[str, ...]:
    """Return the receiver's native interactive shell command.

    Args:
        environment: Process environment consulted for shell overrides.

    Returns:
        Shell executable and login arguments.

    """
    if system().lower() == "windows":
        return (environment.get("COMSPEC", "cmd.exe"),)
    return (environment.get("SHELL", "/bin/sh"), "-l")


def remote_action(
    *,
    options: Namespace,
    identifier: str,
    descriptor: HostDescriptor | None,
    environment: Mapping[str, str],
) -> int | None:
    """Connect, execute, or open a remote receiver prompt when applicable.

    Args:
        options: Parsed command-line options.
        identifier: District session the action targets.
        descriptor: Decoded host token, when one was supplied.
        environment: Process environment used to locate the home directory.

    Returns:
        The action exit status, or ``None`` when no receiver action applies
        and dispatch should continue.

    """
    receiver: Receiver = Receiver(
        home=Path(environment.get("HOME", str(object=Path.home()))),
    )
    if descriptor is not None and descriptor.metadata.get("invitation"):
        receiver.connect(
            session_id=identifier,
            address=descriptor.address,
            port=descriptor.port,
            metadata=descriptor.metadata,
        )
        if options.connect and not options.command:
            _ = stdout.write(f"Connected to district {identifier}\n")
            return 0
    command_values: tuple[str, ...] = tuple(
        cast(typ="list[str]", val=options.command),
    )
    if not command_values and not receiver.has(session_id=identifier):
        return None
    if command_values:
        return receiver.execute(
            session_id=identifier,
            arguments=command_values,
        )
    return 0 if options.connect else receiver.shell(session_id=identifier)


def run(
    *,
    arguments: tuple[str, ...],
    environment: Mapping[str, str],
    lookup: Callable[[str], str | None],
    execute: Callable[[str, tuple[str, ...], Mapping[str, str]], int],
    create_id: Callable[[int], str],
) -> int:
    """Resolve the lite contract and enter the receiver-side shell.

    Args:
        arguments: Command-line arguments without the program name.
        environment: Process environment inherited by the child.
        lookup: Executable resolver mirroring ``shutil.which``.
        execute: Process replacement mirroring ``os.execvpe``.
        create_id: Hex-id factory used when no id is requested.

    Returns:
        Exit status; nonzero when the contract cannot be resolved.

    """
    if arguments[:1] == ("job",):
        return job_main(arguments=arguments[1:])
    options: Namespace = parser().parse_args(args=arguments)
    if options.encode_host is not None:
        address, port_text = cast(
            typ="tuple[str, str]",
            val=tuple(options.encode_host),
        )
        encoded_descriptor: HostDescriptor = HostDescriptor(
            address=address,
            port=int(port_text),
            metadata=metadata(values=cast(typ="list[str]", val=options.meta)),
        )
        _ = stdout.write(encoded_descriptor.encode() + "\n")
        return 0
    identifier: str = session_id(
        requested=cast(typ="str | None", val=options.district_id),
        create=create_id,
    )
    route_descriptor: HostDescriptor | None = (
        None
        if options.host is None
        else HostDescriptor.decode(token=cast(typ="str", val=options.host))
    )
    route: dict[str, object] = {
        "id": identifier,
        "host": (
            None
            if route_descriptor is None
            else {
                "address": route_descriptor.address,
                "port": route_descriptor.port,
                "metadata": route_descriptor.metadata,
                "tunnel": "reserved",
            }
        ),
    }
    if options.describe:
        _ = stdout.write(dumps(obj=route, sort_keys=True) + "\n")
        return 0
    remote: int | None = remote_action(
        options=options,
        identifier=identifier,
        descriptor=route_descriptor,
        environment=environment,
    )
    if remote is not None:
        return remote
    child_environment: dict[str, str] = dict(environment)
    child_environment["DISTRICT_ID"] = identifier
    child_environment["DISTRICT_LITE"] = "1"
    if options.host is not None:
        child_environment["DISTRICT_HOST"] = cast(typ="str", val=options.host)
    installed: str | None = lookup("district")
    command: tuple[str, ...] = (
        (installed, identifier)
        if installed is not None
        else shell_command(environment=child_environment)
    )
    _ = stderr.write(f"District lite shell {identifier}\n")
    if route_descriptor is not None:
        _ = stderr.write(
            f"Route hint {route_descriptor.address}:"
            f"{route_descriptor.port}; "
            "tunnel reserved\n",
        )
    _ = execute(command[0], command, child_environment)
    return 0


def main(*, arguments: tuple[str, ...] | None = None) -> int:
    """Run the standalone District lite command.

    Args:
        arguments: Command-line arguments, or ``None`` to use ``sys.argv``.

    Returns:
        Process exit status.

    """
    args: tuple[str, ...] = tuple(argv[1:]) if arguments is None else arguments
    try:
        return run(
            arguments=args,
            environment=environ,
            lookup=which,
            execute=execvpe,
            create_id=token_hex,
        )
    except (TypeError, ValueError, OSError) as error:
        _ = stderr.write(f"district-lite: {error}\n")
        return 2
