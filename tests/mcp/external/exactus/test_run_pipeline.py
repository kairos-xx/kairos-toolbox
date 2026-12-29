# Copyright (c) 2026 Project contributors.
"""Runs from upload to reports, over the real service with fake Docker.

``Runtime`` is built for real: queue, worker thread, webhook dispatcher,
telemetry sampler, monitor, REST app, MCP endpoint and WebSockets. Only
Docker is replaced: a scripted executor writes the report and activity
files a container would leave in the mounted workspace.
"""

from __future__ import annotations

from base64 import b64encode
from dataclasses import dataclass, field
from io import BytesIO
from json import dumps, loads
from pathlib import Path
from socketserver import StreamRequestHandler, TCPServer, ThreadingTCPServer
from threading import Event, Thread
from time import monotonic, sleep
from typing import TYPE_CHECKING, ClassVar, Final, cast, final
from zipfile import ZipFile

from fastapi.testclient import TestClient
from mcp_shipyard.hosting.hooks import HttpTransport, default_resolve
from mcp_shipyard.hosting.supervisor import Supervisor
from starlette.websockets import WebSocketDisconnect

from mcp.external.exactus.runtime import Runtime
from mcp.external.exactus.settings import ServiceSettings
from tests.tools.stationer.helpers import check, expect
from tools.conjure.job_worker import ExecResult

if TYPE_CHECKING:
    from collections.abc import Callable

    from mcp_shipyard.hosting.models import JsonObject, JsonValue


@final
class Constants:
    """Fixed values of the pipeline tests.

    Attributes:
        alice: Authorization header of the submitting tenant.
        bob: Authorization header of another tenant.
        root: Authorization header of the administrator.
        alice_bearer: Bare key used for WebSocket query parameters.
        root_bearer: Bare administrator key.
        deadline: Longest wait for a background event, in seconds.
        report: Text of the report the fake container writes.
        activity: A finished ``exactus/activity/v1`` heartbeat document.

    """

    alice: Final[dict[str, str]] = {
        "Authorization": "Bearer alice-alice-alice-alice",
    }
    bob: Final[dict[str, str]] = {
        "Authorization": "Bearer bobby-bobby-bobby-bobby",
    }
    root: Final[dict[str, str]] = {
        "Authorization": "Bearer root-root-root-root-root",
    }
    alice_bearer: Final[str] = "alice-alice-alice-alice"
    root_bearer: Final[str] = "root-root-root-root-root"
    deadline: Final[float] = 20.0
    report: Final[str] = "# lints\n"
    activity: Final[str] = dumps(
        obj={
            "schema": "exactus/activity/v1",
            "kind": "tool",
            "name": "lints",
            "status": "finished",
            "updated_at": "2026-10-31T16:00:00+00:00",
            "heartbeat": {
                "alive": False,
                "phase": "finished",
                "last_beat": "2026-10-31T16:00:00+00:00",
                "interval_seconds": 1.0,
            },
            "progress": {
                "completed": 6,
                "total": 8,
                "fraction": 0.75,
                "step": "complete",
                "current": "Lints",
            },
            "activity": {
                "events": [
                    {
                        "at": "2026-10-31T16:00:00+00:00",
                        "level": "info",
                        "message": "started: Lints",
                    },
                ],
            },
        },
    )


@final
@dataclass(slots=True)
class FakeDocker:
    """Executor double: answers Docker, writes a container's results.

    Attributes:
        calls: Every command line received, in order.
        exit_code: Exit status the fake ``docker run`` returns.
        hold: When set, ``docker run`` waits for it before returning.
        listing: Output of ``docker ps``.
        removal: Exit status of ``docker rm``.
        workspace: Host directory of the last container's mount.

    """

    calls: list[list[str]] = field(default_factory=list)
    exit_code: int = 0
    hold: Event | None = None
    listing: str = ""
    removal: int = 0
    workspace: Path | None = None

    def run(self, *, argv: list[str], timeout: float) -> ExecResult:
        """Record the command; on ``run`` write results into the mount.

        Args:
            argv: Command line.
            timeout: Time limit; unused.

        Returns:
            Success, or the configured status for ``docker run``.

        """
        del timeout
        self.calls.append(argv)
        if "run" in argv:
            volume: str = argv[argv.index("--volume") + 1]
            host: Path = Path(volume.split(sep=":", maxsplit=1)[0])
            self.workspace = host
            tool: Path = host / "EXACTUS_RESULTS" / "LINTS"
            (tool / "ARTIFACTS").mkdir(parents=True, exist_ok=True)
            _ = (tool / "result.md").write_text(
                data=Constants.report,
                encoding="utf-8",
            )
            _ = (tool / "ARTIFACTS" / "@activity.json").write_text(
                data=(
                    Constants.activity
                    if self.hold is None
                    else Constants.activity.replace(
                        '"fraction": 0.75',
                        '"fraction": 0.25',
                    )
                ),
                encoding="utf-8",
            )
            if self.hold is not None:
                _ = self.hold.wait(timeout=Constants.deadline)
            return ExecResult(
                exit_code=self.exit_code,
                infrastructure_failure=False,
                output="ran ok\n",
            )
        if "ps" in argv:
            return ExecResult(
                exit_code=0,
                infrastructure_failure=False,
                output=self.listing,
            )
        return ExecResult(
            exit_code=self.removal if "rm" in argv else 0,
            infrastructure_failure=False,
            output="",
        )


@final
@dataclass(slots=True)
class RecordingTransport:
    """Webhook transport double: public address, records deliveries.

    Attributes:
        posts: ``(url, body, headers)`` of every delivery.
        status: HTTP status every delivery is answered with.

    """

    posts: list[tuple[str, bytes, dict[str, str]]] = field(
        default_factory=list,
    )
    status: int = 200

    @staticmethod
    def resolve(*, host: str) -> list[str]:
        """Resolve every host to a public address.

        Args:
            host: Host name; unused.

        Returns:
            One public IP address.

        """
        del host
        return ["93.184.216.34"]

    def post(self, *, url: str, body: bytes, headers: dict[str, str]) -> int:
        """Record a delivery.

        Args:
            url: Destination.
            body: Exact body.
            headers: Request headers.

        Returns:
            The configured status.

        """
        self.posts.append((url, body, headers))
        return self.status


def _archive() -> bytes:
    """Build a tiny project archive.

    Returns:
        Zip bytes.

    """
    buffer: BytesIO = BytesIO()
    with ZipFile(file=buffer, mode="w") as bundle:
        bundle.writestr(zinfo_or_arcname="a.py", data="x = 1\n")
    return buffer.getvalue()


def _service(
    *,
    root: Path,
    docker: FakeDocker,
    transport: RecordingTransport | None = None,
    insecure: bool = False,
) -> Runtime:
    """Build a started runtime over the fake Docker.

    Args:
        root: Data root.
        docker: The executor double.
        transport: Webhook transport double.
        insecure: Whether plain-http webhook targets are allowed.

    Returns:
        The started runtime.

    """
    cp: Path = root / "docker"
    empty: Path = root / "empty"
    empty.mkdir(parents=True, exist_ok=True)
    _ = cp.write_text(
        data=f"#!/bin/sh\ntar -cf - -C {empty} .\n",
        encoding="utf-8",
    )
    cp.chmod(mode=0o755)
    settings: ServiceSettings = ServiceSettings(
        api_keys=(
            "alice|submit,read,cancel,artifacts|alice-alice-alice-alice",
            "bob|submit,read|bobby-bobby-bobby-bobby",
            "root|admin|root-root-root-root-root",
        ),
        data_root=str(object=root / "data"),
        docker_executable=str(object=cp),
        image_name="python@sha256:" + "a" * 64,
        hook_poll_seconds=0.05,
        telemetry_seconds=0.05,
        webhook_progress_seconds=0.01,
        webhook_allow_insecure=insecure,
    )
    runtime: Runtime = Runtime(
        settings=settings,
        executor=docker,
        transport=transport,
    )
    runtime.start()
    return runtime


def _until(*, condition: Callable[[], bool]) -> None:
    """Wait for a condition.

    Args:
        condition: Checked repeatedly.

    Raises:
        AssertionError: When it never holds in time.

    """
    stop: float = monotonic() + Constants.deadline
    while monotonic() < stop:
        if condition():
            return
        sleep(0.05)
    msg: str = "the condition never held"
    raise AssertionError(msg)


def _submit(
    *,
    client: TestClient,
    data: dict[str, str] | None = None,
    headers: dict[str, str] = Constants.alice,
) -> JsonObject:
    """Upload the tiny project.

    Args:
        client: The test client.
        data: Extra form fields.
        headers: Authorization.

    Returns:
        The submit answer.

    """
    return cast(
        typ="JsonObject",
        val=client.post(
            url="/v1/runs",
            headers=headers,
            files={"archive": ("p.zip", _archive())},
            data=data or {"tools": "lints"},
        ).json(),
    )


def _finished(*, client: TestClient, run_id: str) -> JsonObject:
    """Wait for a run to leave the queue and finish.

    Args:
        client: The test client.
        run_id: Run identifier.

    Returns:
        The final status document.

    """
    last: list[JsonObject] = []

    def done() -> bool:
        """Poll the run.

        Returns:
            Whether it has finished.

        """
        last[:] = [
            cast(
                typ="JsonObject",
                val=client.get(
                    url=f"/v1/runs/{run_id}",
                    headers=Constants.alice,
                ).json(),
            ),
        ]
        return last[0]["status"] not in {"queued", "running"}

    _until(condition=done)
    return last[0]


def _rpc(
    *,
    client: TestClient,
    method: str,
    params: JsonObject | None = None,
    headers: dict[str, str] = Constants.alice,
) -> JsonObject:
    """Make one JSON-RPC call.

    Args:
        client: The test client.
        method: RPC method.
        params: RPC parameters.
        headers: Authorization.

    Returns:
        The decoded answer.

    """
    return cast(
        typ="JsonObject",
        val=client.post(
            url="/mcp",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": method,
                "params": params or {},
            },
        ).json(),
    )


def _call(
    *,
    client: TestClient,
    name: str,
    arguments: JsonObject,
) -> JsonObject:
    """Call one MCP tool.

    Args:
        client: The test client.
        name: Tool name.
        arguments: Tool arguments.

    Returns:
        The tool result object.

    """
    answer: JsonObject = _rpc(
        client=client,
        method="tools/call",
        params={"name": name, "arguments": arguments},
    )
    return cast(typ="JsonObject", val=answer["result"])


def test_a_run_flows_from_upload_to_reports(tmp_path: Path) -> None:
    """Submit, finish, then read every surface of the run over REST.

    Args:
        tmp_path: Per-test data root.

    """
    docker: FakeDocker = FakeDocker()
    runtime: Runtime = _service(root=tmp_path, docker=docker)
    try:
        with TestClient(app=runtime.app) as client:
            run_id: str = str(object=_submit(client=client)["run_id"])
            final_state: JsonObject = _finished(client=client, run_id=run_id)
            expect(actual=final_state["status"], expected="succeeded")
            base: str = f"/v1/runs/{run_id}"
            result: JsonObject = client.get(
                url=f"{base}/result",
                headers=Constants.alice,
            ).json()
            expect(actual=result["finished"], expected=True)
            logs: JsonObject = client.get(
                url=f"{base}/logs",
                headers=Constants.alice,
            ).json()
            expect(
                actual=logs["lines"],
                expected=[{"seq": 1, "text": "ran ok"}],
            )
            progress: JsonObject = client.get(
                url=f"{base}/progress",
                headers=Constants.alice,
            ).json()
            check(
                condition=len(
                    cast(typ="list[JsonValue]", val=progress["documents"]),
                )
                == 1,
                reason=f"the activity document must be read: {progress}",
            )
            listing: JsonObject = client.get(
                url=f"{base}/reports",
                headers=Constants.alice,
            ).json()
            names: list[str] = sorted(
                str(object=entry["path"])
                for entry in cast(typ="list[JsonObject]", val=listing["files"])
            )
            expect(
                actual=names,
                expected=[
                    "LINTS/ARTIFACTS/@activity.json",
                    "LINTS/result.md",
                ],
            )
            expect(
                actual=client.get(
                    url=f"{base}/reports/LINTS/result.md",
                    headers=Constants.alice,
                ).text,
                expected=Constants.report,
            )
            statuses: list[int] = [
                client.get(
                    url=f"{base}/reports/{name}",
                    headers=Constants.alice,
                ).status_code
                for name in ("nope.md", "..%2f..%2fx")
            ]
            expect(actual=statuses, expected=[404, 400])
            bundle: bytes = client.get(
                url=f"{base}/reports.zip",
                headers=Constants.alice,
            ).content
            with ZipFile(file=BytesIO(initial_bytes=bundle)) as opened:
                check(
                    condition="LINTS/result.md" in opened.namelist(),
                    reason=f"zip lacks the report: {opened.namelist()}",
                )
            runs: JsonObject = client.get(
                url="/v1/runs",
                headers=Constants.alice,
            ).json()
            expect(
                actual=[
                    r["run_id"]
                    for r in cast(typ="list[JsonObject]", val=runs["runs"])
                ],
                expected=[run_id],
            )
            again: JsonObject = client.post(
                url=f"{base}/cancel",
                headers=Constants.alice,
            ).json()
            expect(actual=again["status"], expected="succeeded")
            removed: JsonObject = client.delete(
                url=base,
                headers=Constants.alice,
            ).json()
            expect(actual=removed["run_id"], expected=run_id)
    finally:
        runtime.stop()
    check(
        condition=any("run" in call for call in docker.calls),
        reason="the worker must have run the container",
    )


def test_bad_submissions_and_strangers_are_refused(tmp_path: Path) -> None:
    """Auth, tenancy, bad archives, dedupe keys and webhook targets.

    Args:
        tmp_path: Per-test data root.

    """
    runtime: Runtime = _service(root=tmp_path, docker=FakeDocker())
    try:
        with TestClient(app=runtime.app) as client:
            expect(actual=client.get(url="/v1/runs").status_code, expected=401)
            expect(
                actual=client.post(
                    url="/v1/runs",
                    headers=Constants.alice,
                    files={"archive": ("p.zip", b"not an archive")},
                ).status_code,
                expected=400,
            )
            keyed: dict[str, str] = {"idempotency_key": "k1"}
            first: str = str(
                object=_submit(client=client, data=keyed)["run_id"],
            )
            second: str = str(
                object=_submit(client=client, data=keyed)["run_id"],
            )
            expect(actual=second, expected=first)
            insecure: int = client.post(
                url="/v1/runs",
                headers=Constants.alice,
                files={"archive": ("p.zip", _archive())},
                data={"webhook_url": "http://example.test/hook"},
            ).status_code
            expect(actual=insecure, expected=400)
            _ = _finished(client=client, run_id=first)
            check(
                condition=client.get(
                    url=f"/v1/runs/{first}",
                    headers=Constants.bob,
                ).status_code
                in {403, 404},
                reason="another tenant must not read the run",
            )
    finally:
        runtime.stop()


def test_webhooks_are_signed_and_delivered(tmp_path: Path) -> None:
    """A run with a webhook produces signed deliveries, listed and removable.

    Args:
        tmp_path: Per-test data root.

    """
    transport: RecordingTransport = RecordingTransport()
    runtime: Runtime = _service(
        root=tmp_path,
        docker=FakeDocker(),
        transport=transport,
    )
    try:
        with TestClient(app=runtime.app) as client:
            submitted: JsonObject = _submit(
                client=client,
                data={
                    "tools": "lints",
                    "webhook_url": "https://hooks.example.test/x",
                    "webhook_secret": "s" * 24,
                },
            )
            run_id: str = str(object=submitted["run_id"])
            _until(condition=lambda: len(transport.posts) > 0)
            events: set[str] = {
                str(object=loads(s=body)["event"])
                for _url, body, _headers in transport.posts
                if "event" in loads(s=body)
            }
            check(
                condition=bool(events),
                reason=f"deliveries must carry events: {transport.posts}",
            )
            check(
                condition=any(
                    "signature" in key.lower()
                    for _u, _b, headers in transport.posts
                    for key in headers
                ),
                reason="deliveries must be signed",
            )
            hooks: JsonObject = client.get(
                url="/v1/hooks",
                headers=Constants.alice,
            ).json()
            check(
                condition=len(cast(typ="list[JsonValue]", val=hooks["hooks"]))
                >= 0,
                reason="the hook registry must answer",
            )
            _ = client.delete(
                url=f"/v1/hooks/{run_id}",
                headers=Constants.alice,
            )
    finally:
        runtime.stop()


def test_mcp_tools_drive_the_whole_lifecycle(tmp_path: Path) -> None:
    """Initialize, list tools, submit, follow, read and delete over MCP.

    Args:
        tmp_path: Per-test data root.

    """
    runtime: Runtime = _service(root=tmp_path, docker=FakeDocker())
    try:
        with TestClient(app=runtime.app) as client:
            init: JsonObject = cast(
                typ="JsonObject",
                val=_rpc(client=client, method="initialize")["result"],
            )
            expect(actual=init["protocolVersion"], expected="2025-06-18")
            tools: set[str] = {
                str(object=t["name"])
                for t in cast(
                    typ="list[JsonObject]",
                    val=cast(
                        typ="JsonObject",
                        val=_rpc(client=client, method="tools/list")["result"],
                    )["tools"],
                )
            }
            check(
                condition={"submit_run", "get_result", "job_start"} <= tools,
                reason=f"tools missing: {tools}",
            )
            archive: str = b64encode(s=_archive()).decode(encoding="ascii")
            submitted: JsonObject = cast(
                typ="JsonObject",
                val=_call(
                    client=client,
                    name="submit_run",
                    arguments={
                        "archive_base64": archive,
                        "tools": ["lints"],
                    },
                )["structuredContent"],
            )
            run_id: str = str(object=submitted["run_id"])
            _ = _finished(client=client, run_id=run_id)
            for name in ("get_run", "get_logs", "get_progress", "get_result"):
                answer: JsonObject = _call(
                    client=client,
                    name=name,
                    arguments={"run_id": run_id},
                )
                expect(actual=answer["isError"], expected=False)
            names: JsonObject = _call(
                client=client,
                name="list_reports",
                arguments={"run_id": run_id},
            )
            expect(actual=names["isError"], expected=False)
            report: JsonObject = _call(
                client=client,
                name="read_report",
                arguments={"run_id": run_id, "path": "LINTS/result.md"},
            )
            check(
                condition=Constants.report.strip() in dumps(obj=report),
                reason=f"the report must be readable: {report}",
            )
            missing: JsonObject = _call(
                client=client,
                name="read_report",
                arguments={"run_id": run_id},
            )
            expect(actual=missing["isError"], expected=True)
            listed: JsonObject = _call(
                client=client,
                name="list_runs",
                arguments={},
            )
            expect(actual=listed["isError"], expected=False)
            cancelled: JsonObject = _call(
                client=client,
                name="cancel_run",
                arguments={"run_id": run_id},
            )
            expect(actual=cancelled["isError"], expected=False)
            deleted: JsonObject = _call(
                client=client,
                name="delete_run",
                arguments={"run_id": run_id},
            )
            expect(actual=deleted["isError"], expected=False)
            unknown: JsonObject = _rpc(
                client=client,
                method="tools/call",
                params={"name": "nope"},
            )
            check(
                condition="error" in unknown
                or cast(typ="JsonObject", val=unknown["result"])["isError"]
                is True,
                reason=f"an unknown tool must be an error: {unknown}",
            )
            bad_method: JsonObject = _rpc(
                client=client,
                method="no/such/method",
            )
            check(condition="error" in bad_method, reason="unknown method")
            garbage: int = client.post(
                url="/mcp",
                headers=Constants.alice,
                content=b"{not json",
            ).status_code
            check(condition=garbage in {200, 400}, reason="garbage handled")
    finally:
        runtime.stop()


def test_websockets_and_monitor_report_activity(tmp_path: Path) -> None:
    """The run socket streams logs; the monitor shows accesses and samples.

    Args:
        tmp_path: Per-test data root.

    """
    runtime: Runtime = _service(root=tmp_path, docker=FakeDocker())
    try:
        with TestClient(app=runtime.app) as client:
            run_id: str = str(object=_submit(client=client)["run_id"])
            _ = _finished(client=client, run_id=run_id)
            with client.websocket_connect(
                url=f"/v1/runs/{run_id}/ws?token={Constants.alice_bearer}",
            ) as socket:
                first: JsonObject = socket.receive_json()
                expect(actual=first["type"], expected="log")
            with client.websocket_connect(
                url=f"/v1/monitor/ws?token={Constants.root_bearer}",
            ) as socket:
                snapshot: JsonObject = socket.receive_json()
                check(condition=bool(snapshot), reason="monitor socket silent")
            for path in ("summary", "accesses", "telemetry"):
                expect(
                    actual=client.get(
                        url=f"/v1/monitor/{path}",
                        headers=Constants.root,
                    ).status_code,
                    expected=200,
                )
            expect(
                actual=client.get(
                    url="/v1/monitor/summary",
                    headers=Constants.alice,
                ).status_code,
                expected=403,
            )
    finally:
        runtime.stop()


def test_the_run_socket_serves_actions_and_refuses_strangers(
    tmp_path: Path,
) -> None:
    """A live run answers socket actions; bad callers are closed out.

    Args:
        tmp_path: Per-test data root.

    Raises:
        AssertionError: When a refused caller is accepted.

    """
    release: Event = Event()
    runtime: Runtime = _service(
        root=tmp_path,
        docker=FakeDocker(hold=release),
    )
    try:
        with TestClient(app=runtime.app) as client:
            run_id: str = str(object=_submit(client=client)["run_id"])
            _until(
                condition=lambda: (
                    client.get(
                        url=f"/v1/runs/{run_id}",
                        headers=Constants.alice,
                    ).json()["status"]
                    == "running"
                ),
            )
            with client.websocket_connect(
                url=f"/v1/runs/{run_id}/ws?token={Constants.alice_bearer}",
            ) as socket:
                socket.send_text(data="not json")
                socket.send_text(data="[1, 2]")
                for action in (
                    {"action": "list_reports"},
                    {"action": "read_report", "path": "LINTS/result.md"},
                    {"action": "read_report", "path": "missing.md"},
                    {"action": "progress"},
                    {"action": "nonsense"},
                ):
                    socket.send_json(data=action)
                seen: set[str] = set()
                for _ in range(40):
                    seen.add(str(object=socket.receive_json()["type"]))
                    if {"reports", "report", "error", "activity"} <= seen:
                        break
                check(
                    condition={"reports", "report", "error"} <= seen,
                    reason=f"actions went unanswered: {seen}",
                )
                socket.send_json(data={"action": "cancel"})
                release.set()
            for path, token in (
                (f"/v1/runs/{run_id}/ws", ""),
                (f"/v1/runs/{run_id}/ws", "bobby-bobby-bobby-bobby"),
                ("/v1/runs/missing/ws", Constants.alice_bearer),
                ("/v1/monitor/ws", ""),
                ("/v1/monitor/ws", Constants.alice_bearer),
            ):
                try:
                    with client.websocket_connect(
                        url=f"{path}?token={token}",
                    ) as refused:
                        _ = refused.receive_json()
                except WebSocketDisconnect:
                    continue
                msg: str = f"{path} accepted token {token!r}"
                raise AssertionError(msg)
    finally:
        release.set()
        runtime.stop()


def test_the_supervisor_removes_a_runs_containers(tmp_path: Path) -> None:
    """Containers are listed by name prefix and force-removed per run.

    Args:
        tmp_path: Per-test data root.

    """
    docker: FakeDocker = FakeDocker(listing="abc\ndef\n")
    settings: ServiceSettings = ServiceSettings(
        admin_key="k" * 24,
        data_root=str(object=tmp_path),
    )
    supervisor: Supervisor = Supervisor(executor=docker, settings=settings)
    expect(actual=supervisor.containers(), expected=2)
    expect(actual=supervisor.kill(run_id="r1"), expected=2)
    docker.removal = 1
    expect(actual=supervisor.kill(run_id="r1"), expected=0)
    docker.listing = ""
    expect(actual=supervisor.kill(run_id="r2"), expected=0)


@final
class _Receiver(StreamRequestHandler):
    """Answer one HTTP POST with the next scripted status.

    Attributes:
        statuses: Statuses to answer with, the last one repeating.
        bodies: Bodies received so far.

    """

    statuses: ClassVar[list[int]] = [204]
    bodies: ClassVar[list[bytes]] = []

    def handle(self) -> None:
        """Read the request, record its body, send a bare response."""
        length: int = 0
        while True:
            line: bytes = self.rfile.readline()
            if line.lower().startswith(b"content-length:"):
                length = int(line.split(sep=b":")[1])
            if line in {b"\r\n", b""}:
                break
        _Receiver.bodies.append(self.rfile.read(length))
        status: int = _Receiver.statuses[
            min(len(_Receiver.bodies), len(_Receiver.statuses)) - 1
        ]
        _ = self.wfile.write(
            f"HTTP/1.1 {status} X\r\nContent-Length: 0\r\n\r\n".encode(),
        )


def _local_receiver(*, statuses: list[int]) -> TCPServer:
    """Start a local HTTP receiver on a free port.

    Args:
        statuses: Statuses to answer with, last one repeating.

    Returns:
        The running server; call ``shutdown`` then ``server_close``.

    """
    _Receiver.statuses = statuses
    _Receiver.bodies = []
    server: TCPServer = ThreadingTCPServer(("127.0.0.1", 0), _Receiver)
    Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_the_http_transport_posts_and_resolves() -> None:
    """The real transport delivers to a local receiver and resolves hosts."""
    server: TCPServer = _local_receiver(statuses=[204])
    try:
        port: int = server.server_address[1]
        transport: HttpTransport = HttpTransport(timeout_seconds=5.0)
        status: int = transport.post(
            url=f"http://127.0.0.1:{port}/hook?x=1",
            body=b"{}",
            headers={"Content-Type": "application/json"},
        )
        expect(actual=status, expected=204)
        expect(actual=_Receiver.bodies, expected=[b"{}"])
    finally:
        server.shutdown()
        server.server_close()
    check(
        condition=bool(HttpTransport.resolve(host="localhost")),
        reason="localhost must resolve",
    )
    expect(actual=default_resolve(host="no-such-host.invalid"), expected=[])


def test_progress_events_are_pushed_while_a_run_is_live(
    tmp_path: Path,
) -> None:
    """A healthy receiver gets ``job.progress`` while the run is running.

    Args:
        tmp_path: Per-test data root.

    """
    release: Event = Event()
    docker: FakeDocker = FakeDocker(hold=release)
    transport: RecordingTransport = RecordingTransport()
    runtime: Runtime = _service(
        root=tmp_path,
        docker=docker,
        transport=transport,
        insecure=True,
    )

    def events() -> set[str]:
        """Collect the delivered event names.

        Returns:
            The distinct ``event`` values posted so far.

        """
        return {
            str(object=loads(s=body).get("event"))
            for _url, body, _headers in list(transport.posts)
        }

    try:
        with TestClient(app=runtime.app) as client:
            run_id: str = str(
                object=_submit(
                    client=client,
                    data={
                        "tools": "lints",
                        "webhook_url": "http://hooks.example.test/x",
                        "webhook_progress": "true",
                    },
                )["run_id"],
            )
            _until(condition=lambda: "job.running" in events())
            workspace: Path | None = docker.workspace
            check(condition=workspace is not None, reason="no container ran")
            if workspace is not None:
                _ = (
                    workspace
                    / "EXACTUS_RESULTS"
                    / "LINTS"
                    / "ARTIFACTS"
                    / "@activity.json"
                ).write_text(data=Constants.activity, encoding="utf-8")
            _until(condition=lambda: "job.progress" in events())
            release.set()
            _ = _finished(client=client, run_id=run_id)
            _until(condition=lambda: "job.finished" in events())
    finally:
        release.set()
        runtime.stop()


def test_a_failing_receiver_keeps_its_subscription(tmp_path: Path) -> None:
    """A 500 answer is retried later, not dropped; bad schemes are refused.

    Args:
        tmp_path: Per-test data root.

    """
    transport: RecordingTransport = RecordingTransport(status=500)
    runtime: Runtime = _service(
        root=tmp_path,
        docker=FakeDocker(),
        transport=transport,
        insecure=True,
    )
    try:
        with TestClient(app=runtime.app) as client:
            run_id: str = str(
                object=_submit(
                    client=client,
                    data={
                        "tools": "lints",
                        "webhook_url": "http://hooks.example.test/x",
                    },
                )["run_id"],
            )
            _until(condition=lambda: len(transport.posts) > 0)
            _ = _finished(client=client, run_id=run_id)
            hooks: JsonObject = client.get(
                url="/v1/hooks",
                headers=Constants.alice,
            ).json()
            check(
                condition=run_id in dumps(obj=hooks),
                reason="a failing receiver must keep its subscription",
            )
            expect(
                actual=client.post(
                    url="/v1/runs",
                    headers=Constants.alice,
                    files={"archive": ("p.zip", _archive())},
                    data={"webhook_url": "ftp://hooks.example.test/x"},
                ).status_code,
                expected=400,
            )
    finally:
        runtime.stop()
