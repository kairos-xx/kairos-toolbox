# Copyright (c) 2026 Project contributors.
"""The environment routes and the runtime lifecycle, over a local backend.

``Runtime`` is built for real with the local ``LocalBackends`` double in
place of Docker, so authentication, tenancy, the job routes, artifact
downloads and the MCP tools are exercised through the actual ASGI app.
"""

from __future__ import annotations

from time import monotonic, sleep
from typing import TYPE_CHECKING, Final, cast, final

from fastapi.testclient import TestClient

from mcp.external.exactus.runtime import Runtime
from mcp.external.exactus.settings import ServiceSettings
from tests.mcp.external.exactus.test_environments import LocalBackends
from tests.tools.stationer.helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path

    from mcp_shipyard.hosting.models import JsonObject, JsonValue


@final
class Constants:
    """Fixed values of the API tests.

    Attributes:
        owner: Authorization header of the owning tenant.
        stranger: Authorization header of another tenant.
        anonymous: Headers of an unauthenticated caller.
        deadline: Longest wait for a background job, in seconds.
        ok: HTTP success status.
        denied: Statuses a refused request may return.

    """

    owner: Final[dict[str, str]] = {
        "Authorization": "Bearer alice-alice-alice-alice",
    }
    stranger: Final[dict[str, str]] = {
        "Authorization": "Bearer bobby-bobby-bobby-bobby",
    }
    anonymous: Final[dict[str, str]] = {}
    deadline: Final[float] = 20.0
    ok: Final[int] = 200
    denied: Final[frozenset[int]] = frozenset({400, 401, 403, 404, 422})


def _runtime(*, root: Path) -> Runtime:
    """Build a runtime whose sandboxes are local directories.

    Args:
        root: Data root.

    Returns:
        The runtime, not started.

    """
    settings: ServiceSettings = ServiceSettings(
        api_keys=(
            "alice|submit,read,cancel|alice-alice-alice-alice",
            "bob|submit,read|bobby-bobby-bobby-bobby",
        ),
        data_root=str(object=root),
    )
    return Runtime(settings=settings, backend_factory=LocalBackends())


def _call(
    *,
    client: TestClient,
    name: str,
    arguments: JsonObject,
    headers: dict[str, str] = Constants.owner,
) -> JsonObject:
    """Call one MCP tool.

    Args:
        client: The test client.
        name: Tool name.
        arguments: Tool arguments.
        headers: Authorization.

    Returns:
        The tool result object.

    """
    answer: JsonObject = client.post(
        url="/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
    ).json()
    return cast(typ="JsonObject", val=answer["result"])


def _data(*, result: JsonObject) -> JsonObject:
    """Return a successful tool's structured content.

    Args:
        result: A tool result.

    Returns:
        Its structured content.

    """
    expect(actual=result["isError"], expected=False)
    return cast(typ="JsonObject", val=result["structuredContent"])


def _wait(*, client: TestClient, env_id: str, job_id: str) -> JsonObject:
    """Poll a job until it has exited.

    Args:
        client: The test client.
        env_id: Environment identifier.
        job_id: Job identifier.

    Returns:
        The exit status document.

    Raises:
        AssertionError: When the job does not exit in time.

    """
    stop: float = monotonic() + Constants.deadline
    while monotonic() < stop:
        report: JsonObject = client.get(
            url=f"/v1/environments/{env_id}/jobs/{job_id}",
            headers=Constants.owner,
        ).json()
        if report.get("state") == "exited":
            return report
        sleep(0.05)
    msg: str = f"job {job_id} never exited"
    raise AssertionError(msg)


def test_environment_routes_run_a_job_end_to_end(tmp_path: Path) -> None:
    """Ensure, run, read results, download, refuse strangers, destroy.

    Args:
        tmp_path: Per-test data root.

    """
    runtime: Runtime = _runtime(root=tmp_path)
    try:
        with TestClient(app=runtime.app) as client:
            check(
                condition=client.put(
                    url="/v1/environments/claude/s1",
                    headers=Constants.anonymous,
                ).status_code
                in Constants.denied,
                reason="unauthenticated callers must be refused",
            )
            made: JsonObject = client.put(
                url="/v1/environments/claude/s1",
                headers=Constants.owner,
            ).json()
            env_id: str = str(object=made["id"])
            again: JsonObject = client.put(
                url="/v1/environments/claude/s1",
                headers=Constants.owner,
            ).json()
            expect(actual=again["id"], expected=env_id)
            check(
                condition=client.get(
                    url=f"/v1/environments/{env_id}",
                    headers=Constants.stranger,
                ).status_code
                in Constants.denied,
                reason="another tenant must not see the environment",
            )
            script: str = (
                'cd "$DISTRICT_ARTIFACTS" && echo \'{"answer": 42}\''
                " > result.json && mkdir sub && echo hello > sub/out.txt"
                " && ln -s /etc/passwd evil && echo done"
            )
            expect(
                actual=client.post(
                    url=f"/v1/environments/{env_id}/jobs",
                    headers=Constants.owner,
                    json={"argv": ["sh", "-c", script], "job_id": "j1"},
                ).status_code,
                expected=Constants.ok,
            )
            _ = _wait(client=client, env_id=env_id, job_id="j1")
            base: str = f"/v1/environments/{env_id}/jobs/j1"
            log: JsonObject = client.get(
                url=f"{base}/log",
                headers=Constants.owner,
            ).json()
            check(
                condition="done" in str(object=log["text"]),
                reason=f"log is missing output: {log}",
            )
            result: JsonObject = client.get(
                url=f"{base}/result",
                headers=Constants.owner,
            ).json()
            expect(actual=result["result"], expected={"answer": 42})
            listing: JsonObject = client.get(
                url=f"{base}/artifacts",
                headers=Constants.owner,
            ).json()
            entries: list[JsonValue] = cast(
                typ="list[JsonValue]",
                val=listing["artifacts"],
            )
            paths: list[str] = [
                str(object=entry["path"])
                for entry in entries
                if isinstance(entry, dict)
            ]
            expect(actual=paths, expected=["result.json", "sub/out.txt"])
            expect(
                actual=client.get(
                    url=f"{base}/artifacts/sub/out.txt",
                    headers=Constants.owner,
                ).text,
                expected="hello\n",
            )
            for hostile in ("evil", "missing", "..%2f..%2fargv.json"):
                check(
                    condition=client.get(
                        url=f"{base}/artifacts/{hostile}",
                        headers=Constants.owner,
                    ).status_code
                    in Constants.denied,
                    reason=f"hostile artifact path served: {hostile}",
                )
            called: str = client.post(
                url="/mcp",
                headers=Constants.owner,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {
                        "name": "job_artifacts",
                        "arguments": {"env_id": env_id, "job_id": "j1"},
                    },
                },
            ).text
            check(
                condition="out.txt" in called,
                reason=f"the MCP tool must list artifacts: {called}",
            )
            expect(
                actual=client.delete(
                    url=f"/v1/environments/{env_id}",
                    headers=Constants.owner,
                ).status_code,
                expected=Constants.ok,
            )
    finally:
        runtime.stop()


def test_a_runtime_that_never_started_stops_cleanly(tmp_path: Path) -> None:
    """Stopping twice, without ever starting, must not raise.

    Args:
        tmp_path: Per-test data root.

    """
    runtime: Runtime = _runtime(root=tmp_path)
    runtime.stop()
    runtime.stop()


def test_mcp_environment_and_job_tools(tmp_path: Path) -> None:
    """Every environment and job tool works, and bad calls are errors.

    Args:
        tmp_path: Per-test data root.

    """
    runtime: Runtime = _runtime(root=tmp_path)
    try:
        with TestClient(app=runtime.app) as client:
            env: JsonObject = _data(
                result=_call(
                    client=client,
                    name="environment_ensure",
                    arguments={"agent": "claude", "session": "m"},
                ),
            )
            env_id: str = str(object=env["id"])
            listed: JsonObject = _data(
                result=_call(
                    client=client,
                    name="environment_list",
                    arguments={},
                ),
            )
            expect(
                actual=len(
                    cast(typ="list[JsonValue]", val=listed["environments"]),
                ),
                expected=1,
            )
            expect(
                actual=_data(
                    result=_call(
                        client=client,
                        name="environment_get",
                        arguments={"env_id": env_id},
                    ),
                )["id"],
                expected=env_id,
            )
            policy: JsonObject = _data(
                result=_call(
                    client=client,
                    name="environment_set_policy",
                    arguments={"env_id": env_id, "memory_mb": 256},
                ),
            )
            expect(actual=policy["id"], expected=env_id)
            started: JsonObject = _data(
                result=_call(
                    client=client,
                    name="job_start",
                    arguments={
                        "env_id": env_id,
                        "argv": [
                            "sh",
                            "-c",
                            "echo hi; echo '{\"ok\": true}' > "
                            '"$DISTRICT_ARTIFACTS/result.json"',
                        ],
                        "job_id": "m1",
                        "timeout": 30,
                        "cwd": "",
                    },
                ),
            )
            expect(actual=started["id"], expected="m1")
            ids: JsonObject = {"env_id": env_id, "job_id": "m1"}
            _until_exited(client=client, ids=ids)
            log: JsonObject = _data(
                result=_call(
                    client=client,
                    name="job_log",
                    arguments={**ids, "offset": 0},
                ),
            )
            check(
                condition="hi" in str(object=log["text"]),
                reason="log empty",
            )
            result: JsonObject = _data(
                result=_call(client=client, name="job_result", arguments=ids),
            )
            expect(actual=result["result"], expected={"ok": True})
            files: JsonObject = _data(
                result=_call(
                    client=client,
                    name="job_artifacts",
                    arguments=ids,
                ),
            )
            expect(
                actual=[
                    entry["path"]
                    for entry in cast(
                        typ="list[JsonObject]",
                        val=files["artifacts"],
                    )
                ],
                expected=["result.json"],
            )
            stopped: JsonObject = _data(
                result=_call(client=client, name="job_stop", arguments=ids),
            )
            expect(actual=stopped["killed"], expected=False)
            cases: tuple[tuple[str, JsonObject], ...] = (
                ("environment_get", {}),
                ("environment_get", {"env_id": "env-missing"}),
                ("job_start", {"env_id": env_id}),
                ("job_start", {"env_id": env_id, "argv": []}),
                ("job_status", {"env_id": env_id, "job_id": "../x"}),
                ("job_log", {"env_id": env_id}),
            )
            for name, arguments in cases:
                expect(
                    actual=_call(
                        client=client,
                        name=name,
                        arguments=arguments,
                    )["isError"],
                    expected=True,
                )
            denied: JsonObject = _call(
                client=client,
                name="environment_get",
                arguments={"env_id": env_id},
                headers=Constants.stranger,
            )
            expect(actual=denied["isError"], expected=True)
            gone: JsonObject = _data(
                result=_call(
                    client=client,
                    name="environment_destroy",
                    arguments={"env_id": env_id},
                ),
            )
            expect(actual=gone["destroyed"], expected=env_id)
    finally:
        runtime.stop()


def _until_exited(*, client: TestClient, ids: JsonObject) -> None:
    """Wait for an MCP-started job to exit.

    Args:
        client: The test client.
        ids: ``env_id`` and ``job_id`` arguments.

    Raises:
        AssertionError: When the job does not exit in time.

    """
    stop: float = monotonic() + Constants.deadline
    while monotonic() < stop:
        status: JsonObject = cast(
            typ="JsonObject",
            val=_call(client=client, name="job_status", arguments=ids)[
                "structuredContent"
            ],
        )
        if status.get("state") == "exited":
            return
        sleep(0.05)
    msg: str = "the job never exited"
    raise AssertionError(msg)
