# Copyright (c) 2026 Project contributors.
"""WebSocket surfaces: per-run progress and the global monitor feed.

Both endpoints authenticate before ``accept()`` — a bearer token in the
``Authorization`` header or a ``?token=`` query parameter — then poll
the durable stores and push only what changed: new log lines, new
``@activity.json`` revisions, status transitions, access rows and
telemetry samples. The run socket also accepts a small client-action
vocabulary (``list_reports``, ``read_report``, ``progress``, ``cancel``).
"""

from __future__ import annotations

from asyncio import Queue, QueueFull, create_task, sleep
from dataclasses import dataclass
from json import JSONDecodeError, loads
from typing import TYPE_CHECKING, Final, final

from starlette.websockets import WebSocketDisconnect

from mcp_shipyard.hosting.errors import ServiceError
from mcp_shipyard.hosting.models import (
    AccessEvent,
    JsonObject,
    JsonValue,
    json_array,
)

if TYPE_CHECKING:
    from asyncio import Task

    from starlette.datastructures import Address
    from starlette.websockets import WebSocket

    from mcp_shipyard.hosting.application import Progress as RunActivity
    from mcp_shipyard.hosting.context import ApiContext
    from mcp_shipyard.hosting.service import RunService
    from tools.conjure.job_security import Principal
    from tools.conjure.job_store import JobRecord


@final
class Constants:
    """Fixed values of the WebSocket surface.

    Attributes:
        unauthorized: Close code sent to unauthenticated sockets.
        forbidden: Close code sent to under-scoped sockets.
        log_page: Log lines replayed per poll.
        queue_size: Client actions buffered per socket.
        bearer_prefix: Authorization scheme prefix.
        terminal: Queue statuses a run never leaves again.

    """

    unauthorized: Final[int] = 4401
    forbidden: Final[int] = 4403
    log_page: Final[int] = 100
    queue_size: Final[int] = 16
    bearer_prefix: Final[str] = "Bearer "
    terminal: Final[frozenset[str]] = frozenset(
        {"succeeded", "failed", "cancelled"},
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class RunFeed:
    """What one run socket follows.

    Attributes:
        job_id: Run being followed.
        actions: Buffered client actions.
        after: First log cursor to replay.

    """

    job_id: str
    actions: Queue[JsonObject]
    after: int


async def run_websocket(
    *,
    websocket: WebSocket,
    run_id: str,
    context: ApiContext,
) -> None:
    """Serve one run's live progress socket.

    The receiver task is owned by this call: it is cancelled and the
    close is recorded on every exit path.

    Args:
        websocket: Incoming socket.
        run_id: Run to follow.
        context: Shared service collaborators.

    """
    principal: Principal | None = _principal_of(
        websocket=websocket,
        context=context,
    )
    if principal is None:
        await websocket.close(code=Constants.unauthorized)
        return
    try:
        job: JobRecord = context.service.job(
            principal=principal,
            run_id=run_id,
            scope="read",
        )
    except ServiceError:
        await websocket.close(code=Constants.forbidden)
        return
    await websocket.accept()
    _record(
        context=context,
        principal=principal,
        action="run.open",
        run_id=run_id,
        websocket=websocket,
    )
    actions: Queue[JsonObject] = Queue(maxsize=Constants.queue_size)
    receiver: Task[None] = create_task(
        coro=_receive(websocket=websocket, actions=actions),
    )
    try:
        await _run_loop(
            websocket=websocket,
            principal=principal,
            context=context,
            feed=RunFeed(
                job_id=job.id,
                actions=actions,
                after=_after(websocket=websocket),
            ),
        )
    except (WebSocketDisconnect, ServiceError, RuntimeError):
        pass
    finally:
        _ = receiver.cancel()
        _record(
            context=context,
            principal=principal,
            action="run.close",
            run_id=run_id,
            websocket=websocket,
        )


async def monitor_websocket(
    *,
    websocket: WebSocket,
    context: ApiContext,
) -> None:
    """Serve the global monitor feed: accesses, telemetry, live runs.

    Args:
        websocket: Incoming socket.
        context: Shared service collaborators.

    """
    principal: Principal | None = _principal_of(
        websocket=websocket,
        context=context,
    )
    if principal is None:
        await websocket.close(code=Constants.unauthorized)
        return
    if not principal.permits(scope="admin"):
        await websocket.close(code=Constants.forbidden)
        return
    await websocket.accept()
    _record(
        context=context,
        principal=principal,
        action="monitor.open",
        run_id=None,
        websocket=websocket,
    )
    try:
        await _monitor_loop(websocket=websocket, context=context)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        _record(
            context=context,
            principal=principal,
            action="monitor.close",
            run_id=None,
            websocket=websocket,
        )


async def _monitor_loop(*, websocket: WebSocket, context: ApiContext) -> None:
    """Push new access rows, telemetry samples and live-run changes.

    Args:
        websocket: Accepted socket.
        context: Shared service collaborators.

    """
    access_cursor: int = _after(websocket=websocket)
    telemetry_cursor: int = 0
    last_runs: str = ""
    while True:
        rows, access_cursor = context.monitor.accesses(
            after=access_cursor,
            limit=Constants.log_page,
        )
        for row in rows:
            await websocket.send_json(data={"type": "access", "row": row})
        samples, telemetry_cursor = context.monitor.telemetry(
            after=telemetry_cursor,
            limit=Constants.log_page,
        )
        for sample in samples:
            await websocket.send_json(
                data={"type": "telemetry", "row": sample},
            )
        snapshot: JsonObject = context.active_runs()
        marker: str = str(object=sorted(snapshot.items()))
        if marker != last_runs:
            last_runs = marker
            await websocket.send_json(data={"type": "runs", "rows": snapshot})
        await sleep(delay=context.settings.ws_poll_seconds)


async def _run_loop(
    *,
    websocket: WebSocket,
    principal: Principal,
    context: ApiContext,
    feed: RunFeed,
) -> None:
    """Push log, activity and status deltas until the run ends.

    Args:
        websocket: Accepted socket.
        principal: Authenticated tenant.
        context: Shared service collaborators.
        feed: The run being followed.

    """
    service: RunService = context.service
    cursor: int = feed.after
    last_signature: str = ""
    last_status: str = ""
    while True:
        while not feed.actions.empty():
            await _dispatch_action(
                websocket=websocket,
                principal=principal,
                service=service,
                job_id=feed.job_id,
                action=feed.actions.get_nowait(),
            )
        job: JobRecord = service.job(
            principal=principal,
            run_id=feed.job_id,
            scope="read",
        )
        cursor = await _push_logs(
            websocket=websocket,
            service=service,
            job=job,
            cursor=cursor,
        )
        activity: RunActivity = service.activity(job=job)
        if activity.signature != last_signature:
            last_signature = activity.signature
            await websocket.send_json(
                data={"type": "activity", "activity": activity.payload()},
            )
        if job.status != last_status:
            last_status = job.status
            await websocket.send_json(
                data={"type": "status", "status": job.status},
            )
        if job.status in Constants.terminal:
            await _finish(websocket=websocket, service=service, job=job)
            return
        await sleep(delay=context.settings.ws_poll_seconds)


async def _push_logs(
    *,
    websocket: WebSocket,
    service: RunService,
    job: JobRecord,
    cursor: int,
) -> int:
    """Send the log lines after a cursor.

    Args:
        websocket: Accepted socket.
        service: Run orchestration.
        job: Followed run.
        cursor: Last sequence number already sent.

    Returns:
        The cursor to continue from.

    """
    page: JsonObject = service.logs(
        job=job,
        after=cursor,
        limit=Constants.log_page,
    )
    lines: JsonValue = page["lines"]
    if isinstance(lines, list):
        for line in lines:
            if isinstance(line, dict):
                await websocket.send_json(data={"type": "log", **line})
    following: JsonValue = page["cursor"]
    if isinstance(following, int) and not isinstance(following, bool):
        return following
    return cursor


async def _finish(
    *,
    websocket: WebSocket,
    service: RunService,
    job: JobRecord,
) -> None:
    """Announce a finished run and close the socket.

    Args:
        websocket: Accepted socket.
        service: Run orchestration.
        job: The finished run.

    """
    await websocket.send_json(
        data={
            "type": "finished",
            "status": job.status,
            "exit_code": job.exit_code,
        },
    )
    await websocket.send_json(
        data={
            "type": "reports",
            "files": json_array(items=service.reports(job=job)),
        },
    )
    await websocket.close()


async def _dispatch_action(
    *,
    websocket: WebSocket,
    principal: Principal,
    service: RunService,
    job_id: str,
    action: JsonObject,
) -> None:
    """Handle one client action message.

    Args:
        websocket: Accepted socket.
        principal: Authenticated tenant.
        service: Run orchestration.
        job_id: Run being followed.
        action: Decoded client message.

    """
    kind: JsonValue = action.get("action")
    try:
        reply: JsonObject = _answer(
            kind=kind,
            principal=principal,
            service=service,
            job_id=job_id,
            action=action,
        )
    except ServiceError as error:
        reply = {"type": "error", "message": str(object=error)}
    await websocket.send_json(data=reply)


def _answer(
    *,
    kind: JsonValue,
    principal: Principal,
    service: RunService,
    job_id: str,
    action: JsonObject,
) -> JsonObject:
    """Compute the reply to one client action.

    Args:
        kind: The action name.
        principal: Authenticated tenant.
        service: Run orchestration.
        job_id: Run being followed.
        action: Decoded client message.

    Returns:
        The message to send back.

    """
    if kind == "cancel":
        cancelled: JobRecord = service.cancel(
            principal=principal,
            run_id=job_id,
        )
        return {"type": "status", "status": cancelled.status}
    job: JobRecord = service.job(
        principal=principal,
        run_id=job_id,
        scope="read",
    )
    if kind == "list_reports":
        return {
            "type": "reports",
            "files": json_array(items=service.reports(job=job)),
        }
    if kind == "read_report":
        path: JsonValue = action.get("path")
        return {
            "type": "report",
            "path": path,
            "content": service.report(
                job=job,
                path=path if isinstance(path, str) else "",
            ),
        }
    if kind == "progress":
        return {
            "type": "activity",
            "activity": service.activity(job=job).payload(),
        }
    return {"type": "error", "message": "Unknown action"}


async def _receive(
    *,
    websocket: WebSocket,
    actions: Queue[JsonObject],
) -> None:
    """Buffer decoded client messages until the socket closes.

    Args:
        websocket: Incoming socket.
        actions: Queue to fill; unparseable messages and overflow are
            dropped.

    """
    while True:
        try:
            raw: str = await websocket.receive_text()
        except (WebSocketDisconnect, RuntimeError):
            return
        try:
            decoded: JsonValue = loads(s=raw)
        except JSONDecodeError:
            continue
        if isinstance(decoded, dict):
            try:
                actions.put_nowait(item=decoded)
            except QueueFull:
                continue


def _principal_of(
    *,
    websocket: WebSocket,
    context: ApiContext,
) -> Principal | None:
    """Authenticate a socket before it is accepted.

    Args:
        websocket: Incoming socket.
        context: Shared service collaborators.

    Returns:
        The principal, or ``None`` when the token is missing or wrong.

    """
    header: str = websocket.headers.get("authorization", "")
    token: str | None = (
        header.removeprefix(Constants.bearer_prefix).strip()
        if header.startswith(Constants.bearer_prefix)
        else websocket.query_params.get("token")
    )
    return context.credentials.authenticate(token=token)


def _record(
    *,
    context: ApiContext,
    principal: Principal,
    action: str,
    run_id: str | None,
    websocket: WebSocket,
) -> None:
    """Record a socket event in the monitor.

    Args:
        context: Shared service collaborators.
        principal: Authenticated tenant.
        action: Event label.
        run_id: Run the socket follows, if any.
        websocket: The socket, for the peer address.

    """
    _ = context.monitor.record_access(
        event=AccessEvent(
            principal=principal.name,
            transport="ws",
            action=action,
            run_id=run_id,
            client=_peer(websocket=websocket),
        ),
    )


def _after(*, websocket: WebSocket) -> int:
    """Read the requested replay cursor.

    Args:
        websocket: Incoming socket.

    Returns:
        The ``?after=`` cursor, ``0`` when absent, negative or
        unparsable.

    """
    try:
        return max(0, int(websocket.query_params.get("after", "0") or "0"))
    except ValueError:
        return 0


def _peer(*, websocket: WebSocket) -> str:
    """Describe the socket's remote end.

    Args:
        websocket: Incoming socket.

    Returns:
        ``host:port`` of the client, or an empty string.

    """
    client: Address | None = websocket.client
    return f"{client.host}:{client.port}" if client is not None else ""
