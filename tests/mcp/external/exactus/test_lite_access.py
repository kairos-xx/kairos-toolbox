# Copyright (c) 2026 Project contributors.
"""Access links: one URL that opens an environment for an agent.

The runtime is real (queue, environment manager, jobs gateway, signed
links) with the local backend double in place of Docker. The downloaded
client is exercised both in-process and as the actual zipapp.
"""

from __future__ import annotations

from io import BytesIO, StringIO
from json import loads
from subprocess import run
from sys import executable
from time import sleep
from typing import TYPE_CHECKING, Final, cast, final
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

from fastapi.testclient import TestClient

from mcp.external.exactus.runtime import Runtime
from mcp.external.exactus.settings import ServiceSettings
from tests.mcp.external.exactus.test_environments import LocalBackends
from tests.tools.stationer.helpers import check, expect
from tools.district_lite import access
from tools.district_lite.access import (
    AccessError,
    EnvironmentClient,
    Preset,
    Transport,
    main,
    shell,
)
from tools.district_lite.bootstrap import build_script

if TYPE_CHECKING:
    from pathlib import Path
    from subprocess import CompletedProcess
    from urllib.parse import SplitResult

    import pytest
    from mcp_shipyard.hosting.models import JsonObject

    from tests.tools.district.helpers import Response


@final
class Constants:
    """Fixed values of these tests.

    Attributes:
        owner: Authorization header of the owning tenant.
        stranger: Authorization header of another tenant.
        public: Public broker URL the settings advertise.
        bearer: Bearer credential a fabricated preset carries.

    """

    owner: Final[dict[str, str]] = {
        "Authorization": "Bearer alice-alice-alice-alice",
    }
    stranger: Final[dict[str, str]] = {
        "Authorization": "Bearer bobby-bobby-bobby-bobby",
    }
    public: Final[str] = "https://broker.example"
    bearer: Final[str] = "t"


def _runtime(*, root: Path) -> Runtime:
    """Build a runtime whose sandboxes are local directories.

    Args:
        root: Data root.

    Returns:
        The runtime, not started.

    """
    return Runtime(
        settings=ServiceSettings(
            api_keys=(
                "alice|submit,read,cancel|alice-alice-alice-alice",
                "bob|submit,read|bobby-bobby-bobby-bobby",
            ),
            data_root=str(object=root),
            public_url=Constants.public,
        ),
        backend_factory=LocalBackends(),
    )


def _environment(*, client: TestClient) -> str:
    """Create the owner's environment.

    Args:
        client: The test client.

    Returns:
        The environment id.

    """
    return str(
        object=client.put(
            url="/v1/environments/claude/s1",
            headers=Constants.owner,
        ).json()["id"],
    )


def _issue(
    *,
    client: TestClient,
    env_id: str,
    seconds: str = "",
) -> JsonObject:
    """Issue an access link as the owner.

    Args:
        client: The test client.
        env_id: Environment identifier.
        seconds: Optional lifetime query.

    Returns:
        The issue document.

    """
    return cast(
        typ="JsonObject",
        val=client.post(
            url=f"/v1/environments/{env_id}/access{seconds}",
            headers=Constants.owner,
        ).json(),
    )


def _token_of(*, url: str) -> str:
    """Extract the ``t`` parameter of an issued URL.

    Args:
        url: An issued URL.

    Returns:
        The token.

    """
    return parse_qs(qs=urlsplit(url=url).query)["t"][0]


def _transport(*, client: TestClient) -> Transport:
    """Adapt the in-process app to the client's HTTP transport.

    Args:
        client: The test client.

    Returns:
        A transport callable for :class:`EnvironmentClient`.

    """

    def send(
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes,
    ) -> tuple[int, bytes]:
        """Forward one request to the in-process app.

        Args:
            method: HTTP verb.
            url: Absolute URL.
            headers: Request headers.
            body: Request body.

        Returns:
            Status and body.

        """
        parts: SplitResult = urlsplit(url=url)
        path: str = parts.path + (f"?{parts.query}" if parts.query else "")
        reply: Response = client.request(
            method=method,
            url=path,
            headers=headers,
            content=body,
        )
        return reply.status_code, reply.content

    return send


def _preset(*, client: TestClient, env_id: str) -> Preset:
    """Build a preset pointing at the in-process app.

    Args:
        client: The test client.
        env_id: Environment identifier.

    Returns:
        The preset.

    """
    issued: JsonObject = _issue(client=client, env_id=env_id)
    return Preset(
        env_id=env_id,
        token=str(object=issued["token"]),
        routes=("http://testserver",),
        expires_at=cast(typ="float", val=issued["expires_at"]),
    )


def test_issue_returns_urls_and_a_curl_one_liner(tmp_path: Path) -> None:
    """The owner gets script, client and preset URLs on the public route.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    runtime: Runtime = _runtime(root=tmp_path)
    try:
        with TestClient(app=runtime.app) as client:
            env_id: str = _environment(client=client)
            issued: JsonObject = _issue(client=client, env_id=env_id)
            urls: JsonObject = cast(typ="JsonObject", val=issued["urls"])
            expect(
                actual=sorted(urls),
                expected=["client", "preset", "script"],
            )
            for label, name in (
                ("script", "client.sh"),
                ("client", "client.pyz"),
                ("preset", "preset"),
            ):
                check(
                    condition=str(object=urls[label]).startswith(
                        f"{Constants.public}/v1/access/{name}?t=",
                    ),
                    reason=f"{label} URL is wrong: {urls[label]}",
                )
            expect(
                actual=issued["curl"],
                expected=f"curl -fsSL '{urls['script']}' | sh",
            )
            check(
                condition=cast(typ="float", val=issued["expires_at"]) > 0,
                reason="no expiry",
            )
    finally:
        runtime.stop()


def test_only_the_owner_can_issue_a_link(tmp_path: Path) -> None:
    """Strangers and anonymous callers are refused.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    runtime: Runtime = _runtime(root=tmp_path)
    try:
        with TestClient(app=runtime.app) as client:
            env_id: str = _environment(client=client)
            for headers in (Constants.stranger, {}):
                reply: Response = client.post(
                    url=f"/v1/environments/{env_id}/access",
                    headers=headers,
                )
                check(
                    condition=reply.status_code in {401, 403, 404},
                    reason=f"got {reply.status_code}",
                )
    finally:
        runtime.stop()


def test_the_script_is_valid_shell_that_fetches_the_client(
    tmp_path: Path,
) -> None:
    """The bootstrap parses under sh and names the archive URL.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    runtime: Runtime = _runtime(root=tmp_path)
    try:
        with TestClient(app=runtime.app) as client:
            env_id: str = _environment(client=client)
            urls: JsonObject = cast(
                typ="JsonObject",
                val=_issue(client=client, env_id=env_id)["urls"],
            )
            reply: Response = client.get(
                url=str(object=urls["script"]).replace(
                    Constants.public,
                    "",
                ),
            )
            expect(actual=reply.status_code, expected=200)
            script: str = reply.text
            check(
                condition=f"{Constants.public}/v1/access/client.pyz?t="
                in script,
                reason=f"archive URL missing: {script}",
            )
            checked: CompletedProcess[str] = run(
                args=["sh", "-n"],
                input=script,
                text=True,
                capture_output=True,
                check=False,
            )
            expect(actual=checked.returncode, expected=0)
    finally:
        runtime.stop()


def test_script_quotes_hostile_values() -> None:
    """A URL or id with shell metacharacters stays inert."""
    script: str = build_script(
        env_id="e;rm -rf ~",
        archive_url="https://x/y?t=a'b;c",
    )
    checked: CompletedProcess[str] = run(
        args=["sh", "-n"],
        input=script,
        text=True,
        capture_output=True,
        check=False,
    )
    expect(actual=checked.returncode, expected=0)
    check(condition="rm -rf ~;" not in script, reason="id not neutralized")
    check(condition="t=a'\"'\"'b;c'" in script, reason="url not quoted")


def test_the_downloaded_client_is_preset_and_really_runs(
    tmp_path: Path,
) -> None:
    """The archive holds the preset and executes as a real zipapp.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    runtime: Runtime = _runtime(root=tmp_path)
    try:
        with TestClient(app=runtime.app) as client:
            env_id: str = _environment(client=client)
            urls: JsonObject = cast(
                typ="JsonObject",
                val=_issue(client=client, env_id=env_id)["urls"],
            )
            reply: Response = client.get(
                url="/v1/access/client.pyz",
                params={"t": _token_of(url=str(object=urls["client"]))},
            )
            expect(actual=reply.status_code, expected=200)
            with ZipFile(file=BytesIO(initial_bytes=reply.content)) as bundle:
                names: set[str] = set(bundle.namelist())
                preset: JsonObject = loads(s=bundle.read(name="preset.json"))
            check(
                condition={
                    "preset.json",
                    "__main__.py",
                    "tools/district_lite/access.py",
                }
                <= names,
                reason=f"archive incomplete: {sorted(names)}",
            )
            expect(actual=preset["env_id"], expected=env_id)
            expect(actual=preset["routes"], expected=[Constants.public])
            built: Path = tmp_path / "client.pyz"
            built.write_bytes(data=reply.content)
            ran: CompletedProcess[str] = run(
                args=[executable, "-I", str(object=built), "info"],
                capture_output=True,
                text=True,
                check=False,
            )
            expect(actual=ran.returncode, expected=0)
            info: JsonObject = loads(s=ran.stdout)
            expect(actual=info["env_id"], expected=env_id)
    finally:
        runtime.stop()


def test_bad_tokens_are_refused_everywhere(tmp_path: Path) -> None:
    """Missing, forged, API-key and invitation tokens never work.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    runtime: Runtime = _runtime(root=tmp_path)
    try:
        with TestClient(app=runtime.app) as client:
            env_id: str = _environment(client=client)
            invitation: str = str(
                object=client.post(
                    url=f"/v1/environments/{env_id}/invitation",
                    headers=Constants.owner,
                ).json()["uri"],
            )
            for token in (
                "",
                "forged.token",
                "alice-alice-alice-alice",
                invitation,
            ):
                for path in (
                    "/v1/access/client.sh",
                    "/v1/access/client.pyz",
                    "/v1/access/preset",
                ):
                    reply: Response = client.get(
                        url=path,
                        params={"t": token},
                    )
                    expect(actual=reply.status_code, expected=401)
                bearer: Response = client.get(
                    url="/v1/access/jobs/j1",
                    headers={"Authorization": f"Bearer {token}"},
                )
                expect(actual=bearer.status_code, expected=401)
    finally:
        runtime.stop()


def test_an_expired_link_stops_working(tmp_path: Path) -> None:
    """A one-second link is dead after two.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    runtime: Runtime = _runtime(root=tmp_path)
    try:
        with TestClient(app=runtime.app) as client:
            env_id: str = _environment(client=client)
            issued: JsonObject = _issue(
                client=client,
                env_id=env_id,
                seconds="?seconds=1",
            )
            token: str = str(object=issued["token"])
            expect(
                actual=client.get(
                    url="/v1/access/preset",
                    params={"t": token},
                ).status_code,
                expected=200,
            )
            sleep(2.1)
            expect(
                actual=client.get(
                    url="/v1/access/preset",
                    params={"t": token},
                ).status_code,
                expected=401,
            )
    finally:
        runtime.stop()


def test_preset_never_echoes_the_token(tmp_path: Path) -> None:
    """The JSON description omits the credential.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    runtime: Runtime = _runtime(root=tmp_path)
    try:
        with TestClient(app=runtime.app) as client:
            env_id: str = _environment(client=client)
            token: str = str(
                object=_issue(client=client, env_id=env_id)["token"],
            )
            reply: Response = client.get(
                url="/v1/access/preset",
                params={"t": token},
            )
            expect(actual=reply.status_code, expected=200)
            check(condition=token not in reply.text, reason="token leaked")
            expect(actual=reply.json()["env_id"], expected=env_id)
    finally:
        runtime.stop()


def test_the_client_runs_commands_and_reports_their_exit_status(
    tmp_path: Path,
) -> None:
    """A command's output streams back and its exit code is returned.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    runtime: Runtime = _runtime(root=tmp_path)
    try:
        with TestClient(app=runtime.app) as client:
            env_id: str = _environment(client=client)
            remote: EnvironmentClient = EnvironmentClient(
                preset=_preset(client=client, env_id=env_id),
                transport=_transport(client=client),
            )
            out: StringIO = StringIO()
            status: int = remote.run(
                argv=("sh", "-c", "echo hello; echo oops >&2; exit 3"),
                write=out.write,
            )
            expect(actual=status, expected=3)
            check(
                condition="hello" in out.getvalue()
                and "oops" in out.getvalue(),
                reason=f"output lost: {out.getvalue()!r}",
            )
    finally:
        runtime.stop()


def test_the_prompt_runs_lines_and_tracks_the_directory(
    tmp_path: Path,
) -> None:
    """Each line is a job; ``cd`` persists between lines.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    runtime: Runtime = _runtime(root=tmp_path)
    try:
        with TestClient(app=runtime.app) as client:
            env_id: str = _environment(client=client)
            remote: EnvironmentClient = EnvironmentClient(
                preset=_preset(client=client, env_id=env_id),
                transport=_transport(client=client),
            )
            lines: list[str] = [
                "mkdir -p sub/deep",
                "cd sub/deep",
                "pwd",
                "cd ../..",
                "pwd",
                "false",
                "exit",
            ]
            out: StringIO = StringIO()

            def read() -> str:
                """Return the next scripted line.

                Returns:
                    The line.

                """
                return lines.pop(0)

            status: int = shell(client=remote, read=read, write=out.write)
            expect(actual=status, expected=1)
            text: str = out.getvalue()
            check(
                condition="sub/deep\n" in text,
                reason=f"cd did not persist: {text!r}",
            )
            check(
                condition="[exit 1]" in text and "[exit 0]" in text,
                reason=f"exit statuses missing: {text!r}",
            )
            check(
                condition=f"district[{env_id}]$ " in text,
                reason="prompt missing",
            )
    finally:
        runtime.stop()


def test_the_prompt_ends_cleanly_at_end_of_input(tmp_path: Path) -> None:
    """EOF leaves the prompt with the last status.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    runtime: Runtime = _runtime(root=tmp_path)
    try:
        with TestClient(app=runtime.app) as client:
            env_id: str = _environment(client=client)
            remote: EnvironmentClient = EnvironmentClient(
                preset=_preset(client=client, env_id=env_id),
                transport=_transport(client=client),
            )

            def read() -> str:
                """Simulate closed input.

                Returns:
                    The line; unreachable, input is closed.

                Raises:
                    EOFError: Always.

                """
                raise EOFError

            expect(
                actual=shell(client=remote, read=read, write=StringIO().write),
                expected=0,
            )
    finally:
        runtime.stop()


def test_a_destroyed_environment_invalidates_its_links(
    tmp_path: Path,
) -> None:
    """The token outlives the environment but stops opening it.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    runtime: Runtime = _runtime(root=tmp_path)
    try:
        with TestClient(app=runtime.app) as client:
            env_id: str = _environment(client=client)
            token: str = str(
                object=_issue(client=client, env_id=env_id)["token"],
            )
            expect(
                actual=client.delete(
                    url=f"/v1/environments/{env_id}",
                    headers=Constants.owner,
                ).status_code,
                expected=200,
            )
            reply: Response = client.get(
                url="/v1/access/preset",
                params={"t": token},
            )
            check(
                condition=reply.status_code in {403, 404},
                reason=f"got {reply.status_code}",
            )
    finally:
        runtime.stop()


def test_job_bodies_are_validated(tmp_path: Path) -> None:
    """Malformed job documents are 400, never reach the shell.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    runtime: Runtime = _runtime(root=tmp_path)
    try:
        with TestClient(app=runtime.app) as client:
            env_id: str = _environment(client=client)
            headers: dict[str, str] = {
                "Authorization": "Bearer "
                + str(object=_issue(client=client, env_id=env_id)["token"]),
            }
            for body in (
                "",
                "[]",
                "{",
                '{"argv": []}',
                '{"argv": "ls"}',
                '{"argv": [1]}',
                '{"argv": ["ls"], "cwd": 5}',
                '{"argv": ["ls"], "timeout": -1}',
                '{"argv": ["ls"], "timeout": true}',
                '{"argv": ["' + "x" * 9000 + '"]}',
            ):
                reply: Response = client.post(
                    url="/v1/access/jobs",
                    headers=headers,
                    content=body,
                )
                expect(actual=reply.status_code, expected=400)
    finally:
        runtime.stop()


def _call(
    *,
    client: TestClient,
    headers: dict[str, str],
    env_id: str,
) -> JsonObject:
    """Call the ``environment_access`` tool over the in-process app.

    Args:
        client: The test client.
        headers: Authorization.
        env_id: Environment identifier.

    Returns:
        The tool result.

    """
    answer: JsonObject = client.post(
        url="/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "environment_access",
                "arguments": {"env_id": env_id, "seconds": 60},
            },
        },
    ).json()
    return cast(typ="JsonObject", val=answer["result"])


def test_the_mcp_tool_issues_the_same_link(tmp_path: Path) -> None:
    """``environment_access`` returns URLs and refuses other tenants.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    runtime: Runtime = _runtime(root=tmp_path)
    try:
        with TestClient(app=runtime.app) as client:
            env_id: str = _environment(client=client)
            good: JsonObject = _call(
                client=client,
                headers=Constants.owner,
                env_id=env_id,
            )
            expect(actual=good["isError"], expected=False)
            data: JsonObject = cast(
                typ="JsonObject",
                val=good["structuredContent"],
            )
            check(
                condition=str(object=data["curl"]).startswith("curl -fsSL"),
                reason="no curl one-liner",
            )
            urls: JsonObject = cast(typ="JsonObject", val=data["urls"])
            token: str = _token_of(url=str(object=urls["preset"]))
            expect(
                actual=client.get(
                    url="/v1/access/preset",
                    params={"t": token},
                ).status_code,
                expected=200,
            )
            expect(
                actual=_call(
                    client=client,
                    headers=Constants.stranger,
                    env_id=env_id,
                )["isError"],
                expected=True,
            )
    finally:
        runtime.stop()


def test_client_errors_are_reported_not_raised() -> None:
    """Bad presets, expired links and unreachable brokers fail cleanly.

    Raises:
        AssertionError: If a bad preset or dead broker is accepted.

    """
    for text in (
        "{",
        "[]",
        '{"env_id": "e"}',
        '{"env_id":"e","token":"t","routes":[],"expires_at":1}',
    ):
        try:
            _ = Preset.parse(text=text)
        except AccessError:
            continue
        msg: str = f"{text!r} should be rejected"
        raise AssertionError(msg)

    def refuse(
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes,
    ) -> tuple[int, bytes]:
        """Behave like a broker that is down.

        Args:
            method: HTTP verb.
            url: Absolute URL.
            headers: Request headers.
            body: Request body.

        Returns:
            Never returns.

        Raises:
            AccessError: Always.

        """
        del method, url, headers, body
        msg: str = "connection refused"
        raise AccessError(msg)

    live: Preset = Preset(
        env_id="e",
        token=Constants.bearer,
        routes=("http://a", "http://b"),
        expires_at=4102444800.0,
    )
    try:
        _ = EnvironmentClient(preset=live, transport=refuse).base()
    except AccessError as error:
        check(
            condition="http://a" not in str(object=error)
            or "refused" in str(object=error),
            reason=str(object=error),
        )
    else:
        msg = "an unreachable broker must raise"
        raise AssertionError(msg)
    expired: Preset = Preset(
        env_id="e",
        token=Constants.bearer,
        routes=("http://a",),
        expires_at=1.0,
    )
    try:
        _ = EnvironmentClient(preset=expired, transport=refuse).base()
    except AccessError as error:
        check(condition="expired" in str(object=error), reason="not expiry")
    else:
        msg = "an expired link must raise"
        raise AssertionError(msg)


def test_main_reports_usage_and_missing_presets(tmp_path: Path) -> None:
    """Unknown commands and non-archives exit with status 2.

    Args:
        tmp_path: Temporary directory supplied by pytest.

    """
    plain: Path = tmp_path / "not-a-zip.pyz"
    plain.write_text(data="hello", encoding="utf-8")
    expect(actual=main(arguments=("info",), archive=plain), expected=2)
    bare: Path = tmp_path / "bare.pyz"
    with ZipFile(file=bare, mode="w") as bundle:
        bundle.writestr(zinfo_or_arcname="x", data="1")
    expect(actual=main(arguments=("info",), archive=bare), expected=2)
    full: Path = tmp_path / "full.pyz"
    with ZipFile(file=full, mode="w") as bundle:
        bundle.writestr(
            zinfo_or_arcname="preset.json",
            data='{"env_id":"e","token":"t","routes":["http://a"],'
            '"expires_at":4102444800}',
        )
    expect(actual=main(arguments=("bogus",), archive=full), expected=2)
    expect(actual=main(arguments=("run",), archive=full), expected=2)
    expect(
        actual=main(arguments=("run", "--bad", "x", "--", "ls"), archive=full),
        expected=2,
    )


@final
class _Reply:
    """A canned response for the connection double.

    Attributes:
        status: HTTP status the double reports.

    """

    status: int = 201

    @staticmethod
    def read() -> bytes:
        """Return the canned body.

        Returns:
            Response bytes.

        """
        return b'{"ok": true}'


class _Connection:
    """A connection double recording what the transport asks.

    Attributes:
        opened: Records construction arguments.
        requests: Records every request.
        closed: Records every close.

    """

    opened: Final[list[str]] = []
    requests: Final[list[tuple[str, str, bytes]]] = []
    closed: Final[list[int]] = []

    def __init__(
        self,
        *,
        host: str,
        port: int | None,
        timeout: float,
    ) -> None:
        """Record construction.

        Args:
            host: Remote host.
            port: Remote port.
            timeout: Request timeout.

        """
        del timeout
        type(self).opened.append(f"{host}:{port}")

    @staticmethod
    def getresponse() -> _Reply:
        """Return the canned response.

        Returns:
            The response double.

        """
        return _Reply()

    def request(
        self,
        *,
        method: str,
        url: str,
        body: bytes | None,
        headers: dict[str, str],
    ) -> None:
        """Record one request.

        Args:
            method: HTTP verb.
            url: Request target.
            body: Request body.
            headers: Request headers.

        """
        del headers
        type(self).requests.append((method, url, body or b""))

    def close(self) -> None:
        """Record the close."""
        type(self).closed.append(1)


def test_http_transport_sends_and_closes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The stdlib transport picks the scheme class and always closes.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    """
    _Connection.opened.clear()
    _Connection.requests.clear()
    _Connection.closed.clear()
    monkeypatch.setattr(
        target=access,
        name="HTTPConnection",
        value=_Connection,
    )
    monkeypatch.setattr(
        target=access,
        name="HTTPSConnection",
        value=_Connection,
    )
    status, payload = access.http_transport(
        method="POST",
        url="http://broker.test:8080/v1/access/jobs?x=1",
        headers={"a": "b"},
        body=b"{}",
    )
    expect(actual=status, expected=201)
    expect(actual=payload, expected=b'{"ok": true}')
    expect(
        actual=_Connection.requests,
        expected=[("POST", "/v1/access/jobs?x=1", b"{}")],
    )
    expect(actual=_Connection.opened, expected=["broker.test:8080"])
    expect(actual=_Connection.closed, expected=[1])


@final
class _FailingConnection(_Connection):
    """A connection double whose request always fails."""

    def request(
        self,
        *,
        method: str,
        url: str,
        body: bytes | None,
        headers: dict[str, str],
    ) -> None:
        """Fail every request.

        Args:
            method: HTTP verb.
            url: Request target.
            body: Request body.
            headers: Request headers.

        Raises:
            OSError: Always, simulating a dead network.

        """
        del method, url, body, headers
        msg: str = "connection refused"
        raise OSError(msg)


def test_http_transport_wraps_network_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unreachable endpoint raises and still closes the connection.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Raises:
        AssertionError: If the failure is swallowed.

    """
    _FailingConnection.opened.clear()
    _FailingConnection.requests.clear()
    _FailingConnection.closed.clear()
    monkeypatch.setattr(
        target=access,
        name="HTTPConnection",
        value=_FailingConnection,
    )
    monkeypatch.setattr(
        target=access,
        name="HTTPSConnection",
        value=_FailingConnection,
    )
    try:
        _ = access.http_transport(
            method="GET",
            url="https://dead.example/health",
            headers={},
            body=b"",
        )
    except AccessError as error:
        check(
            condition="cannot reach dead.example" in str(object=error),
            reason=str(object=error),
        )
    else:
        msg: str = "a dead endpoint must raise"
        raise AssertionError(msg)
    expect(actual=_FailingConnection.closed, expected=[1])


def test_base_reports_why_every_route_failed() -> None:
    """Unreachable and non-200 routes are both named in the error.

    Raises:
        AssertionError: If a dead pair of routes is accepted.

    """

    def mixed(
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes,
    ) -> tuple[int, bytes]:
        """Fail the first route; answer 503 on the second.

        Args:
            method: HTTP verb.
            url: Absolute URL.
            headers: Request headers.
            body: Request body.

        Returns:
            Status and body of the failing answer.

        Raises:
            AccessError: For the first route.

        """
        del method, headers, body
        if url.startswith("http://a"):
            msg: str = "offline"
            raise AccessError(msg)
        return 503, b""

    client: EnvironmentClient = EnvironmentClient(
        preset=Preset(
            env_id="e",
            token=Constants.bearer,
            routes=("http://a", "http://b"),
            expires_at=4102444800.0,
        ),
        transport=mixed,
    )
    try:
        _ = client.base()
    except AccessError as error:
        check(
            condition="offline" in str(object=error)
            and "503" in str(object=error),
            reason=str(object=error),
        )
    else:
        msg: str = "a dead pair of routes must raise"
        raise AssertionError(msg)


def test_call_reports_refusals_and_junk_answers() -> None:
    """A refusal carries the detail; an undecodable answer is described.

    Raises:
        AssertionError: If a bad answer is accepted.

    """

    def refuse(
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes,
    ) -> tuple[int, bytes]:
        """Answer 400 with a JSON detail.

        Args:
            method: HTTP verb.
            url: Absolute URL.
            headers: Request headers.
            body: Request body.

        Returns:
            The refusal.

        """
        del method, headers, body
        if url.endswith("/health"):
            return 200, b"{}"
        return 400, b'{"detail": "refused politely"}'

    refused: EnvironmentClient = EnvironmentClient(
        preset=Preset(
            env_id="e",
            token=Constants.bearer,
            routes=("http://a",),
            expires_at=4102444800.0,
        ),
        transport=refuse,
    )
    try:
        _ = refused.call(method="GET", path="/v1/access/jobs")
    except AccessError as error:
        check(
            condition="refused politely" in str(object=error),
            reason=str(object=error),
        )
    else:
        msg: str = "a refused call must raise"
        raise AssertionError(msg)

    def junk(
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes,
    ) -> tuple[int, bytes]:
        """Answer 200 with text that is not JSON.

        Args:
            method: HTTP verb.
            url: Absolute URL.
            headers: Request headers.
            body: Request body.

        Returns:
            The junk answer.

        """
        del method, headers, body
        if url.endswith("/health"):
            return 200, b"{}"
        return 200, b"not json{"

    broken: EnvironmentClient = EnvironmentClient(
        preset=Preset(
            env_id="e",
            token=Constants.bearer,
            routes=("http://a",),
            expires_at=4102444800.0,
        ),
        transport=junk,
    )
    try:
        _ = broken.call(method="GET", path="/v1/access/jobs")
    except AccessError as error:
        check(
            condition="not json" in str(object=error),
            reason=str(object=error),
        )
    else:
        msg = "an undecodable answer must raise"
        raise AssertionError(msg)


def test_run_returns_the_exit_status_and_reports_a_lost_job() -> None:
    """The exit code comes back; a lost job raises.

    Raises:
        AssertionError: If a lost job is not reported.

    """

    def exit_seven(
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes,
    ) -> tuple[int, bytes]:
        """Play a job that exits with status 7.

        Args:
            method: HTTP verb.
            url: Absolute URL.
            headers: Request headers.
            body: Request body.

        Returns:
            The staged replies.

        """
        del headers, body
        if method == "POST":
            return 200, b'{"id": "job-7"}'
        if "/log" in url:
            return 200, b'{"text": "", "next": 0}'
        return 200, b'{"state": "exited", "exit": {"code": 7}}'

    out: StringIO = StringIO()
    finished: EnvironmentClient = EnvironmentClient(
        preset=Preset(
            env_id="e",
            token=Constants.bearer,
            routes=("http://a",),
            expires_at=4102444800.0,
        ),
        transport=exit_seven,
    )
    expect(
        actual=finished.run(argv=("false",), write=out.write),
        expected=7,
    )

    def lost(
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes,
    ) -> tuple[int, bytes]:
        """Play a job that the broker loses.

        Args:
            method: HTTP verb.
            url: Absolute URL.
            headers: Request headers.
            body: Request body.

        Returns:
            The staged replies.

        """
        del headers, body
        if method == "POST":
            return 200, b'{"id": "job-lost"}'
        if "/log" in url:
            return 200, b'{"text": "", "next": 0}'
        return 200, b'{"state": "lost"}'

    gone: EnvironmentClient = EnvironmentClient(
        preset=Preset(
            env_id="e",
            token=Constants.bearer,
            routes=("http://a",),
            expires_at=4102444800.0,
        ),
        transport=lost,
    )
    try:
        _ = gone.run(argv=("x",), write=out.write)
    except AccessError as error:
        check(
            condition="lost" in str(object=error),
            reason=str(object=error),
        )
    else:
        msg: str = "a lost job must raise"
        raise AssertionError(msg)


def test_the_prompt_tracks_cd_and_survives_broker_errors() -> None:
    """``cd`` re-targets later jobs and a refused job reports an error."""

    def answer(
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes,
    ) -> tuple[int, bytes]:
        """Play jobs; refuse the one whose body says ``broken``.

        Args:
            method: HTTP verb.
            url: Absolute URL.
            headers: Request headers.
            body: Request body.

        Returns:
            The staged replies.

        """
        del headers
        if method == "POST":
            if "broken" in body.decode(encoding="utf-8"):
                return 400, b'{"detail": "no"}'
            return 200, b'{"id": "j"}'
        if "/log" in url:
            return 200, b'{"text": "", "next": 0}'
        return 200, b'{"state": "exited", "exit": {"code": 3}}'

    seen: list[str] = []

    def watching(
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes,
    ) -> tuple[int, bytes]:
        """Record POST bodies and delegate to the answer double.

        Args:
            method: HTTP verb.
            url: Absolute URL.
            headers: Request headers.
            body: Request body.

        Returns:
            The staged replies.

        """
        if method == "POST":
            seen.append(body.decode(encoding="utf-8"))
        return answer(method=method, url=url, headers=headers, body=body)

    inputs: list[str] = ["cd sub/dir", "make test", "broken", "exit"]
    position: list[int] = [0]

    def read() -> str:
        """Return the next scripted line.

        Returns:
            The line.

        """
        line: str = inputs[position[0]]
        position[0] += 1
        return line

    out: StringIO = StringIO()
    status: int = shell(
        client=EnvironmentClient(
            preset=Preset(
                env_id="e",
                token=Constants.bearer,
                routes=("http://a",),
                expires_at=4102444800.0,
            ),
            transport=watching,
        ),
        read=read,
        write=out.write,
    )
    expect(actual=status, expected=1)
    check(
        condition=bool(seen)
        and all('"cwd": "sub/dir"' in body for body in seen),
        reason=f"cwd not tracked: {seen}",
    )
    check(
        condition="error:" in out.getvalue(),
        reason="broker error not shown",
    )


def test_main_serves_the_remaining_commands(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """info, job lookups, shell and run each reach the broker.

    Args:
        tmp_path: Temporary directory supplied by pytest.
        monkeypatch: Pytest monkeypatch fixture.

    """
    full: Path = tmp_path / "full.pyz"
    with ZipFile(file=full, mode="w") as bundle:
        bundle.writestr(
            zinfo_or_arcname="preset.json",
            data='{"env_id":"e","token":"t","routes":["http://a"],'
            '"expires_at":4102444800}',
        )
    out: StringIO = StringIO()
    monkeypatch.setattr(target=access, name="stdout", value=out)
    monkeypatch.setattr(
        target=access,
        name="stdin",
        value=StringIO(initial_value="exit\n"),
    )

    def answer(
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes,
    ) -> tuple[int, bytes]:
        """Answer every access route with a staged reply.

        Args:
            method: HTTP verb.
            url: Absolute URL.
            headers: Request headers.
            body: Request body.

        Returns:
            The staged replies.

        """
        del headers, body
        if method == "POST":
            return 200, b'{"id": "j1"}'
        if "/log" in url:
            return 200, b'{"text": "", "next": 0}'
        return 200, b'{"state": "exited", "exit": {"code": 0}}'

    expect(
        actual=main(arguments=("info",), archive=full, transport=answer),
        expected=0,
    )
    check(
        condition='"env_id": "e"' in out.getvalue(),
        reason="info output missing",
    )
    for command in ("status", "log", "result", "stop"):
        expect(
            actual=main(
                arguments=(command, "j1"),
                archive=full,
                transport=answer,
            ),
            expected=0,
        )
    expect(
        actual=main(arguments=("shell",), archive=full, transport=answer),
        expected=0,
    )
    expect(
        actual=main(
            arguments=("run", "--timeout", "5", "--cwd", "x", "--", "ls"),
            archive=full,
            transport=answer,
        ),
        expected=0,
    )


def test_an_empty_stdin_ends_the_prompt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """EOF on stdin closes the shell with status 0.

    Args:
        tmp_path: Temporary directory supplied by pytest.
        monkeypatch: Pytest monkeypatch fixture.

    """
    full: Path = tmp_path / "full.pyz"
    with ZipFile(file=full, mode="w") as bundle:
        bundle.writestr(
            zinfo_or_arcname="preset.json",
            data='{"env_id":"e","token":"t","routes":["http://a"],'
            '"expires_at":4102444800}',
        )
    monkeypatch.setattr(target=access, name="stdout", value=StringIO())
    monkeypatch.setattr(
        target=access,
        name="stdin",
        value=StringIO(initial_value=""),
    )

    def dead(
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes,
    ) -> tuple[int, bytes]:
        """Report any unexpected broker call.

        Args:
            method: HTTP verb.
            url: Absolute URL.
            headers: Request headers.
            body: Request body.

        Returns:
            Never returns.

        Raises:
            AssertionError: Always, no call may happen.

        """
        del method, url, headers, body
        msg: str = "no broker call expected at EOF"
        raise AssertionError(msg)

    expect(
        actual=main(arguments=("shell",), archive=full, transport=dead),
        expected=0,
    )
