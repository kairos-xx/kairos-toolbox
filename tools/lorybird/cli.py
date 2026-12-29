# Copyright (c) 2026
"""Send bounded, authenticated requests to an explicitly authorized guest."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from base64 import b64decode
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from ipaddress import IPv4Address, IPv4Network
from json import dumps, loads
from math import isfinite
from os import (
    O_CREAT,
    O_EXCL,
    O_NOFOLLOW,
    O_RDONLY,
    O_WRONLY,
    close,
    environ,
    fstat,
    geteuid,
    posix_spawn,
    read,
    stat_result,
    waitpid,
    waitstatus_to_exitcode,
    write,
)
from os import open as os_open
from pathlib import Path
from secrets import choice
from shutil import copytree, ignore_patterns
from socket import AF_UNIX, SOCK_STREAM, socket
from stat import S_IMODE, S_ISREG, S_ISSOCK
from struct import pack
from sys import argv, stderr, stdin, stdout
from tempfile import gettempdir
from time import sleep, time
from typing import Final, cast, final
from uuid import UUID, uuid4

type WireValue = (
    str
    | int
    | float
    | bool
    | Sequence[WireValue]
    | Mapping[str, WireValue]
    | None
)


@final
class Constants:
    """Protocol and I/O limits.

    Attributes:
        ed25519_algorithm: Accepted SSH public-key algorithm.
        ed25519_key_bytes: Required SSH public-key byte length.
        max_copy_seconds: Maximum copy duration in seconds.
        max_lease_seconds: Maximum allowed session lifetime in seconds.
        max_port: Maximum valid TCP port.
        max_progress_frames: Maximum accepted progress frame count.
        max_run_seconds: Maximum guest operation duration in seconds.
        operations: Supported CLI operation names.
        password_min: Minimum password length.
        private_dir_mode: Required private directory permission mode.
        private_file_mode: Required private file permission mode.
        private_networks: Permitted private IPv4 networks.
        public_key_max: Maximum public-key text length.
        recv_chunk: Maximum response read chunk size.
        request_limit: Maximum encoded request size.
        response_limit: Maximum encoded response size.
        session_name_length: Length of the local session alias.
        short_id_length: Length of a VM short identifier.
        ssh_port: Default SSH port.
        swift_epoch: Seconds between Unix and Swift reference epochs.
        timeout: Bounded timeout.
        token_length: Required session token length.
        username_max: Maximum account name length.
        version: Current CLI version.
        watch_max_interval: Maximum sample interval in seconds.
        watch_max_samples: Maximum number of samples.
        watch_min_interval: Minimum sample interval in seconds.
        wire_operations: Fixed operation names accepted by the wire protocol.

    """

    version: Final[str] = "0.1.0a5"
    request_limit: Final[int] = 32_768
    response_limit: Final[int] = 16 * 1024 * 1024
    timeout: Final[float] = 20.0
    swift_epoch: Final[int] = 978_307_200
    token_length: Final[int] = 64
    private_file_mode: Final[int] = 0o600
    private_dir_mode: Final[int] = 0o700
    session_name_length: Final[int] = 12
    recv_chunk: Final[int] = 65_536
    username_max: Final[int] = 24
    password_min: Final[int] = 12
    public_key_max: Final[int] = 8192
    watch_max_samples: Final[int] = 60
    watch_max_interval: Final[float] = 60.0
    watch_min_interval: Final[float] = 0.1
    short_id_length: Final[int] = 8
    ssh_port: Final[int] = 22
    ed25519_key_bytes: Final[int] = 32
    ed25519_algorithm: Final[bytes] = b"ssh-ed25519"
    max_port: Final[int] = 65535
    max_lease_seconds: Final[float] = 1805.0
    max_run_seconds: Final[int] = 120
    max_copy_seconds: Final[int] = 600
    private_networks: Final[tuple[IPv4Network, ...]] = tuple(
        IPv4Network(address=net)
        for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    )
    operations: Final[tuple[str, ...]] = (
        "status",
        "screenshot",
        "click",
        "rightClick",
        "doubleClick",
        "move",
        "scroll",
        "key",
        "text",
        "clipboardRead",
        "clipboardWrite",
        "configure",
        "create",
        "start",
        "stop",
        "share",
        "authorizeGuest",
        "run",
        "copy",
        "startup",
        "telemetry",
        "push",
        "pull",
        "get",
        "snapshot",
        "base",
        "list",
        "stop-all",
        "select",
        "restart",
        "pause",
        "resume",
        "logs",
        "shell",
        "sftp",
        "provision",
        "expose",
    )
    wire_operations: Final[frozenset[str]] = frozenset(operations) - {
        "push",
        "pull",
        "get",
        "startup",
        "shell",
        "sftp",
        "base",
        "stop-all",
        "provision",
    } | {"sshInfo", "stopAll", "forceStopAll"}
    max_progress_frames: Final[int] = 1300


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Connection:
    """An ephemeral same-user authorization supplied by the owner.

    Attributes:
        expiry: Session expiry as Unix timestamp.
        session: Exact owner-authorized session identity or descriptor.
        socket_path: Explicit private Unix socket path.
        token: Private owner-issued session token.
        vm_id: Exact authorized guest instance identifier.

    """

    socket_path: Path
    token: str
    session: UUID
    expiry: float
    vm_id: UUID | None = None


def _read_descriptor(*, path: Path) -> bytes:
    """Read a private regular descriptor without following its final symlink.

    Args:
        path: Explicit connection-file path.

    Returns:
        The bounded JSON descriptor bytes.

    Raises:
        ValueError: If the file is unsafe or too large.
        OSError: If it cannot be opened or read.

    """
    fd: int = os_open(path=path, flags=O_RDONLY | O_NOFOLLOW)
    try:
        info: stat_result = fstat(fd=fd)
        if (
            not S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or info.st_uid != geteuid()
            or S_IMODE(info.st_mode) != Constants.private_file_mode
            or info.st_size > Constants.request_limit
        ):
            msg: str = "Unsafe connection descriptor."
            raise ValueError(msg)
        data: bytes = read(fd, Constants.request_limit + 1)
        if len(data) > Constants.request_limit:
            msg = "Connection descriptor is too large."
            raise ValueError(msg)
    finally:
        close(fd=fd)
    return data


def connection(*, path: Path) -> Connection:
    """Validate the explicit descriptor, expiry, socket path and ownership.

    Args:
        path: Descriptor copied from the application UI.

    Returns:
        A verified local connection descriptor.

    Raises:
        ValueError: If the descriptor or session is invalid.
        OSError: If the local file or socket is unavailable.
        TypeError: If the supplied descriptor or input has an invalid type.

    """
    data: WireValue = loads(s=_read_descriptor(path=path))
    if not isinstance(data, dict) or not all(
        isinstance(k, str)
        for k in cast(typ="dict[WireValue, WireValue]", val=data)
    ):
        msg: str = "Invalid connection descriptor."
        raise TypeError(msg)
    checked: dict[str, WireValue] = data
    endpoint: WireValue = checked.get("socket")
    token: WireValue = checked.get("token")
    identity: WireValue = checked.get("session")
    expiry: WireValue = checked.get("expiry")
    vm_id: WireValue = checked.get("vmID")
    if (
        not isinstance(endpoint, str)
        or not isinstance(token, str)
        or len(token) != Constants.token_length
        or any(char not in "0123456789abcdef" for char in token)
        or not isinstance(identity, str)
        or not isinstance(expiry, (int, float))
        or isinstance(expiry, bool)
        or not isfinite(expiry)
        or (vm_id is not None and not isinstance(vm_id, str))
    ):
        msg = "Invalid session fields."
        raise ValueError(msg)
    session: UUID = UUID(hex=identity)
    unix: Path = Path(endpoint)
    expected: Path = Path(gettempdir()) / (
        "lory-" + str(object=session).upper()[: Constants.session_name_length]
    )
    directory: stat_result = expected.lstat()
    if (
        directory.st_uid != geteuid()
        or S_IMODE(directory.st_mode) != Constants.private_dir_mode
        or expected.is_symlink()
    ):
        msg = "Unsafe session directory."
        raise ValueError(msg)
    if (
        not 0
        < Constants.swift_epoch + expiry - time()
        <= Constants.max_lease_seconds
        or unix.name != "rpc.sock"
        or path.name != "session.json"
        or unix.parent.resolve() != expected.resolve()
        or path.parent.resolve() != expected.resolve()
        or unix.parent.is_symlink()
        or path.parent.is_symlink()
    ):
        msg = "Expired session or unexpected socket location."
        raise ValueError(msg)
    info: stat_result = unix.lstat()
    if (
        not S_ISSOCK(info.st_mode)
        or info.st_uid != geteuid()
        or S_IMODE(info.st_mode) != Constants.private_file_mode
    ):
        msg = "Unsafe local socket."
        raise ValueError(msg)
    return Connection(
        socket_path=unix,
        token=token,
        session=session,
        expiry=Constants.swift_epoch + float(expiry),
        vm_id=UUID(hex=vm_id) if isinstance(vm_id, str) else None,
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Action:
    """One fixed guest operation with optional typed payload.

    Attributes:
        configuration: Validated VM configuration payload.
        copy: Bounded file-copy operation payload.
        emit_progress: Whether to emit scoped progress events.
        forward: Explicit port-forwarding request.
        key: Explicit key or field value.
        log_request: Bounded structured log query.
        modifiers: Exact keyboard modifier tuple.
        operation: Fixed operation name.
        run: Bounded guest operation payload.
        share_update: Explicit shared-folder update payload.
        snapshot: Exact snapshot operation payload.
        target: Exact recipient VM identifier.
        text: Explicit text input.
        x: Horizontal guest display coordinate.
        y: Vertical guest display coordinate.

    """

    operation: str
    x: float | None = None
    y: float | None = None
    key: int | None = None
    text: str | None = None
    modifiers: tuple[str, ...] = ()
    configuration: dict[str, int | bool | None] | None = None
    run: dict[str, tuple[str, ...] | int] | None = None
    copy: dict[str, str | int] | None = None
    share_update: dict[str, str | bool | None] | None = None
    snapshot: dict[str, str | None] | None = None
    target: str | None = None
    log_request: dict[str, int | bool] | None = None
    emit_progress: bool = False
    forward: dict[str, str | int | None] | None = None


def _frame(*, payload: bytes, identity: UUID) -> dict[str, WireValue]:
    """Decode and bind a single response frame to its request identity.

    Args:
        payload: Bounded newline-delimited payload.
        identity: Exact request identifier.

    Returns:
        Verified response object.

    Raises:
        ValueError: If the identifier is not the expected request.
        TypeError: If the response is not a string-keyed object.

    """
    decoded: WireValue = loads(s=payload)
    if not isinstance(decoded, dict) or not all(
        isinstance(k, str)
        for k in cast(typ="dict[WireValue, WireValue]", val=decoded)
    ):
        msg: str = "Response is not an object."
        raise TypeError(msg)
    result: dict[str, WireValue] = decoded
    response_id: WireValue = result.get("id")
    if not isinstance(response_id, str) or UUID(hex=response_id) != identity:
        msg = "Mismatched guest response."
        raise ValueError(msg)
    return result


def _receive(
    *,
    channel: socket,
    identity: UUID,
    action: Action,
) -> dict[str, WireValue]:
    """Read a bounded response stream, including verified transfer progress.

    Args:
        channel: Authenticated local socket.
        identity: Exact command UUID.
        action: Requested operation and optional progress output.

    Returns:
        Final response object, never a partial success frame.

    Raises:
        ValueError: If a frame is truncated, excessive, or unexpected.

    """
    data: bytearray = bytearray()
    count: int = 0
    while len(data) < Constants.response_limit:
        chunk: bytes = channel.recv(
            min(Constants.recv_chunk, Constants.response_limit - len(data)),
        )
        if not chunk:
            break
        data.extend(chunk)
        while b"\n" in data:
            end: int = data.index(b"\n")
            frame: dict[str, WireValue] = _frame(
                payload=bytes(data[:end]),
                identity=identity,
            )
            del data[: end + 1]
            progress: WireValue = frame.get("progress")
            if progress is None:
                if data:
                    msg: str = "Unexpected bytes after the final response."
                    raise ValueError(msg)
                return frame
            count += 1
            if (
                action.operation != "copy"
                or count > Constants.max_progress_frames
                or not isinstance(progress, dict)
            ):
                msg = "Unexpected progress frame."
                raise ValueError(msg)
            if action.emit_progress:
                _ = stdout.write(
                    dumps(
                        obj={
                            "event": "progress",
                            "id": str(object=identity),
                            "progress": progress,
                        },
                        ensure_ascii=False,
                    )
                    + "\n",
                )
                stdout.flush()
    msg = "Missing or truncated guest response."
    raise ValueError(msg)


def validate_request(*, target: Connection, action: Action) -> None:
    """Reject expired, mismatched and out-of-scope requests locally.

    Args:
        target: Owner-supplied session identity.
        action: Exact typed operation.

    Raises:
        ValueError: If scope, lease, or duration is invalid.

    """
    if (
        action.operation not in Constants.wire_operations
        or not isfinite(target.expiry)
        or target.expiry <= time()
    ):
        msg: str = "Unsupported operation or expired session."
        raise ValueError(msg)
    guest_only: set[str] = {
        "screenshot",
        "click",
        "rightClick",
        "doubleClick",
        "move",
        "scroll",
        "key",
        "text",
        "clipboardRead",
        "clipboardWrite",
        "run",
        "copy",
        "sshInfo",
    }
    shared: set[str] = {"status", "telemetry", "logs"}
    if target.vm_id is None:
        if action.operation in guest_only:
            msg = "Guest operation needs a guest-specific session."
            raise ValueError(msg)
    elif action.operation not in guest_only | shared or (
        action.target is not None
        and action.target.lower()
        not in {
            target.vm_id.hex[: Constants.short_id_length],
            str(object=target.vm_id).lower(),
        }
    ):
        msg = "Requested operation or VM does not match guest session."
        raise ValueError(msg)
    duration: int | tuple[str, ...] | str | None = (
        action.run or action.copy or {}
    ).get("timeoutSeconds")
    if duration is not None and (
        isinstance(duration, bool)
        or not isinstance(duration, int)
        or not 1
        <= duration
        <= (
            Constants.max_copy_seconds
            if action.operation == "copy"
            else Constants.max_run_seconds
        )
    ):
        msg = "Requested guest timeout exceeds allowed bounds."
        raise ValueError(msg)


def request(
    *,
    target: Connection,
    action: Action,
) -> dict[str, WireValue]:
    """Submit one operation, reading no more than the negotiated response cap.

    Args:
        target: Verified private session descriptor.
        action: Fixed operation and its typed payload.

    Returns:
        The guest response, verified against the request UUID.

    Raises:
        ValueError: If the operation, request or response is invalid.
        OSError: If the local channel fails.

    """
    validate_request(target=target, action=action)
    identity: UUID = uuid4()
    command: dict[str, WireValue] = {
        "session": str(object=target.session),
        "id": str(object=identity),
        "operation": action.operation,
        "x": action.x,
        "y": action.y,
        "key": action.key,
        "text": action.text,
        "modifiers": action.modifiers,
        "configuration": action.configuration,
        "run": action.run,
        "copy": action.copy,
        "shareUpdate": action.share_update,
        "snapshot": action.snapshot,
        "target": action.target
        or (str(object=target.vm_id) if target.vm_id is not None else None),
        "logRequest": action.log_request,
        "forward": action.forward,
    }
    body: bytes = (
        dumps(obj={"token": target.token, "command": command}, allow_nan=False)
        + "\n"
    ).encode()
    if len(body) > Constants.request_limit:
        msg: str = "Request exceeds the size limit."
        raise ValueError(msg)
    with socket(family=AF_UNIX, type=SOCK_STREAM) as channel:
        duration: WireValue = (action.run or action.copy or {}).get(
            "timeoutSeconds",
        )
        timeout: float = (
            float(duration + 10)
            if isinstance(duration, int)
            else Constants.timeout
        )
        channel.settimeout(timeout)
        channel.connect(str(object=target.socket_path))
        channel.sendall(body)
        checked: dict[str, WireValue] = _receive(
            channel=channel,
            identity=identity,
            action=action,
        )
    response_id: WireValue = checked.get("id")
    ok: WireValue = checked.get("ok")
    message: WireValue = checked.get("message")
    png: WireValue = checked.get("png")
    response_text: WireValue = checked.get("text")
    vm: WireValue = checked.get("vm")
    process: WireValue = checked.get("process")
    copy_result: WireValue = checked.get("copyResult")
    telemetry: WireValue = checked.get("telemetry")
    snapshots: WireValue = checked.get("snapshots")
    instances: WireValue = checked.get("instances")
    logs: WireValue = checked.get("logs")
    ssh: WireValue = checked.get("ssh")
    if (
        not isinstance(response_id, str)
        or UUID(hex=response_id) != identity
        or not isinstance(ok, bool)
        or not isinstance(message, str)
        or (png is not None and not isinstance(png, str))
        or (response_text is not None and not isinstance(response_text, str))
    ):
        msg = "Malformed or mismatched guest response."
        raise ValueError(msg)
    return {
        "id": response_id,
        "ok": ok,
        "message": message,
        "png": png,
        "text": response_text,
        "vm": vm,
        "process": process,
        "copyResult": copy_result,
        "telemetry": telemetry,
        "snapshots": snapshots,
        "instances": instances,
        "logs": logs,
        "ssh": ssh,
        "routes": checked.get("routes"),
    }


@final
class Options(Namespace):
    """Typed argparse destination for the fixed CLI.

    Attributes:
        argv_json: Explicit JSON argument vector.
        copy: Bounded file-copy operation payload.
        copy_timeout: Maximum copy duration in seconds.
        cpu: Requested virtual CPU count.
        demo: Whether to run the offline demonstration.
        disk_gib: Requested virtual disk size in GiB.
        exchange_root: Explicit guest exchange directory.
        export_native: Destination for the native application export.
        force: Whether the explicit force option is set.
        guest: Whether the fixture uses guest authority.
        height: Requested display height in pixels.
        host: Whether host management authority was selected.
        identity_file: Explicit local SSH identity file.
        include_message: Whether to include the scoped message.
        interval: Requested sample interval in seconds.
        json: Whether JSON output was requested.
        key: Explicit key or field value.
        kill_all: Whether the stop-all operation is requested.
        limit: Maximum response item count.
        list_all: Whether to list existing instances.
        memory_gib: Requested guest memory in GiB.
        minutes: Requested bounded authorization duration.
        modifier: Requested keyboard modifier list.
        name: Explicit VM or snapshot name.
        network: Selected guest network mode.
        operation: Fixed operation name.
        output: Explicit output destination.
        password_file: Explicit local password input file.
        plain: Whether plain text output was requested.
        port: Explicit TCP port number.
        prepare_credentials: Whether credential preparation was requested.
        profile: Selected guest provisioning profile.
        progress_output: Whether progress output was requested.
        samples: Requested bounded number of samples.
        session: Exact owner-authorized session identity or descriptor.
        share_action: Requested shared-folder operation.
        share_name: Exact shared-folder name.
        share_path: Explicit shared-folder path.
        share_rw: Whether write access was requested.
        snapshot_id: Exact snapshot identifier.
        ssh_public_key: Explicit guest SSH public key.
        startup_command: Explicit startup argument vector.
        text: Explicit text input.
        timeout: Bounded timeout.
        username: Synthetic user name.
        vm: Exact requested VM identity.
        width: Requested display width in pixels.
        x: Horizontal guest display coordinate.
        y: Vertical guest display coordinate.

    """

    session: Path | None
    demo: bool
    operation: str | None
    export_native: Path | None
    x: float | None
    y: float | None
    key: int | None
    text: str | None
    output: Path | None
    modifier: list[str]
    cpu: int | None
    memory_gib: int | None
    disk_gib: int | None
    width: int | None
    height: int | None
    network: str | None
    timeout: int
    argv_json: str | None
    copy: list[str]
    startup_command: list[str]
    exchange_root: Path | None
    prepare_credentials: Path | None
    username: str
    password_file: Path | None
    ssh_public_key: Path | None
    json: bool
    copy_timeout: int
    samples: int
    interval: float
    share_action: str | None
    share_name: str | None
    share_path: Path | None
    share_rw: bool
    vm: str | None
    list_all: bool
    kill_all: bool
    force: bool
    host: bool
    guest: bool
    snapshot_id: str | None
    name: str | None
    minutes: int
    limit: int
    include_message: bool
    progress_output: bool
    plain: bool
    identity_file: Path | None
    profile: str
    port: int | None


def save_png(*, png: str, path: Path | None) -> str:
    """Write verified PNG bytes to a new explicitly selected output file.

    Args:
        png: Base64 screenshot from the guest.
        path: Non-existing output path.

    Returns:
        Output path as a string.

    Raises:
        ValueError: If path or PNG format is invalid.
        OSError: If writing the new file fails.

    """
    if path is None:
        msg: str = "Specify --output for screenshots."
        raise ValueError(msg)
    payload: bytes = b64decode(s=png, validate=True)
    if not payload.startswith(b"\x89PNG\r\n\x1a\n"):
        msg = "Guest response is not a PNG."
        raise ValueError(msg)
    with path.open(mode="xb") as output:
        _ = output.write(payload)
    return str(object=path)


def export_native(*, destination: Path) -> Path:
    """Export the bundled native source without building or installing it.

    Args:
        destination: New directory explicitly selected by the owner.

    Returns:
        The newly copied source directory.

    Raises:
        OSError: If the target exists or copying fails.

    """
    source: Path = Path(__file__).parent / "native"
    return copytree(
        src=source,
        dst=destination,
        symlinks=True,
        ignore=ignore_patterns(".build", ".dist", ".DS_Store"),
    )


def _exact_argv(*, raw: str) -> tuple[str, ...]:
    """Decode an exact argv JSON array without shell expansion.

    Args:
        raw: JSON array of strings.

    Returns:
        Exact executable and argument tokens.

    Raises:
        ValueError: If argv is missing or malformed.

    """
    value: WireValue = loads(s=raw)
    if (
        not isinstance(value, list)
        or not value
        or not all(isinstance(item, str) for item in value)
    ):
        msg: str = "Expected a nonempty JSON array of argument strings."
        raise ValueError(msg)
    arguments: tuple[str, ...] = tuple(cast(typ="list[str]", val=value))
    return validate_argv(arguments=arguments)


def validate_argv(*, arguments: tuple[str, ...]) -> tuple[str, ...]:
    """Require an absolute executable and literal NUL-free arguments.

    Args:
        arguments: Literal guest argv.

    Returns:
        Original validated arguments.

    Raises:
        ValueError: If argv is empty, relative, or contains NUL.

    """
    if (
        not arguments
        or not arguments[0].startswith("/")
        or any("\0" in item for item in arguments)
    ):
        msg: str = (
            "Guest executable must be absolute; NUL arguments are invalid."
        )
        raise ValueError(msg)
    return arguments


def _relative(*, value: str) -> str:
    """Enforce relative-path syntax matching the guest copy boundary.

    Args:
        value: Source or destination relative path.

    Returns:
        Original safe relative value.

    Raises:
        ValueError: If path escapes the selected scope.

    """
    pieces: list[str] = value.split(sep="/")
    if value.startswith("/") or any(
        piece in {"", ".", ".."} or "\0" in piece for piece in pieces
    ):
        msg: str = (
            "Copy paths must be relative to the selected exchange/workspace."
        )
        raise ValueError(msg)
    return value


def copy_action(
    *,
    spec: str,
    exchange_root: Path | None,
    timeout_seconds: int = 120,
    pulling: bool = False,
) -> Action:
    """Map one source/destination pair to a confined guest operation.

    Args:
        spec: Source and destination separated by colon.
        exchange_root: Owner-selected Exchange folder for absolute paths.
        timeout_seconds: Requested copy timeout bounded by guest policy.
        pulling: True when the destination is on the host Exchange.

    Returns:
        Typed copy operation; no host file is read by this parser.

    Raises:
        ValueError: If syntax or scope is invalid.

    """
    source, separator, destination = spec.partition(":")
    if not separator:
        msg: str = "Expected --copy SOURCE:DESTINATION."
        raise ValueError(msg)
    host_value: str = destination if pulling else source
    candidate: Path = Path(host_value)
    if candidate.is_absolute():
        if (
            exchange_root is None
            or exchange_root.resolve() != exchange_root
            or candidate.resolve() != candidate
        ):
            msg = "Absolute host path requires a canonical exchange root."
            raise ValueError(msg)
        host_value = str(object=candidate.relative_to(exchange_root))
    return Action(
        operation="copy",
        copy={
            "source": _relative(value=source if pulling else host_value),
            "destination": _relative(
                value=host_value if pulling else destination,
            ),
            "timeoutSeconds": timeout_seconds,
            "direction": "pull" if pulling else "push",
        },
    )


def _credentials(*, args: Options) -> Path:
    """Prepare private initial-setup credentials; never configure host login.

    Args:
        args: Explicit local credential-file options.

    Returns:
        New private credential file, not its secret content.

    Raises:
        ValueError: If account or key data is invalid.
        OSError: If an input or destination is unsafe.

    """
    if args.prepare_credentials is None:
        msg: str = "Choose an explicit credential output file."
        raise ValueError(msg)
    username: str = args.username
    if (
        not username
        or username[0] not in "abcdefghijklmnopqrstuvwxyz"
        or len(username) > Constants.username_max
        or any(
            ch not in "abcdefghijklmnopqrstuvwxyz0123456789_-"
            for ch in username
        )
    ):
        msg = "Invalid guest username."
        raise ValueError(msg)
    alphabet: str = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
    password: str = "-".join(
        "".join(choice(seq=alphabet) for _ in range(4)) for _ in range(6)
    )
    if args.password_file is not None:
        password = (
            _read_descriptor(path=args.password_file).decode().rstrip("\r\n")
        )
        if (
            len(password) < Constants.password_min
            or "\n" in password
            or "\0" in password
        ):
            msg = (
                "Password override requires 12+ characters in a private file."
            )
            raise ValueError(msg)
    key: str | None = None
    if args.ssh_public_key is not None:
        key = args.ssh_public_key.read_text(encoding="utf-8").strip()
        if (
            "\n" in key
            or not key.startswith(
                ("ssh-ed25519 ", "ecdsa-sha2-nistp256 ", "ssh-rsa "),
            )
            or len(key) > Constants.public_key_max
        ):
            msg = "Choose a single OpenSSH public key, never a private key."
            raise ValueError(msg)
    body: bytes = (
        dumps(
            obj={
                "status": "PREPARED_NOT_PROVISIONED",
                "username": username,
                "password": password,
                "ssh_public_key": key,
            },
            indent=2,
        )
        + "\n"
    ).encode()
    fd: int = os_open(
        path=args.prepare_credentials,
        flags=O_CREAT | O_EXCL | O_WRONLY | O_NOFOLLOW,
        mode=Constants.private_file_mode,
    )
    try:
        offset: int = 0
        while offset < len(body):
            count: int = write(fd, body[offset:])
            if count <= 0:
                msg = "Credential write failed."
                raise OSError(msg)
            offset += count
    finally:
        close(fd=fd)
    return args.prepare_credentials


def _transfers(
    *,
    args: Options,
    trailing: tuple[str, ...],
) -> tuple[Action, ...]:
    """Build copy-first then exact-argv startup requests.

    Args:
        args: Typed operation and transfer options.
        trailing: Literal argv after --.

    Returns:
        Nonempty ordered guest requests.

    Raises:
        ValueError: If no concrete transfer or command was supplied.

    """
    operation: str | None = args.operation
    copies: tuple[Action, ...] = tuple(
        copy_action(
            spec=spec,
            exchange_root=args.exchange_root,
            timeout_seconds=args.copy_timeout,
            pulling=operation in {"pull", "get"},
        )
        for spec in args.copy
    )
    commands: tuple[tuple[str, ...], ...] = tuple(
        _exact_argv(raw=raw) for raw in args.startup_command
    )
    if operation == "run":
        commands += (
            (
                _exact_argv(raw=args.argv_json)
                if args.argv_json is not None
                else validate_argv(arguments=trailing)
            ),
        )
        if not commands[-1]:
            msg: str = "run requires JSON argv or literal argv after --."
            raise ValueError(msg)
    actions: tuple[Action, ...] = copies + tuple(
        Action(
            operation="run",
            run={"argv": command, "timeoutSeconds": args.timeout},
        )
        for command in commands
    )
    if not actions:
        msg = "Provide at least one --copy or --startup-command."
        raise ValueError(msg)
    return actions


def _snapshot_action(*, args: Options) -> Action:
    """Build a validated offline snapshot or base request.

    Args:
        args: Snapshot name, action and instance options.

    Returns:
        The fixed snapshot operation.

    Raises:
        ValueError: If the verb is unsupported.

    """
    verbs: dict[str, str] = {
        "create": "create",
        "list": "list",
        "restore": "restore",
        "prepare": "prepareBase",
        "capture-os": "captureOSSeed",
        "clone-os": "cloneOSSeed",
        "clone": "cloneBase",
        "launch": "launchBase",
    }
    sub: str = args.share_action or "list"
    if sub not in verbs:
        msg: str = "Unsupported snapshot/base action."
        raise ValueError(msg)
    return Action(
        operation="snapshot",
        snapshot={
            "action": verbs[sub],
            "id": args.snapshot_id,
            "name": args.name,
        },
    )


def _share_action(*, args: Options) -> Action:
    """Build a named live-share request with conservative default mode.

    Args:
        args: Share add/list/remove options.

    Returns:
        The typed proposal or removal request.

    Raises:
        ValueError: If the supplied option or scope is invalid.

    """
    update: str = args.share_action or "list"
    if (
        update not in {"list", "add", "remove"}
        or (update in {"add", "remove"} and not args.share_name)
        or (update == "add" and args.share_path is None)
    ):
        msg: str = (
            "Share requires list, add with name/path, or remove with name."
        )
        raise ValueError(msg)
    payload: dict[str, str | bool | None] = {"action": update}
    if update in {"add", "remove"}:
        payload["name"] = args.share_name
    if update == "add":
        payload["path"] = (
            str(object=args.share_path)
            if args.share_path is not None
            else None
        )
        payload["writable"] = args.share_rw
    return Action(operation="share", share_update=payload)


def _profile_or_route_action(*, args: Options) -> Action:
    """Build the fixed provisioning or local-route request.

    Args:
        args: Parsed explicit CLI arguments.

    Returns:
        One scoped guest or management operation.

    Raises:
        ValueError: If the operation arguments are invalid.

    """
    if args.operation == "expose":
        action: str = args.share_action or "add"
        if (
            action not in {"add", "list", "remove"}
            or (action == "list") != (args.port is None)
            or (
                args.port is not None
                and not 1 <= args.port <= Constants.max_port
            )
        ):
            msg: str = (
                "Expose needs a guest port, list, or remove --port 1..65535."
            )
            raise ValueError(msg)
        return Action(
            operation="expose",
            forward={"action": action, "port": args.port},
        )
    if args.share_action not in {"plan", "apply", "verify"}:
        msg = "Provision requires plan, apply or verify."
        raise ValueError(msg)
    return Action(
        operation="run",
        run={
            "argv": (
                (
                    "/Library/Frameworks/Python.framework/Versions/3.13/"
                    "bin/python3.13"
                ),
                "provision/provision.py",
                args.share_action,
                "--profile",
                args.profile,
                "--cache",
                "provision/cache",
            ),
            "timeoutSeconds": args.timeout,
        },
    )


def _actions(
    *,
    args: Options,
    trailing: tuple[str, ...],
) -> tuple[Action, ...]:
    """Build a finite ordered action plan for explicit CLI invocation.

    Args:
        args: Parsed typed options.
        trailing: Literal arguments after the explicit -- separator.

    Returns:
        Commands in submission order, stopping when one fails.

    Raises:
        ValueError: If operation-specific arguments are absent or inconsistent.

    """
    operation: str | None = args.operation
    if operation == "configure":
        return (
            Action(
                operation=operation,
                configuration={
                    "cpu": args.cpu,
                    "memoryGiB": args.memory_gib,
                    "diskGiB": args.disk_gib,
                    "width": args.width,
                    "height": args.height,
                    "network": None
                    if args.network is None
                    else args.network == "on",
                },
            ),
        )
    if operation in {"expose", "provision"}:
        return (_profile_or_route_action(args=args),)
    if operation in {"snapshot", "base"}:
        return (_snapshot_action(args=args),)
    fixed: dict[str, Action] = {
        "logs": Action(
            operation="logs",
            log_request={
                "minutes": args.minutes,
                "limit": args.limit,
                "includeMessage": args.include_message,
            },
        ),
        "stop-all": Action(
            operation="forceStopAll" if args.force else "stopAll",
        ),
        "shell": Action(operation="sshInfo"),
        "sftp": Action(operation="sshInfo"),
    }
    if operation == "share" or (operation is not None and operation in fixed):
        return (
            _share_action(args=args)
            if operation == "share"
            else fixed[operation],
        )
    if operation in {"run", "startup", "copy", "push", "pull", "get"}:
        return _transfers(args=args, trailing=trailing)
    if operation is None:
        msg: str = "Select a session operation."
        raise ValueError(msg)
    return (
        Action(
            operation=operation,
            x=args.x,
            y=args.y,
            key=args.key,
            text=args.text,
            modifiers=tuple(args.modifier),
        ),
    )


def intro_parser() -> ArgumentParser:
    """Create the common CLI help, version and sole-flag demo arguments.

    Returns:
        Parser with the user-facing introduction.

    """
    parser: ArgumentParser = ArgumentParser(
        prog="lorybird",
        description=(
            "Local Apple Silicon VM control. Owner authorization and guest "
            "setup are required; no host command execution."
        ),
        epilog=(
            "Examples: lorybird --demo; lorybird --list; "
            "lorybird a7c92f10 status; lorybird a7c92f10 shell. "
            "See tools/lorybird/README.md and docs/tools/lorybird/DOCS.md."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=Constants.version,
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run the sole-flag offline example, no VM or files changed.",
    )
    return parser


def _parser() -> ArgumentParser:
    """Create the complete local command parser.

    Returns:
        Parser containing bounded lifecycle and guest options.

    """
    parser: ArgumentParser = intro_parser()
    parser.add_argument("--session", type=Path)
    parser.add_argument("--vm")
    parser.add_argument("--list", dest="list_all", action="store_true")
    parser.add_argument("--kill-all", dest="kill_all", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--host", action="store_true")
    parser.add_argument("--guest", action="store_true")
    parser.add_argument("--snapshot-id")
    parser.add_argument("--name")
    parser.add_argument("--minutes", type=int, default=5)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--include-message", action="store_true")
    parser.add_argument(
        "--progress",
        dest="progress_output",
        action="store_true",
    )
    parser.add_argument(
        "--plain",
        action="store_true",
        help="Print authorized logs as plain text",
    )
    parser.add_argument("--identity-file", type=Path)
    parser.add_argument("--export-native", type=Path)
    parser.add_argument("--prepare-credentials", type=Path)
    parser.add_argument("--username", default="lorybird")
    parser.add_argument("--password-file", type=Path)
    parser.add_argument("--ssh-public-key", type=Path)
    parser.add_argument("operation", nargs="?", choices=Constants.operations)
    parser.add_argument(
        "share_action",
        nargs="?",
        choices=(
            "add",
            "list",
            "remove",
            "create",
            "restore",
            "prepare",
            "capture-os",
            "clone-os",
            "clone",
            "launch",
            "plan",
            "apply",
            "verify",
        ),
    )
    parser.add_argument("--port", type=int)
    parser.add_argument(
        "--profile",
        choices=("minimal", "dev", "browser"),
        default="dev",
    )
    parser.add_argument("--share-name")
    parser.add_argument("--share-path", type=Path)
    parser.add_argument("--share-rw", action="store_true")
    parser.add_argument("--x", type=float)
    parser.add_argument("--y", type=float)
    parser.add_argument("--key", type=int)
    parser.add_argument("--text")
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--modifier",
        action="append",
        default=[],
        choices=("command", "shift", "option", "control"),
    )
    parser.add_argument("--cpu", type=int)
    parser.add_argument("--memory-gib", type=int)
    parser.add_argument("--disk-gib", type=int)
    parser.add_argument("--width", type=int)
    parser.add_argument("--height", type=int)
    parser.add_argument("--network", choices=("on", "off"))
    parser.add_argument("--timeout", type=int, default=30)
    parser.add_argument("--argv-json")
    parser.add_argument("--copy", action="append", default=[])
    parser.add_argument("--startup-command", action="append", default=[])
    parser.add_argument("--exchange-root", type=Path)
    parser.add_argument(
        "--json",
        action="store_true",
        help="JSON is always enabled",
    )
    parser.add_argument("--copy-timeout", type=int, default=120)
    parser.add_argument("--samples", type=int, default=1)
    parser.add_argument("--interval", type=float, default=2.0)
    return parser


def _session_for(*, args: Options) -> Path:
    """Resolve only an owner-created exact session pointer, never a last VM.

    Args:
        args: Explicit operation and identifier.

    Returns:
        The ephemeral connection descriptor path.

    Raises:
        ValueError: If mode or exact target is absent or mismatched.
        OSError: If no authorized session exists.
        TypeError: If the supplied descriptor or input has an invalid type.

    """
    if args.session is not None:
        return args.session
    guest_ops: set[str] = {
        "screenshot",
        "click",
        "rightClick",
        "doubleClick",
        "move",
        "scroll",
        "key",
        "text",
        "clipboardRead",
        "clipboardWrite",
        "run",
        "copy",
        "push",
        "pull",
        "get",
        "startup",
        "shell",
        "sftp",
        "telemetry",
        "logs",
        "provision",
    }
    guest: bool = args.guest or (not args.host and args.operation in guest_ops)
    if args.host and args.guest:
        msg: str = "Select only one authority: --host or --guest."
        raise ValueError(msg)
    name: str = "management"
    if guest:
        if args.vm is None:
            msg = "Guest command requires an exact VM ID or --session."
            raise ValueError(msg)
        name = args.vm.replace("-", "").lower()[:8]
        if len(name) != Constants.short_id_length or any(
            c not in "0123456789abcdef" for c in name
        ):
            msg = "Invalid VM short ID."
            raise ValueError(msg)
    pointer: Path = (
        Path.home()
        / "Library"
        / "Application Support"
        / "Lorybird"
        / "Connections"
        / f"{name}.json"
    )
    data: WireValue = loads(s=_read_descriptor(path=pointer))
    if not isinstance(data, dict):
        msg = "Invalid owner session pointer."
        raise TypeError(msg)
    checked: dict[str, WireValue] = data
    descriptor: WireValue = checked.get("descriptor")
    if not isinstance(descriptor, str):
        msg = "Missing session descriptor; authorize locally in Lorybird."
        raise TypeError(msg)
    return Path(descriptor)


def _short_id(*, value: UUID) -> str:
    """Return the stable alias of the immutable full instance UUID.

    Args:
        value: Full VM instance UUID.

    Returns:
        Lowercase eight-character alias.

    """
    return value.hex[:8]


def _ssh_endpoint(*, result: dict[str, WireValue]) -> tuple[str, str, str]:
    """Validate the actual guest network and public host key receipt.

    Args:
        result: Scoped guest endpoint reply.

    Returns:
        Private IPv4 address, username and host public key.

    Raises:
        ValueError: If the endpoint is invalid.
        TypeError: If no authorized SSH receipt exists.

    """
    endpoint: WireValue = result.get("ssh")
    if not isinstance(endpoint, dict):
        msg: str = "Enable guest NAT and Remote Login before opening SSH."
        raise TypeError(msg)
    checked: dict[str, WireValue] = endpoint
    address, username, key, port = (
        checked.get(field)
        for field in ("address", "username", "hostPublicKey", "port")
    )
    if (
        not isinstance(address, str)
        or not isinstance(username, str)
        or not isinstance(key, str)
        or port != Constants.ssh_port
    ):
        msg = "Invalid guest SSH endpoint."
        raise ValueError(msg)
    ip: IPv4Address = IPv4Address(address=address)
    if (
        not any(ip in network for network in Constants.private_networks)
        or not ip.is_private
        or not username
        or username[0] not in "abcdefghijklmnopqrstuvwxyz"
        or len(username) > Constants.username_max
        or any(
            c not in "abcdefghijklmnopqrstuvwxyz0123456789_-" for c in username
        )
        or not key.startswith("ssh-ed25519 ")
        or "\n" in key
    ):
        msg = "Guest endpoint is not a private IPv4/key/account tuple."
        raise ValueError(msg)
    blob: bytes = b64decode(s=key.split(sep=" ", maxsplit=1)[1], validate=True)
    algorithm: bytes = Constants.ed25519_algorithm
    header: bytes = (
        pack(">I", len(algorithm))
        + algorithm
        + pack(
            ">I",
            Constants.ed25519_key_bytes,
        )
    )
    if not blob.startswith(header) or len(blob) != (
        len(header) + Constants.ed25519_key_bytes
    ):
        msg = "Invalid Ed25519 host public key."
        raise ValueError(msg)
    return address, username, key


def _pin_host(*, vm_id: UUID, key: str) -> tuple[str, Path]:
    """Pin the exact guest host key; never replace a different key silently.

    Args:
        vm_id: Immutable guest instance ID.
        key: Actual public host key from the authorized guest.

    Returns:
        SSH alias and private known-hosts file.

    Raises:
        ValueError: If the key changed or directory is unsafe.
        OSError: If the pin cannot be written.

    """
    alias: str = "lorybird-" + str(object=vm_id)
    folder: Path = (
        Path.home() / "Library" / "Application Support" / "Lorybird" / "SSH"
    )
    folder.mkdir(mode=Constants.private_dir_mode, parents=True, exist_ok=True)
    if (
        folder.is_symlink()
        or folder.resolve() != folder
        or S_IMODE(folder.stat().st_mode) != Constants.private_dir_mode
    ):
        msg: str = "Unsafe SSH pin directory."
        raise ValueError(msg)
    pin: Path = folder / (str(object=vm_id) + ".known_hosts")
    expected: bytes = (alias + " " + key + "\n").encode()
    if pin.exists():
        if _read_descriptor(path=pin) != expected:
            msg = "Guest SSH host key changed; verify before replacing pin."
            raise ValueError(msg)
    else:
        fd: int = os_open(
            path=pin,
            flags=O_CREAT | O_EXCL | O_WRONLY | O_NOFOLLOW,
            mode=Constants.private_file_mode,
        )
        try:
            if write(fd, expected) != len(expected):
                msg = "Could not write host key pin."
                raise OSError(msg)
        finally:
            close(fd=fd)
    return alias, pin


def _ssh(
    *,
    args: Options,
    target: Connection,
    result: dict[str, WireValue],
) -> int:
    """Open owner-interactive SSH/SFTP using the actual guest host public key.

    Args:
        args: Explicit shell/SFTP command options.
        target: Guest-bound descriptor; not a host management token.
        result: Authorized guest endpoint receipt.

    Returns:
        SSH/SFTP child exit status.

    Raises:
        ValueError: If scope, private address, key pin or terminal is invalid.
        OSError: If the owner key pin or client cannot be accessed.

    """
    if target.vm_id is None or not stdin.isatty() or not stdout.isatty():
        msg: str = "Guest shell requires a TTY and guest-specific consent."
        raise ValueError(msg)
    address, username, key = _ssh_endpoint(result=result)
    alias, pin = _pin_host(vm_id=target.vm_id, key=key)
    sftp: bool = args.operation == "sftp"
    command: list[str] = [
        "/usr/bin/sftp" if sftp else "/usr/bin/ssh",
        "-F",
        "/dev/null",
        "-o",
        "ProxyCommand=none",
        "-o",
        "ProxyJump=none",
        "-o",
        "PermitLocalCommand=no",
        "-o",
        "ClearAllForwardings=yes",
        "-o",
        "ForwardAgent=no",
        "-o",
        "ForwardX11=no",
        "-o",
        "ControlMaster=no",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "UserKnownHostsFile=" + str(object=pin),
        "-o",
        "GlobalKnownHostsFile=/dev/null",
        "-o",
        "HostKeyAlias=" + alias,
        "-o",
        "IdentitiesOnly=yes",
        "-P" if sftp else "-p",
        "22",
    ]
    if args.identity_file is not None:
        command.extend(("-i", str(object=args.identity_file)))
    command.append(username + "@" + address)
    environment: dict[str, str] = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(object=Path.home()),
        "TERM": environ.get("TERM", "xterm-256color"),
        "LANG": "en_US.UTF-8",
    }
    child: int = posix_spawn(command[0], command, environment)
    _, status = waitpid(child, 0)
    return waitstatus_to_exitcode(status=status)


def _plan(
    *,
    parser: ArgumentParser,
    args: Options,
    trailing: tuple[str, ...],
) -> int:
    """Execute a finite owner-selected local plan.

    Args:
        parser: Parser for actionable errors.
        args: Typed options.
        trailing: Literal argv after --.

    Returns:
        Exit status from the operation sequence.

    Raises:
        ValueError: If the supplied option or scope is invalid.

    """
    if args.session is None and args.operation is None:
        parser.error(message="Specify a VM ID and operation or --list")
    target: Connection = connection(path=_session_for(args=args))
    if (
        target.vm_id is not None
        and args.vm is not None
        and args.vm.lower()
        not in {
            _short_id(value=target.vm_id),
            str(object=target.vm_id).lower(),
        }
    ):
        msg: str = "Requested VM does not match the authorized guest token."
        raise ValueError(msg)
    if args.samples != 1:
        return _watch(args=args, target=target, parser=parser)
    results: list[dict[str, WireValue]] = []
    for action in _actions(args=args, trailing=trailing):
        result: dict[str, WireValue] = request(
            target=target,
            action=replace(
                action,
                target=args.vm,
                emit_progress=args.progress_output,
            ),
        )
        if args.operation in {"shell", "sftp"} and result["ok"] is True:
            return _ssh(args=args, target=target, result=result)
        png: WireValue = result.pop("png")
        if isinstance(png, str):
            result["output"] = save_png(png=png, path=args.output)
        results.append(result)
        if result["ok"] is not True:
            break
    output: WireValue = (
        results[0] if len(results) == 1 else {"results": results}
    )
    if args.plain and args.operation == "logs":
        _ = stdout.write(_plain_logs(result=results[0]))
    else:
        _ = stdout.write(dumps(obj=output, ensure_ascii=False) + "\n")
    return 0 if all(row["ok"] is True for row in results) else 1


def _plain_logs(*, result: dict[str, WireValue]) -> str:
    """Render bounded log rows without interpreting or evaluating their text.

    Args:
        result: Scoped guest or host lifecycle log reply.

    Returns:
        Plain text including unavailable/incomplete status.

    """
    logs: WireValue = result.get("logs")
    if not isinstance(logs, dict):
        return str(object=result.get("message")) + "\n"
    checked: dict[str, WireValue] = logs
    entries: WireValue = checked.get("entries")
    lines: list[str] = [str(object=checked.get("scope"))]
    if isinstance(entries, list):
        for entry in entries:
            if isinstance(entry, dict):
                row: dict[str, WireValue] = entry
                lines.append(
                    " ".join(
                        str(object=row.get(field) or "")
                        for field in (
                            "timestamp",
                            "process",
                            "level",
                            "subsystem",
                            "category",
                            "message",
                        )
                    ),
                )
    return "\n".join(lines) + "\n"


def _watch(
    *,
    args: Options,
    target: Connection,
    parser: ArgumentParser,
) -> int:
    """Stream bounded read-only samples, without a daemon or background log.

    Args:
        args: Explicit sampling limits and operation.
        target: Authorized connection.
        parser: Parser for actionable limit errors.

    Returns:
        Zero for a complete watch, or one on first failed observation.

    """
    if (
        args.operation not in {"status", "telemetry", "logs"}
        or not 1 <= args.samples <= Constants.watch_max_samples
        or not Constants.watch_min_interval
        <= args.interval
        <= Constants.watch_max_interval
    ):
        parser.error(
            message="Watch requires status, telemetry or logs",
        )
    action: Action = replace(
        _actions(args=args, trailing=())[0],
        target=args.vm,
    )
    for index in range(args.samples):
        observed: dict[str, WireValue] = request(target=target, action=action)
        _ = stdout.write(dumps(obj=observed, ensure_ascii=False) + "\n")
        stdout.flush()
        if observed["ok"] is not True:
            return 1
        if index + 1 < args.samples:
            sleep(args.interval)
    return 0


def demo() -> int:
    """Demonstrate actual local validation without a guest or any connection.

    Returns:
        Zero when all intended policy checks have the expected result.

    """
    example_id: UUID = UUID(hex="a7c92f10-1111-2222-3333-444444444444")
    guest: Connection = Connection(
        socket_path=Path("/not-a-real-session/rpc.sock"),
        token="0" * Constants.token_length,
        session=UUID(hex="11111111-2222-3333-4444-555555555555"),
        expiry=time() + 60,
        vm_id=example_id,
    )
    transfer: Action = copy_action(
        spec="Falcon.app:Falcon.app",
        exchange_root=None,
    )
    run_action: Action = Action(
        operation="run",
        run={
            "argv": validate_argv(
                arguments=("/usr/bin/open", "Falcon.app"),
            ),
            "timeoutSeconds": 30,
        },
    )
    validate_request(target=guest, action=transfer)
    validate_request(target=guest, action=run_action)
    denied: dict[str, str] = demo_refusals(guest=guest)
    payload: dict[str, WireValue] = {
        "mode": "SYNTHETIC_OFFLINE_DRY_RUN",
        "guest_execution": "NOT_RUN",
        "instance_id": _short_id(value=example_id),
        "validated": [
            {"operation": "copy", "request": transfer.copy},
            {"operation": "run", "request": run_action.run},
        ],
        "refused": denied,
        "next": "Select local IPSW, provision guest, and authorize in menu.",
    }
    _ = stdout.write(dumps(obj=payload, indent=2) + "\n")
    return 0 if set(denied) == {"cross_instance", "outside_exchange"} else 1


def demo_refusals(*, guest: Connection) -> dict[str, str]:
    """Run actual negative local controls for the offline example.

    Args:
        guest: Explicitly synthetic guest descriptor.

    Returns:
        Refusals observed by the real validation functions.

    """
    denied: dict[str, str] = {}
    try:
        validate_request(
            target=guest,
            action=Action(
                operation="status",
                target="deadbeef",
            ),
        )
    except ValueError as error:
        denied["cross_instance"] = str(object=error)
    try:
        copy_action(spec="../outside:file", exchange_root=None)
    except ValueError as error:
        denied["outside_exchange"] = str(object=error)
    return denied


def normalize_invocation(
    *,
    raw: list[str],
) -> tuple[list[str], tuple[str, ...]]:
    """Normalize shorthand VM and expose syntax, preserving literal argv.

    Args:
        raw: Command-line arguments without the executable name.

    Returns:
        Parsed control arguments and untouched literal guest argv.

    """
    if (
        raw
        and len(raw[0]) == Constants.short_id_length
        and all(c in "0123456789abcdefABCDEF" for c in raw[0])
    ):
        raw = ["--vm", raw[0], *raw[1:]]
    trailing: tuple[str, ...] = ()
    if "--" in raw:
        where: int = raw.index("--")
        trailing = tuple(raw[where + 1 :])
        raw = raw[:where]
    command_index: int = 2 if raw[:1] == ["--vm"] else 0
    if (
        len(raw) > command_index + 1
        and raw[command_index] == "expose"
        and raw[command_index + 1].isdigit()
    ):
        position: int = command_index + 1
        raw[position : position + 1] = ["--port", raw[position]]
    return raw, trailing


def main() -> int:
    """Run the local CLI; never discover or authorize hidden sessions.

    Returns:
        Zero for a successful preparation or guest operation; otherwise one.

    """
    parser: ArgumentParser = _parser()
    raw: list[str] = argv[1:]
    if raw == ["--demo"]:
        return demo()
    raw, trailing = normalize_invocation(raw=raw)
    args: Options = Options()
    _ = parser.parse_args(args=raw, namespace=args)
    if args.demo:
        parser.error(message="--demo must be the sole argument.")
    if args.list_all:
        args.operation = "list"
    if args.kill_all:
        args.operation = "stop-all"
    try:
        if (
            args.export_native is not None
            or args.prepare_credentials is not None
        ):
            if (
                args.session is not None
                or args.operation is not None
                or (
                    args.export_native is not None
                    and args.prepare_credentials is not None
                )
            ):
                parser.error(message="Cannot combine preparation and session")
            path: Path = (
                export_native(destination=args.export_native)
                if args.export_native is not None
                else _credentials(args=args)
            )
            _ = stdout.write(
                dumps(obj={"ok": True, "prepared": str(object=path)}) + "\n",
            )
            return 0
        return _plan(parser=parser, args=args, trailing=trailing)
    except (OSError, ValueError, TypeError) as error:
        _ = stderr.write(str(object=error) + "\n")
        return 1
