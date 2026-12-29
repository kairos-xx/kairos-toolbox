"""Tests for the typed job client."""

from __future__ import annotations

from json import dumps, loads
from typing import TYPE_CHECKING, Final, final

import pytest

from tools.conjure.job_client import (
    ClientError,
    HttpTransport,
    JobClient,
    JobView,
    LogPage,
    Reply,
)

from .helpers import expect

if TYPE_CHECKING:
    from tools.conjure.job_json import JsonValue


class Recorder:
    """Transport double that returns a prepared reply."""

    def __init__(
        self,
        *,
        status: int = 200,
        body: JsonValue | bytes = None,
    ) -> None:
        """Prepare the reply.

        Args:
            status: Status to return.
            body: JSON-serializable body, or raw bytes.

        """
        raw: bytes = (
            body if isinstance(body, bytes) else dumps(obj=body).encode()
        )
        self.reply: Reply = Reply(status=status, body=raw)
        self.seen: list[tuple[str, str, dict[str, str], bytes | None]] = []

    def send(
        self,
        *,
        method: str,
        path: str,
        headers: dict[str, str],
        body: bytes | None,
    ) -> Reply:
        """Record the request.

        Args:
            method: HTTP method.
            path: Request path.
            headers: Request headers.
            body: Request body.

        Returns:
            The prepared reply.

        """
        self.seen.append((method, path, headers, body))
        return self.reply


@final
class Constants:
    """Group module-level constants.

    Attributes:
        job: Grouped module constant.

    """

    job: Final[dict[str, JsonValue]] = {
        "id": "j1",
        "status": "queued",
        "exit_code": None,
    }


def test_submit_sends_authenticated_json() -> None:
    """The request carries the bearer token, key and body."""
    transport: Recorder = Recorder(body=Constants.job)
    view: JobView = JobClient(transport=transport, api_key="k").submit(
        image="img@sha256:x",
        command=["run"],
        priority=3,
        idempotency_key="once",
    )
    expect(
        actual=view,
        expected=JobView(id="j1", status="queued", exit_code=None),
    )
    method, path, headers, body = transport.seen[0]
    expect(actual=(method, path), expected=("POST", "/jobs"))
    expect(actual=headers["Authorization"], expected="Bearer k")
    expect(actual=headers["Idempotency-Key"], expected="once")
    expect(
        actual=loads(s=body or b""),
        expected={"image": "img@sha256:x", "command": ["run"], "priority": 3},
    )


def test_get_cancel_and_logs() -> None:
    """Other operations hit the expected paths and decode replies."""
    client: JobClient = JobClient(
        transport=Recorder(body=Constants.job),
        api_key="k",
    )
    expect(actual=client.get(job_id="j1").id, expected="j1")
    expect(actual=client.cancel(job_id="j1").status, expected="queued")
    pages: LogPage = JobClient(
        transport=Recorder(body={"lines": [[1, "a"], [2, "b"]], "cursor": 2}),
        api_key="k",
    ).logs(job_id="j/1", after=0)
    expect(
        actual=pages,
        expected=LogPage(lines=((1, "a"), (2, "b")), cursor=2),
    )


def test_job_ids_are_url_quoted() -> None:
    """A hostile id cannot add path segments."""
    transport: Recorder = Recorder(body=Constants.job)
    _ = JobClient(transport=transport, api_key="k").get(job_id="../admin")
    expect(actual=transport.seen[0][1], expected="/jobs/..%2Fadmin")


@pytest.mark.parametrize(
    argnames=("status", "body"),
    argvalues=[
        (500, {}),
        (200, b"not json"),
        (200, [1, 2]),
        (200, {"id": 1, "status": "x"}),
        (200, {"id": "a", "status": "x", "exit_code": "no"}),
    ],
)
def test_bad_responses_raise(status: int, body: JsonValue | bytes) -> None:
    """Errors and malformed bodies surface as ClientError.

    Args:
        status: Reply status.
        body: Reply body.

    """
    client: JobClient = JobClient(
        transport=Recorder(status=status, body=body),
        api_key="k",
    )
    with pytest.raises(expected_exception=ClientError):
        _ = client.get(job_id="j")


def test_bad_log_shapes_raise() -> None:
    """A log reply without lines and cursor is rejected."""
    client: JobClient = JobClient(
        transport=Recorder(body={"lines": "x"}),
        api_key="k",
    )
    with pytest.raises(expected_exception=ClientError, match="log"):
        _ = client.logs(job_id="j")


def test_default_transport_only_speaks_http() -> None:
    """File and other schemes are refused at construction."""
    with pytest.raises(expected_exception=ClientError, match="http"):
        _ = HttpTransport(base_url="file:///etc/passwd")
    _ = HttpTransport(base_url="https://jobs.example/")
