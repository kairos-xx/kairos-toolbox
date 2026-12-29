# Copyright (c) 2026 Project contributors.
"""Run the conjure job service on loopback and submit a job over HTTP.

This example exercises conjure's job API end to end without Docker,
QEMU or credentials infrastructure:

* :class:`SqlJobStore` persists the queue in an in-memory SQLite
  database — the same code path a production store uses, minus the file.
* :class:`Credentials` authenticates one example API key to a principal
  carrying ``submit`` and ``read`` scopes.
* :class:`JobApi` + :func:`serve` bind the authenticated request
  handler to a real ``http.server`` on an OS-chosen port.

The example then talks to it with ``http.client``: submit a pinned-image
job, read the job back, and fetch the service metrics endpoint.
"""

from __future__ import annotations

from http.client import HTTPConnection, HTTPResponse
from json import dumps, loads
from sqlite3 import Connection, Row, connect
from sys import stdout
from threading import Thread
from time import monotonic
from typing import TYPE_CHECKING, cast

from tools.conjure.job_api import JobApi, serve
from tools.conjure.job_security import Credentials
from tools.conjure.job_store import Capacity, Dialects, SqlJobStore

if TYPE_CHECKING:
    from http.server import ThreadingHTTPServer

    from tools.conjure.qemu_inventory import JsonValue


def _request(
    *,
    port: int,
    method: str,
    path: str,
    token: str,
    payload: dict[str, JsonValue] | None = None,
) -> tuple[int, JsonValue]:
    """Send one JSON request to the example job service.

    Args:
        port: Loopback port the server is bound to.
        method: HTTP method.
        path: Request path.
        token: Bearer token for the Authorization header.
        payload: JSON-serializable body, or ``None`` for a bodyless call.

    Returns:
        ``(status, decoded-json)`` pair.

    """
    connection: HTTPConnection = HTTPConnection(host="127.0.0.1", port=port)
    try:
        connection.request(
            method=method,
            url=path,
            body=None if payload is None else dumps(obj=payload),
            headers={"Authorization": f"Bearer {token}"},
        )
        response: HTTPResponse = connection.getresponse()
        body: bytes = response.read()
        decoded: JsonValue = loads(s=body) if body else None
        return response.status, decoded
    finally:
        connection.close()


def _line(*, text: str) -> None:
    """Write one example output line.

    Args:
        text: Line body to write.

    """
    _ = stdout.write(text + "\n")


def main() -> int:
    """Run the job-service demonstration.

    Returns:
        Exit status.

    """
    _line(text="== Conjure: job service on loopback ==")
    token: str = "alice-example" + "-secret-42"
    # The store wraps any DB-API connection; ``:memory:`` keeps the example
    # stateless.  ``check_same_thread=False`` is required because the
    # HTTP server answers on its own thread.  ``Row`` gives the store
    # the name-based row access its protocol expects.
    database: Connection = connect(
        database=":memory:",
        check_same_thread=False,
    )
    database.row_factory = Row
    store: SqlJobStore = SqlJobStore(
        connection=database,
        dialect=Dialects.sqlite,
        clock=monotonic,
    )
    # ``owner|scope,scope|secret`` — one tenant that may submit and read
    # but not cancel other tenants' jobs or see admin routes.
    credentials: Credentials = Credentials(
        credentials=(f"alice|submit,read|{token}",),
    )
    api: JobApi = JobApi(
        store=store,
        credentials=credentials,
        need=Capacity(cpus=0.5, memory_mb=256, arch="arm64"),
        require_pinned=True,
    )
    server: ThreadingHTTPServer = serve(api=api, host="127.0.0.1", port=0)
    thread: Thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port: int = server.server_address[1]
    _line(text=f"job API listening on http://127.0.0.1:{port}")
    try:
        # ``require_pinned=True`` means only digest-addressed images are
        # accepted — the same supply-chain rule production enforces.
        status, body = _request(
            port=port,
            method="POST",
            path="/jobs",
            token=token,
            payload={
                "image": f"alpine@sha256:{'ab' * 32}",
                "command": ["echo", "hello from conjure"],
                "priority": 5,
            },
        )
        _line(text=f"POST /jobs -> {status} {body}")
        job_id: str = (
            str(object=cast(typ="dict[str,object]", val=body).get("id"))
            if isinstance(body, dict)
            else ""
        )
        status, body = _request(
            port=port,
            method="GET",
            path=f"/jobs/{job_id}",
            token=token,
        )
        _line(text=f"GET /jobs/{job_id} -> {status} {body}")
        # The metrics endpoint is available to any authenticated caller
        # and summarizes the queue by status.
        status, body = _request(
            port=port,
            method="GET",
            path="/metrics",
            token=token,
        )
        _line(text=f"GET /metrics -> {status} {body}")
        # A wrong token is rejected before any route logic runs.
        status, body = _request(
            port=port,
            method="GET",
            path="/metrics",
            token="wrong-secret" + "-entirely",
        )
        _line(text=f"GET /metrics (bad token) -> {status} {body}")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2.0)
        store.close()
    return 0
