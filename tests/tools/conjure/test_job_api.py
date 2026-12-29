"""Tests for the job HTTP interface."""

from __future__ import annotations

from http.client import HTTPConnection
from json import dumps, loads
from threading import Thread
from typing import TYPE_CHECKING, Final, final

import pytest

from tools.conjure.job_api import ApiResponse, JobApi, serve
from tools.conjure.job_client import (
    ClientError,
    HttpTransport,
    JobClient,
    JobView,
)
from tools.conjure.job_security import Credentials
from tools.conjure.job_store import Capacity, SqlJobStore, open_sqlite_store

from .helpers import expect

if TYPE_CHECKING:
    from http.client import HTTPResponse
    from http.server import ThreadingHTTPServer

    from tools.conjure.job_json import JsonValue
    from tools.conjure.job_store import JobRecord


@final
class Constants:
    """Group module-level constants.

    Attributes:
        need: Grouped module constant.
        image: Grouped module constant.
        admin: Grouped module constant.
        alice: Grouped module constant.
        bob: Grouped module constant.
        missing: Grouped module constant.

    """

    need: Final[Capacity] = Capacity(cpus=1.0, memory_mb=256, arch="arm64")
    image: Final[str] = "python@sha256:" + "a" * 64
    admin: Final[str] = "admin-key-0123456789"
    alice: Final[str] = "alice-key-0123456789"
    bob: Final[str] = "bob-key-012345678901"
    missing: Final[str] = "0" * 32


@pytest.fixture
def store() -> SqlJobStore:
    """Provide an in-memory queue.

    Returns:
        The queue.

    """
    return open_sqlite_store(database=":memory:", clock=lambda: 0.0)


@pytest.fixture
def api(store: SqlJobStore) -> JobApi:
    """Provide the API with an administrator and two tenants.

    Args:
        store: Queue.

    Returns:
        The handler.

    """
    return JobApi(
        store=store,
        credentials=Credentials(
            api_key=Constants.admin,
            credentials=(
                f"alice|submit,read,cancel|{Constants.alice}",
                f"bob|read|{Constants.bob}",
            ),
        ),
        need=Constants.need,
    )


def _call(
    api: JobApi,
    target: str,
    *,
    method: str = "GET",
    key: str | None = Constants.alice,
    body: JsonValue = None,
) -> tuple[int, JsonValue]:
    """Call the handler and decode the response.

    Args:
        api: Handler.
        target: Path and query.
        method: HTTP method.
        key: Bearer token, or none.
        body: JSON body.

    Returns:
        Status and decoded body.

    """
    merged: dict[str, str] = {"authorization": f"Bearer {key}"} if key else {}
    reply: ApiResponse = api.handle(
        method=method,
        target=target,
        headers=merged,
        body=b"" if body is None else dumps(obj=body).encode(),
    )
    text: str = reply.body.decode()
    return (
        reply.status,
        text if reply.content_type.startswith("text") else loads(s=text),
    )


def _submit(api: JobApi, **extra: JsonValue) -> str:
    """Submit a valid job as alice.

    Args:
        api: Handler.
        **extra: Additional body fields.

    Returns:
        The new job id.

    Raises:
        TypeError: When the reply is not a job description.

    """
    status, data = _call(
        api=api,
        target="/jobs",
        method="POST",
        body={"image": Constants.image, "command": ["x"], **extra},
    )
    expect(actual=status, expected=201)
    if not isinstance(data, dict) or not isinstance(data["id"], str):
        msg: str = "unexpected submit response"
        raise TypeError(msg)
    return data["id"]


def test_requests_without_valid_credentials_are_refused(api: JobApi) -> None:
    """A missing or unknown token yields 401.

    Args:
        api: Handler.

    """
    expect(actual=_call(api=api, target="/jobs", key=None)[0], expected=401)
    expect(
        actual=_call(api=api, target="/jobs", key="nope-nope-nope-0")[0],
        expected=401,
    )


def test_oversized_bodies_are_refused(api: JobApi) -> None:
    """A body above the limit yields 413.

    Args:
        api: Handler.

    """
    reply: ApiResponse = api.handle(
        method="POST",
        target="/jobs",
        headers={"authorization": f"Bearer {Constants.alice}"},
        body=b"x" * 1048577,
    )
    expect(actual=reply.status, expected=413)


def test_submission_creates_a_queued_job(api: JobApi) -> None:
    """A valid submission is stored and described.

    Args:
        api: Handler.

    """
    job_id: str = _submit(api=api)
    status, data = _call(api=api, target=f"/jobs/{job_id}")
    expect(actual=status, expected=200)
    expect(
        actual=data,
        expected={"id": job_id, "status": "queued", "exit_code": None},
    )


def test_submitters_need_the_submit_scope(api: JobApi) -> None:
    """A read-only tenant cannot submit.

    Args:
        api: Handler.

    """
    status, _ = _call(
        api=api,
        target="/jobs",
        method="POST",
        key=Constants.bob,
        body={"image": Constants.image, "command": ["x"]},
    )
    expect(actual=status, expected=403)


@pytest.mark.parametrize(
    argnames="body",
    argvalues=[
        [],
        {"command": ["x"]},
        {"image": Constants.image},
        {"image": Constants.image, "command": "x"},
        {"image": Constants.image, "command": [1]},
        {"image": Constants.image, "command": ["x"] * 257},
        {"image": Constants.image, "command": ["x"], "priority": True},
        {"image": Constants.image, "command": ["x"], "priority": 101},
        {"image": "python:3", "command": ["x"]},
    ],
)
def test_invalid_submissions_are_rejected(
    api: JobApi,
    body: JsonValue,
) -> None:
    """Malformed or unpinned requests yield 400.

    Args:
        api: Handler.
        body: Candidate request body.

    """
    status, _ = _call(api=api, target="/jobs", method="POST", body=body)
    expect(actual=status, expected=400)


def test_unparseable_json_is_rejected(api: JobApi) -> None:
    """A body that is not JSON yields 400.

    Args:
        api: Handler.

    """
    reply: ApiResponse = api.handle(
        method="POST",
        target="/jobs",
        headers={"authorization": f"Bearer {Constants.alice}"},
        body=b"{",
    )
    expect(actual=reply.status, expected=400)


def test_idempotency_key_returns_the_same_job(api: JobApi) -> None:
    """Retrying with the same key does not create a second job.

    Args:
        api: Handler.

    """
    ids: list[str] = []
    for _ in range(2):
        reply: ApiResponse = api.handle(
            method="POST",
            target="/jobs",
            headers={
                "authorization": f"Bearer {Constants.alice}",
                "idempotency-key": "k1",
            },
            body=dumps(
                obj={"image": Constants.image, "command": ["x"]},
            ).encode(),
        )
        ids.append(str(object=loads(s=reply.body)["id"]))
    expect(actual=ids[0], expected=ids[1])


def test_other_tenants_jobs_look_missing(api: JobApi) -> None:
    """Bob, who owns nothing, cannot see alice's job; the admin can.

    Args:
        api: Handler.

    """
    job_id: str = _submit(api=api)
    expect(
        actual=_call(api=api, target=f"/jobs/{job_id}", key=Constants.bob)[0],
        expected=404,
    )
    expect(
        actual=_call(api=api, target=f"/jobs/{job_id}", key=Constants.admin)[
            0
        ],
        expected=200,
    )


def test_unknown_routes_and_jobs_are_not_found(api: JobApi) -> None:
    """Unmatched paths and absent jobs yield 404.

    Args:
        api: Handler.

    """
    expect(actual=_call(api=api, target="/nope")[0], expected=404)
    expect(
        actual=_call(api=api, target=f"/jobs/{Constants.missing}")[0],
        expected=404,
    )


def test_cancel_stops_a_job(api: JobApi) -> None:
    """Cancelling a queued job reports the new status.

    Args:
        api: Handler.

    """
    job_id: str = _submit(api=api)
    status, data = _call(
        api=api,
        target=f"/jobs/{job_id}/cancel",
        method="POST",
    )
    expect(actual=status, expected=200)
    expect(
        actual=data,
        expected={"id": job_id, "status": "cancelled", "exit_code": None},
    )


def test_wrong_methods_are_refused(api: JobApi) -> None:
    """A GET on cancel yields 405.

    Args:
        api: Handler.

    """
    job_id: str = _submit(api=api)
    expect(
        actual=_call(api=api, target=f"/jobs/{job_id}/cancel")[0],
        expected=405,
    )


def test_logs_are_paged_by_cursor(api: JobApi, store: SqlJobStore) -> None:
    """Lines come back with a cursor and honour the limit.

    Args:
        api: Handler.
        store: Queue.

    Raises:
        AssertionError: When the job cannot be leased.

    """
    job_id: str = _submit(api=api)
    leased: JobRecord | None = store.lease(
        worker="w",
        capacity=Constants.need,
        ttl=60,
    )
    if leased is None:
        msg: str = "job was not leased"
        raise AssertionError(msg)
    for text in ("a", "b", "c"):
        _ = store.append_log(
            job_id=job_id,
            worker="w",
            fence=leased.fence,
            text=text,
        )
    status, data = _call(
        api=api,
        target=f"/jobs/{job_id}/logs?after=1&limit=1",
    )
    expect(actual=status, expected=200)
    expect(actual=data, expected={"lines": [[2, "b"]], "cursor": 2})
    expect(
        actual=_call(api=api, target=f"/jobs/{job_id}/logs?after=x")[0],
        expected=400,
    )


def test_metrics_are_for_administrators(api: JobApi) -> None:
    """Only the administrator reads Prometheus metrics.

    Args:
        api: Handler.

    """
    _ = _submit(api=api)
    expect(
        actual=_call(api=api, target="/metrics", key=Constants.alice)[0],
        expected=403,
    )
    status, text = _call(api=api, target="/metrics", key=Constants.admin)
    expect(actual=status, expected=200)
    expect(
        actual=isinstance(text, str) and 'status="queued"} 1' in text,
        expected=True,
    )


def test_the_http_server_serves_the_handler(api: JobApi) -> None:
    """A real socket round trip reaches the handler and returns JSON.

    Args:
        api: Handler.

    """
    server: ThreadingHTTPServer = serve(api=api, host="127.0.0.1", port=0)
    thread: Thread = Thread(target=server.serve_forever)
    thread.start()
    try:
        connection: HTTPConnection = HTTPConnection(
            host="127.0.0.1",
            port=server.server_port,
            timeout=5,
        )
        connection.request(
            method="POST",
            url="/jobs",
            body=dumps(obj={"image": Constants.image, "command": ["x"]}),
            headers={"Authorization": f"Bearer {Constants.alice}"},
        )
        response: HTTPResponse = connection.getresponse()
        expect(actual=response.status, expected=201)
        connection.close()
        connection = HTTPConnection(
            host="127.0.0.1",
            port=server.server_port,
            timeout=5,
        )
        connection.request(method="GET", url="/jobs/" + Constants.missing)
        expect(actual=connection.getresponse().status, expected=401)
        connection.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_the_typed_client_talks_to_the_server(api: JobApi) -> None:
    """The real client and server agree on every route.

    Args:
        api: Handler.

    """
    server: ThreadingHTTPServer = serve(api=api, host="127.0.0.1", port=0)
    thread: Thread = Thread(target=server.serve_forever)
    thread.start()
    try:
        base: str = f"http://127.0.0.1:{server.server_port}"
        client: JobClient = JobClient(
            transport=HttpTransport(base_url=base),
            api_key=Constants.alice,
        )
        view: JobView = client.submit(
            image=Constants.image,
            command=["run"],
            idempotency_key="e2e",
        )
        expect(actual=client.get(job_id=view.id).status, expected="queued")
        expect(
            actual=client.cancel(job_id=view.id).status,
            expected="cancelled",
        )
        expect(actual=client.logs(job_id=view.id).lines, expected=())
        with pytest.raises(expected_exception=ClientError, match="404"):
            _ = client.get(job_id=Constants.missing)
        denied: JobClient = JobClient(
            transport=HttpTransport(base_url=base),
            api_key="wrong-key-0123456789",
        )
        with pytest.raises(expected_exception=ClientError, match="401"):
            _ = denied.get(job_id=view.id)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
