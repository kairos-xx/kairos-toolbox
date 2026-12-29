# Copyright (c) 2026 Project contributors.
"""Preset client for a broker-managed environment, built from an access link.

The broker serves this module inside a ``client.pyz`` whose root holds a
``preset.json``: the environment, the reachable endpoints in preference
order, and a bearer token. Running the archive therefore needs no
configuration: ``python3 client.pyz run -- make test`` runs the command in
the right environment, and with no arguments it opens a prompt that does
the same for every line you type.

Every command is a District lite job started through the broker. A prompt
line is run with ``sh -c`` in the tracked working directory, so ``cd``
persists but other shell state, such as exported variables, does not. This
is a job runner over HTTP, not an attached terminal.
"""

from __future__ import annotations

from dataclasses import dataclass
from http.client import HTTPConnection, HTTPResponse, HTTPSConnection
from json import JSONDecodeError, dumps, loads
from pathlib import Path, PurePosixPath
from shlex import split
from sys import argv, stderr, stdin, stdout
from textwrap import dedent
from time import sleep, time
from typing import TYPE_CHECKING, Final, cast, final
from urllib.parse import quote, urlsplit
from zipfile import ZipFile, is_zipfile

if TYPE_CHECKING:
    from collections.abc import Callable
    from urllib.parse import SplitResult
type JsonValue = (
    bool
    | int
    | float
    | str
    | list["JsonValue"]
    | dict[str, "JsonValue"]
    | None
)
type JsonObject = dict[str, JsonValue]
type Transport = Callable[[str, str, dict[str, str], bytes], tuple[int, bytes]]


@final
class Constants:
    """Group client timing and wording.

    Attributes:
        preset_name: Preset file at the archive root.
        poll_seconds: Pause between two log polls.
        probe_seconds: Time allowed for one endpoint health probe.
        request_seconds: Time allowed for one broker request.
        status_ok: HTTP status of a healthy broker.
        status_error: HTTP status at which the broker refused.
        cd_words: Words a ``cd`` prompt line may hold.
        usage: Command summary.

    """

    preset_name: Final[str] = "preset.json"
    poll_seconds: Final[float] = 0.4
    probe_seconds: Final[float] = 3.0
    request_seconds: Final[float] = 60.0
    status_ok: Final[int] = 200
    status_error: Final[int] = 400
    cd_words: Final[int] = 2
    usage: Final[str] = dedent(
        text="""\
    usage: client.pyz [run [--timeout S] [--cwd DIR] -- CMD...]
                      [status|log|result|stop JOB] [info] [shell]
    """,
    )


class AccessError(RuntimeError):
    """Report a failure to reach or use the environment."""


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Preset:
    """What the downloaded client is configured with.

    Attributes:
        env_id: Environment the client opens.
        token: Bearer token for the broker's access routes.
        routes: Broker base URLs, most preferred first.
        expires_at: Epoch second the token stops working.

    """

    env_id: str
    token: str
    routes: tuple[str, ...]
    expires_at: float

    @classmethod
    def parse(cls, *, text: str) -> Preset:
        """Decode a preset document.

        Args:
            text: Contents of ``preset.json``.

        Returns:
            The preset.

        Raises:
            AccessError: When the document is damaged or incomplete.

        """
        try:
            raw: JsonValue = cast(typ="JsonValue", val=loads(s=text))
        except JSONDecodeError:
            raw = None
        if not isinstance(raw, dict):
            msg: str = "preset is not a JSON object"
            raise AccessError(msg)
        routes: JsonValue = raw.get("routes")
        env_id: JsonValue = raw.get("env_id")
        token: JsonValue = raw.get("token")
        expires: JsonValue = raw.get("expires_at")
        if (
            not isinstance(env_id, str)
            or not isinstance(token, str)
            or not isinstance(routes, list)
            or not all(isinstance(route, str) for route in routes)
            or not isinstance(expires, int | float)
            or not routes
        ):
            msg = "preset is incomplete"
            raise AccessError(msg)
        return cls(
            env_id=env_id,
            token=token,
            routes=tuple(str(object=route) for route in routes),
            expires_at=float(expires),
        )


def load_preset(*, archive: Path) -> Preset:
    """Read the preset from a client archive.

    Args:
        archive: Path of the running ``client.pyz``.

    Returns:
        The preset.

    Raises:
        AccessError: When the file is not an archive holding a preset.

    """
    if not is_zipfile(filename=archive):
        msg: str = f"{archive} is not a client archive"
        raise AccessError(msg)
    with ZipFile(file=archive) as bundle:
        try:
            text: str = bundle.read(name=Constants.preset_name).decode(
                encoding="utf-8",
            )
        except KeyError:
            msg = "archive has no preset"
            raise AccessError(msg) from None
    return Preset.parse(text=text)


def http_transport(
    method: str,
    url: str,
    headers: dict[str, str],
    body: bytes,
) -> tuple[int, bytes]:
    """Send one HTTP request with the standard library.

    Args:
        method: HTTP verb.
        url: Absolute URL.
        headers: Request headers.
        body: Request body.

    Returns:
        The status and the response body.

    Raises:
        AccessError: When the endpoint cannot be reached.

    """
    parts: SplitResult = urlsplit(url=url)
    connection_type: type[HTTPConnection] = (
        HTTPSConnection if parts.scheme == "https" else (HTTPConnection)
    )
    connection: HTTPConnection = connection_type(
        host=parts.hostname or "",
        port=parts.port,
        timeout=Constants.request_seconds,
    )
    target: str = parts.path + (f"?{parts.query}" if parts.query else "")
    try:
        connection.request(
            method=method,
            url=target,
            body=body or None,
            headers=headers,
        )
        response: HTTPResponse = connection.getresponse()
        return response.status, response.read()
    except OSError as error:
        msg: str = f"cannot reach {parts.netloc}: {error}"
        raise AccessError(msg) from error
    finally:
        connection.close()


@final
class EnvironmentClient:
    """Run jobs in the preset environment through the broker."""

    def __init__(
        self,
        *,
        preset: Preset,
        transport: Transport = http_transport,
        clock: Callable[[], float] = time,
    ) -> None:
        """Bind the client to a preset.

        Args:
            preset: Environment, routes and token.
            transport: Sends one HTTP request; replaceable for tests.
            clock: Wall clock in epoch seconds.

        """
        self._preset: Preset = preset
        self._transport: Transport = transport
        self._clock: Callable[[], float] = clock
        self._base: str | None = None

    @property
    def preset(self) -> Preset:
        """Return the preset the client was built with.

        Returns:
            The preset.

        """
        return self._preset

    def base(self) -> str:
        """Pick the first preset route whose broker answers.

        Returns:
            The chosen base URL, remembered for later calls.

        Raises:
            AccessError: When the link expired or no route answers.

        """
        if self._base is not None:
            return self._base
        if self._clock() >= self._preset.expires_at:
            msg: str = "this access link has expired; ask for a new one"
            raise AccessError(msg)
        failures: list[str] = []
        for route in self._preset.routes:
            try:
                status, _ = self._transport(
                    "GET",
                    f"{route.rstrip('/')}/health",
                    {},
                    b"",
                )
            except AccessError as error:
                failures.append(str(object=error))
                continue
            if status == Constants.status_ok:
                self._base = route.rstrip("/")
                return self._base
            failures.append(f"{route} answered {status}")
        msg = "no route reaches the broker: " + "; ".join(failures)
        raise AccessError(msg)

    def call(
        self,
        *,
        method: str,
        path: str,
        body: JsonObject | None = None,
    ) -> JsonObject:
        """Call one access route of the broker.

        Args:
            method: HTTP verb.
            path: Path below the broker, starting with ``/v1/access``.
            body: JSON request body, if any.

        Returns:
            The decoded JSON answer.

        Raises:
            AccessError: When the broker refuses or answers nonsense.

        """
        headers: dict[str, str] = {
            "authorization": f"Bearer {self._preset.token}",
            "content-type": "application/json",
        }
        status, payload = self._transport(
            method,
            f"{self.base()}{path}",
            headers,
            dumps(obj=body).encode(encoding="utf-8") if body else b"",
        )
        try:
            decoded: JsonValue = cast(
                typ="JsonValue",
                val=loads(s=payload.decode(encoding="utf-8")),
            )
        except (JSONDecodeError, UnicodeDecodeError):
            decoded = None
        if status >= Constants.status_error or not isinstance(decoded, dict):
            detail: str = (
                str(object=decoded.get("detail", decoded))
                if isinstance(decoded, dict)
                else payload[:200].decode(encoding="utf-8", errors="replace")
            )
            msg: str = f"broker answered {status}: {detail}"
            raise AccessError(msg)
        return decoded

    def run(
        self,
        *,
        argv: tuple[str, ...],
        cwd: str = "",
        timeout: float = 0.0,
        write: Callable[[str], int] = stdout.write,
    ) -> int:
        """Run a command, stream its output and return its exit status.

        Args:
            argv: Command and arguments; no shell is involved.
            cwd: Directory below the workspace to run in.
            timeout: Time limit in seconds; zero for none.
            write: Receives output as it arrives.

        Returns:
            The command's exit status; a negative value is a signal.

        Raises:
            AccessError: When the job is lost or the broker misbehaves.

        """
        payload: JsonObject = cast(
            typ="JsonObject",
            val={
                "argv": list(argv),
                "cwd": cwd,
                "timeout": timeout,
            },
        )
        started: JsonObject = self.call(
            method="POST",
            path="/v1/access/jobs",
            body=payload,
        )
        job: str = str(object=started["id"])
        offset: int = 0
        exited: bool = False
        while True:
            chunk: JsonObject = self.call(
                method="GET",
                path=(
                    f"/v1/access/jobs/{quote(string=job)}/log?offset={offset}"
                ),
            )
            text: object = chunk.get("text", "")
            if isinstance(text, str) and text:
                _ = write(text)
            following: object = chunk.get("next", offset)
            offset = following if isinstance(following, int) else offset
            state: JsonObject = self.call(
                method="GET",
                path=f"/v1/access/jobs/{quote(string=job)}",
            )
            if state.get("state") == "exited":
                if not exited or (isinstance(text, str) and text):
                    exited = True
                    continue
                recorded: object = state.get("exit")
                code: object = (
                    recorded.get("code")
                    if isinstance(recorded, dict)
                    else None
                )
                return code if isinstance(code, int) else 1
            if state.get("state") in {"lost", "missing"}:
                msg: str = f"job {job} is {state['state']}"
                raise AccessError(msg)
            sleep(Constants.poll_seconds)


def _resolve(*, cwd: str, target: str) -> str:
    """Resolve a ``cd`` target inside the tracked directory.

    Args:
        cwd: Tracked working directory.
        target: Directory the user asked for.

    Returns:
        The new tracked directory.

    """
    joined: PurePosixPath = PurePosixPath(cwd) / target
    parts: list[str] = []
    for part in joined.parts:
        if part == "..":
            if parts:
                _ = parts.pop()
        elif part not in {"/", "."}:
            parts.append(part)
    return "/".join(parts)


def shell(
    *,
    client: EnvironmentClient,
    read: Callable[[], str],
    write: Callable[[str], int],
) -> int:
    """Run lines typed at a prompt as jobs, tracking the directory.

    Args:
        client: Environment client.
        read: Returns the next input line; ``EOFError`` ends the prompt.
        write: Receives prompt text and output.

    Returns:
        Exit status of the last command run.

    """
    cwd: str = ""
    last: int = 0
    while True:
        _ = write(f"district[{client.preset.env_id}]$ ")
        try:
            line: str = read().strip()
        except EOFError:
            _ = write("\n")
            return last
        if not line:
            continue
        if line in {"exit", "quit"}:
            return last
        words: list[str] = split(s=line)
        if words[:1] == ["cd"] and len(words) <= Constants.cd_words:
            target: str = words[1] if len(words) == Constants.cd_words else ""
            cwd = _resolve(cwd=cwd, target=target)
            continue
        try:
            last = client.run(argv=("sh", "-c", line), cwd=cwd, write=write)
        except AccessError as error:
            _ = write(f"error: {error}\n")
            last = 1
        else:
            _ = write(f"[exit {last}]\n")


def main(
    *,
    arguments: tuple[str, ...] | None = None,
    archive: Path | None = None,
    transport: Transport = http_transport,
) -> int:
    """Run the preset client.

    Args:
        arguments: Command-line arguments, or ``None`` to use
            ``sys.argv``.
        archive: Client archive holding the preset; the running archive
            when omitted.
        transport: Sends HTTP requests; replaceable for tests.

    Returns:
        Process exit status; ``2`` for usage or access errors.

    """
    words: tuple[str, ...] = (
        tuple(argv[1:]) if arguments is None else arguments
    )
    try:
        client: EnvironmentClient = EnvironmentClient(
            preset=load_preset(archive=archive or Path(argv[0])),
            transport=transport,
        )
        return _dispatch(client=client, words=words)
    except AccessError as error:
        _ = stderr.write(f"district-lite: {error}\n")
        return 2


def _dispatch(*, client: EnvironmentClient, words: tuple[str, ...]) -> int:
    """Run one client command.

    Args:
        client: Environment client.
        words: Command and arguments.

    Returns:
        Process exit status.

    Raises:
        AccessError: When the arguments are invalid or a call fails.

    """
    command: str = words[0] if words else "shell"
    rest: tuple[str, ...] = words[1:]
    if command == "shell":
        return shell(
            client=client,
            read=_readline,
            write=stdout.write,
        )
    if command == "info":
        _ = stdout.write(
            dumps(
                obj={
                    "env_id": client.preset.env_id,
                    "routes": list(client.preset.routes),
                    "expires_in_seconds": max(
                        round(number=client.preset.expires_at - time()),
                        0,
                    ),
                },
                indent=2,
            )
            + "\n",
        )
        return 0
    if command == "run":
        return _run(client=client, rest=rest)
    if command in {"status", "log", "result", "stop"} and len(rest) == 1:
        method: str = "POST" if command == "stop" else "GET"
        suffix: str = "" if command == "status" else f"/{command}"
        _ = stdout.write(
            dumps(
                obj=client.call(
                    method=method,
                    path=f"/v1/access/jobs/{quote(string=rest[0])}{suffix}",
                ),
                indent=2,
            )
            + "\n",
        )
        return 0
    _ = stderr.write(Constants.usage)
    msg: str = "unknown command or wrong arguments"
    raise AccessError(msg)


def _run(*, client: EnvironmentClient, rest: tuple[str, ...]) -> int:
    """Parse and run ``run [--timeout S] [--cwd DIR] -- CMD...``.

    Args:
        client: Environment client.
        rest: Arguments after ``run``.

    Returns:
        The command's exit status.

    Raises:
        AccessError: When the arguments are invalid.

    """
    timeout: float = 0.0
    cwd: str = ""
    index: int = 0
    while index < len(rest) and rest[index] != "--":
        flag: str = rest[index]
        value: str = rest[index + 1] if index + 1 < len(rest) else ""
        if flag == "--timeout" and value.replace(".", "", count=1).isdigit():
            timeout = float(value)
        elif flag == "--cwd" and value:
            cwd = value
        else:
            msg: str = f"bad option {flag}"
            raise AccessError(msg)
        index += 2
    command: tuple[str, ...] = rest[index + 1 :]
    if not command:
        msg = "run needs a command after --"
        raise AccessError(msg)
    return client.run(argv=command, cwd=cwd, timeout=timeout)


def _readline() -> str:
    """Read one line from standard input.

    Returns:
        The line without its newline.

    Raises:
        EOFError: At end of input.

    """
    line: str = stdin.readline()
    if not line:
        raise EOFError
    return line.rstrip("\n")
