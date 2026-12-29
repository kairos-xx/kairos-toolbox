# Copyright (c) 2026 MultiTunnel contributors.
"""Scoped multi-machine control.

Scoped multi-machine control, event replay, metrics and management
dashboard.
"""

from __future__ import annotations

from asyncio import sleep
from dataclasses import asdict, dataclass
from hmac import compare_digest
from importlib.resources import files
from json import JSONDecodeError, dumps, loads
from re import fullmatch
from sqlite3 import connect
from textwrap import dedent
from time import time
from typing import TYPE_CHECKING, Final, Protocol, cast, final

from starlette.responses import (
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    Response,
    StreamingResponse,
)

from tools.charter.multitunnel.registry import Endpoint, Registry
from tools.charter.multitunnel.trust import Grant, GrantStore

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from pathlib import Path

    from starlette.requests import Request

    from tools.charter.multitunnel.operations import OperationsStore
    from tools.charter.multitunnel.recovery import Lease, RecoveryStore
type Payload = dict[
    str,
    str | int | float | bool | list[str] | list[dict[str, str | int | bool]],
]


class FleetReader(Protocol):
    """Narrow fleet persistence contract used by the control UI."""

    def machines(
        self,
    ) -> list[
        dict[
            str,
            str | float | dict[str, str | int | float | bool | list[str]],
        ]
    ]:
        """List machine status snapshots.

        Returns:
            Machine status records.

        """
        ...

    def routes(self) -> list[dict[str, str | bool]]:
        """List currently reported public endpoints.

        Returns:
            Known public route snapshots.

        """
        ...

    def enqueue(self, *, machine: str, action: str, service: str = "") -> int:
        """Queue one allowlisted machine command.

        Args:
            machine: Target machine name.
            action: Allowlisted operation.
            service: Optional service name.

        Returns:
            Queued command sequence number.

        """
        ...

    def enroll(self, *, machine: str) -> str:
        """Enroll a named machine and return a unique secret.

        Args:
            machine: Machine identifier.

        Returns:
            Newly issued credential.

        """
        ...


@final
class Constants:
    """Bounded fleet console request policy.

    Attributes:
        max_body: Request payload hard limit.
        max_events: Maximum events per replay page.
        min_secret_length: Required bootstrap-token length.
        max_endpoints: Maximum number of reported endpoints.
        min_secret_length: Required bootstrap-token length.
        max_endpoints: Maximum number of reported endpoints.

    """

    max_body: Final[int] = 32768
    max_events: Final[int] = 250
    min_secret_length: Final[int] = 32
    max_endpoints: Final[int] = 50


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class AdvancedControl:
    """Immutable controller dependencies with per-request authorization.

    Attributes:
        fleet: Fleet persistence and command queue.
        grants: Scoped credential store.
        registry: Logical service registry.
        recovery: Fenced leadership and backup store.
        audits: Durable audit event records.
        bootstrap: Administrative bootstrap credential.

    """

    fleet: FleetReader
    grants: GrantStore
    registry: Registry
    recovery: RecoveryStore
    audits: OperationsStore
    bootstrap: str

    @classmethod
    def javascript(cls, request: Request) -> Response:
        """Return the fixed console JavaScript.

        Args:
            request: Incoming web request.

        Returns:
            Browser script.

        """
        _ = request.url.path
        return cls.asset(name="code.js")

    @classmethod
    def stylesheet(cls, request: Request) -> Response:
        """Return the fixed console stylesheet.

        Args:
            request: Incoming web request.

        Returns:
            Browser stylesheet.

        """
        _ = request.url.path
        return cls.asset(name="style.css")

    @staticmethod
    async def payload(*, request: Request) -> Payload:
        """Read bounded JSON objects without trusting content-length headers.

        Args:
            request: Incoming HTTP request.

        Returns:
            Decoded JSON dictionary.

        Raises:
            ValueError: Oversized or malformed request body.
            TypeError: JSON body is not an object.

        """
        content: bytearray = bytearray()
        async for chunk in request.stream():
            content.extend(chunk)
            if len(content) > Constants.max_body:
                msg: str = "Request body is too large"
                raise ValueError(msg)
        try:
            parsed: Payload | list[str] | str | int | float | bool | None = (
                cast(
                    typ=(
                        "Payload | list[str] | str | int | float | bool | None"
                    ),
                    val=loads(s=content),
                )
            )
        except (JSONDecodeError, UnicodeError) as exc:
            msg = "Malformed JSON request"
            raise ValueError(msg) from exc
        if not isinstance(parsed, dict):
            msg = "Expected JSON object"
            raise TypeError(msg)
        return parsed

    @staticmethod
    def dashboard(request: Request) -> Response:
        """Serve the console using external CSP-constrained assets.

        Args:
            request: Incoming web request.

        Returns:
            Console markup with a restrictive content-security policy.

        """
        _ = request.url.path
        template: str = (
            files("tools.charter.multitunnel")
            .joinpath("web", "index.html")
            .read_text(encoding="utf-8")
        )
        return HTMLResponse(
            content=template,
            headers={
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "Content-Security-Policy": (
                    "default-src 'none'; script-src 'self'; "
                    "style-src 'self'; connect-src 'self'; "
                    "form-action 'none'; base-uri 'none'; "
                    "frame-ancestors 'none'"
                ),
            },
        )

    @staticmethod
    def asset(*, name: str) -> Response:
        """Serve an explicitly allowlisted console asset.

        Args:
            name: One of the two statically packaged asset filenames.

        Returns:
            Asset response with strict content-type and cache policy.

        Raises:
            ValueError: When the requested resource is not allowlisted.

        """
        if name not in {"code.js", "style.css"}:
            msg: str = "Unknown console asset"
            raise ValueError(msg)
        content: str = (
            files("tools.charter.multitunnel")
            .joinpath("web", name)
            .read_text(encoding="utf-8")
        )
        return PlainTextResponse(
            content=content,
            media_type=(
                "text/javascript" if name.endswith(".js") else "text/css"
            ),
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    def identity(self, *, authorization: str) -> Grant | None:
        """Authenticate bootstrap or scoped operator access.

        Args:
            authorization: Bearer authorization header.

        Returns:
            Effective permissions or none.

        """
        if not authorization.startswith("Bearer "):
            return None
        token: str = authorization[7:]
        if len(token) >= Constants.min_secret_length and compare_digest(
            token,
            self.bootstrap,
        ):
            return Grant(
                name="bootstrap",
                role="admin",
                machines=(),
                services=(),
                expires=float("inf"),
            )
        return self.grants.resolve(token=token, now=time())

    def events(self, *, after: int) -> list[dict[str, str | int | float]]:
        """Replay audited events using monotonically increasing SQLite row IDs.

        Args:
            after: Exclusive event cursor.

        Returns:
            Bounded ordered event records.

        """
        with connect(database=self.audits.path, timeout=10) as db:
            rows: list[tuple[int, float, str, str, str, str]] = db.execute(
                (
                    dedent(
                        text="""\
    SELECT id, ts, action, service, actor, outcome FROM audit_events
                        WHERE id>? ORDER BY id LIMIT ?""",
                    )
                ),
                (after, Constants.max_events),
            ).fetchall()
        return [
            {
                "id": identifier,
                "timestamp": stamp,
                "action": action,
                "service": service,
                "actor": actor,
                "outcome": outcome,
            }
            for identifier, stamp, action, service, actor, outcome in rows
        ]

    def metrics(self) -> str:
        """Return Prometheus text exposition for local durable counters.

        Returns:
            Sanitized monotonic counters.

        """
        lines: list[str] = []
        for name, value in sorted(self.audits.metrics().items()):
            metric: str = name.replace(":", "_").replace("-", "_")
            if fullmatch(pattern=r"[a-zA-Z_][a-zA-Z0-9_]*", string=metric):
                lines.extend(
                    (
                        f"# TYPE multitunnel_{metric} counter",
                        f"multitunnel_{metric} {value}",
                    ),
                )
        lines.extend(
            (
                "# TYPE multitunnel_registered_machines gauge",
                (
                    f"multitunnel_registered_machines "
                    f"{len(self.fleet.machines())}"
                ),
            ),
        )
        return "\n".join(lines) + "\n"

    async def handle(self, request: Request) -> Response:
        """Authorize and dispatch scoped fleet actions.

        Args:
            request: Control-plane request.

        Returns:
            Scoped JSON or metrics output without raw credentials.

        """
        grant: Grant | None = self.identity(
            authorization=request.headers.get("authorization", ""),
        )
        path: str = request.url.path
        action: str = (
            "admin"
            if path
            in {
                "/v2/grants",
                "/v2/grants/revoke",
                "/v2/backup",
                "/v2/recover",
                "/v2/leader",
                "/v2/registry",
            }
            and request.method != "GET"
            else "enroll"
            if path == "/v2/enroll"
            else "operate"
            if path == "/v2/commands"
            else "audit"
            if path in {"/v2/events", "/v2/metrics", "/v2/stream"}
            else "read"
        )
        if grant is None or not grant.permits(action=action):
            return JSONResponse(
                content={"error": "Forbidden"},
                status_code=403,
            )
        if request.method == "GET":
            if path == "/v2/stream":
                try:
                    start: int = max(
                        0,
                        int(request.query_params.get("after", "0")),
                    )
                except ValueError:
                    return JSONResponse(
                        content={"error": "Invalid cursor"},
                        status_code=400,
                    )
                return StreamingResponse(
                    content=self.stream_events(
                        request=request,
                        grant=grant,
                        after=start,
                    ),
                    media_type="text/event-stream",
                    headers={
                        "Cache-Control": "no-store",
                        "X-Accel-Buffering": "no",
                    },
                )
            return self._read(path=path, grant=grant, request=request)
        try:
            payload: Payload = await self.payload(request=request)
            return self._write(path=path, grant=grant, payload=payload)
        except (ValueError, TypeError, OverflowError, KeyError) as exc:
            return JSONResponse(
                content={"error": str(object=exc)[:160]},
                status_code=400,
            )

    async def stream_events(
        self,
        *,
        request: Request,
        grant: Grant,
        after: int,
    ) -> AsyncIterator[str]:
        """Stream replayable audit changes.

        Stream replayable audit changes with explicit monotonically
        increasing cursors.

        Args:
            request: Streaming connection for cancellation detection.
            grant: Authenticated audit-capable operator.
            after: Exclusive starting event sequence.

        Yields:
            Server-sent event frames with stable numeric IDs.

        """
        cursor: int = after
        while not await request.is_disconnected():
            batch: list[dict[str, str | int | float]] = self.events(
                after=cursor,
            )
            for event in batch:
                cursor = int(event["id"])
                if grant.permits(
                    action="audit",
                    service=str(object=event["service"]),
                ):
                    yield (
                        f"id: {cursor}\nevent: audit\n"
                        f"data: {dumps(obj=event, separators=(',', ':'))}\n\n"
                    )
            if not batch:
                yield ":heartbeat\n\n"
                await sleep(delay=2.0)

    def _read(self, *, path: str, grant: Grant, request: Request) -> Response:
        """Read authorized controller resources.

        Read authorized controller resources without exposing machine
        credentials.

        Args:
            path: Resource route.
            grant: Verified operator permissions.
            request: Incoming query parameters.

        Returns:
            Bounded read-only resource response.

        """
        if path == "/v2/machines":
            return JSONResponse(
                content={
                    "machines": [
                        entry
                        for entry in self.fleet.machines()
                        if grant.permits(
                            action="read",
                            machine=str(object=entry["name"]),
                        )
                    ],
                },
            )
        if path == "/v2/routes":
            return JSONResponse(
                content={
                    "routes": [
                        entry
                        for entry in self.fleet.routes()
                        if grant.permits(
                            action="read",
                            machine=str(object=entry["machine"]),
                            service=str(object=entry["service"]),
                        )
                    ],
                },
            )
        if path in {"/v2/registry", "/v2/events"}:
            return self._read_details(path=path, grant=grant, request=request)
        if path == "/v2/metrics":
            return PlainTextResponse(
                content=self.metrics(),
                media_type="text/plain; version=0.0.4",
            )
        if path == "/v2/leader":
            lease: Lease | None = self.recovery.current(resource="controller")
            return JSONResponse(
                content={"leader": asdict(obj=lease) if lease else None},
            )
        return JSONResponse(
            content={"error": "Unknown route"},
            status_code=404,
        )

    def _read_details(
        self,
        *,
        path: str,
        grant: Grant,
        request: Request,
    ) -> Response:
        """Read specifically filtered registered service endpoints or audit.

        Read specifically filtered registered service endpoints or audit
        history.

        Args:
            path: One of registry or events.
            grant: Verified read access scopes.
            request: Query parameters for service or cursor.

        Returns:
            Scoped detail response.

        """
        if path == "/v2/registry":
            service: str = request.query_params.get("service", "")
            if not service or not grant.permits(
                action="read",
                service=service,
            ):
                return JSONResponse(
                    content={"error": "Specify an authorized service"},
                    status_code=400,
                )
            return JSONResponse(
                content={
                    "endpoints": [
                        asdict(obj=item)
                        for item in self.registry.routes(service=service)
                    ],
                },
            )
        try:
            cursor: int = max(0, int(request.query_params.get("after", "0")))
        except ValueError:
            return JSONResponse(
                content={"error": "Invalid cursor"},
                status_code=400,
            )
        return JSONResponse(
            content={
                "events": [
                    entry
                    for entry in self.events(after=cursor)
                    if grant.permits(
                        action="audit",
                        service=str(object=entry["service"]),
                    )
                ],
            },
        )

    def _write(self, *, path: str, grant: Grant, payload: Payload) -> Response:
        """Apply validated, scoped and audited state changes.

        Args:
            path: Requested API operation.
            grant: Authorized operator.
            payload: Bounded JSON dictionary.

        Returns:
            JSON outcome with no persisted credential plaintext.

        Raises:
            ValueError: Invalid caller-supplied command or scope.

        """
        name: str = str(object=payload.get("machine", ""))
        service: str = str(object=payload.get("service", ""))
        if not grant.permits(action="read", machine=name, service=service):
            return JSONResponse(
                content={"error": "Resource not authorized"},
                status_code=403,
            )
        if path == "/v2/commands":
            identifier: int = self.fleet.enqueue(
                machine=name,
                action=str(object=payload.get("action", "")),
                service=service,
            )
            self.audits.audit(
                action="fleet_command",
                service=service or name,
                actor=grant.name,
                outcome="queued",
            )
            return JSONResponse(content={"id": identifier}, status_code=202)
        if path == "/v2/enroll":
            token: str = self.fleet.enroll(machine=name)
            self.audits.audit(
                action="fleet_enroll",
                service=name,
                actor=grant.name,
                outcome="issued",
            )
            return JSONResponse(
                content={"machine": name, "token": token},
                status_code=201,
                headers={"Cache-Control": "no-store"},
            )
        return self._admin_write(path=path, grant=grant, payload=payload)

    def _admin_write(
        self,
        *,
        path: str,
        grant: Grant,
        payload: Payload,
    ) -> Response:
        """Apply restricted registry, security and controller administration.

        Args:
            path: Administrative API route.
            grant: Verified authorization scope.
            payload: Validated JSON request.

        Returns:
            Administrative operation result.

        Raises:
            ValueError: Invalid administrative operation data.

        """
        service: str = str(object=payload.get("service", ""))
        if path == "/v2/grants":
            expires_input: (
                str
                | int
                | float
                | bool
                | list[str]
                | list[dict[str, str | int | bool]]
                | None
            ) = payload.get("expires", 0)
            machines_input: (
                str
                | int
                | float
                | bool
                | list[str]
                | list[dict[str, str | int | bool]]
                | None
            ) = payload.get("machines", [])
            services_input: (
                str
                | int
                | float
                | bool
                | list[str]
                | list[dict[str, str | int | bool]]
                | None
            ) = payload.get("services", [])
            if (
                not isinstance(expires_input, (int, float))
                or not isinstance(machines_input, list)
                or not isinstance(services_input, list)
                or not all(
                    isinstance(item, str)
                    for item in (*machines_input, *services_input)
                )
            ):
                msg: str = "Invalid grant expiration or resource scopes"
                raise ValueError(msg)
            expires: float = float(expires_input)
            machines: tuple[str, ...] = tuple(
                item for item in machines_input if isinstance(item, str)
            )
            services: tuple[str, ...] = tuple(
                item for item in services_input if isinstance(item, str)
            )
            token: str = self.grants.issue(
                name=str(object=payload.get("name", "")),
                role=str(object=payload.get("role", "")),
                expires=expires,
                machines=machines,
                services=services,
            )
            self.audits.audit(
                action="grant_issue",
                service="fleet",
                actor=grant.name,
                outcome="issued",
            )
            return JSONResponse(
                content={"token": token},
                status_code=201,
                headers={"Cache-Control": "no-store"},
            )
        if path == "/v2/grants/revoke":
            revoked: bool = self.grants.revoke(
                token=str(object=payload.get("token", "")),
            )
            self.audits.audit(
                action="grant_revoke",
                service="fleet",
                actor=grant.name,
                outcome="revoked" if revoked else "missing",
            )
            return JSONResponse(content={"revoked": revoked})
        if path == "/v2/registry":
            entries: (
                str
                | int
                | float
                | bool
                | list[str]
                | list[dict[str, str | int | bool]]
                | None
            ) = payload.get("endpoints", [])
            if (
                not isinstance(entries, list)
                or len(entries) > Constants.max_endpoints
            ):
                msg = "Invalid endpoint collection"
                raise ValueError(msg)
            endpoints: tuple[Endpoint, ...] = tuple(
                Endpoint(
                    service=service,
                    machine=str(object=item["machine"]),
                    url=str(object=item["url"]),
                    priority=int(item["priority"]),
                    healthy=bool(item["healthy"]),
                )
                for item in entries
                if isinstance(item, dict)
            )
            if len(endpoints) != len(entries):
                msg = "Invalid endpoint records"
                raise ValueError(msg)
            self.registry.reconcile(service=service, endpoints=endpoints)
            self.audits.audit(
                action="registry_reconcile",
                service=service,
                actor=grant.name,
                outcome="updated",
            )
            return JSONResponse(content={"count": len(endpoints)})
        if path == "/v2/leader":
            holder: str = str(object=payload.get("holder", ""))
            lease: Lease | None = self.recovery.acquire(
                resource="controller",
                holder=holder,
                duration=20.0,
                now=time(),
            )
            return JSONResponse(
                content={"lease": asdict(obj=lease) if lease else None},
            )
        if path == "/v2/backup":
            destination: Path = (
                self.recovery.path.parent
                / "backups"
                / f"recovery-{int(time())}.sqlite"
            )
            _ = self.recovery.backup(destination=destination)
            self.audits.audit(
                action="backup",
                service="controller",
                actor=grant.name,
                outcome="success",
            )
            return JSONResponse(content={"backup": destination.name})
        return JSONResponse(
            content={"error": "Unknown route"},
            status_code=404,
        )
