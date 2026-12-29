# Copyright (c) 2026 MultiTunnel contributors.
"""Authenticated fleet control API.

Authenticated fleet control API with durable machine state and command
queues.
"""

from __future__ import annotations

from asyncio import sleep
from dataclasses import asdict, dataclass
from hashlib import sha256
from hmac import compare_digest
from json import JSONDecodeError, dumps, loads
from re import fullmatch
from secrets import token_urlsafe
from sqlite3 import Cursor, connect
from textwrap import dedent
from time import time
from typing import TYPE_CHECKING, Final, cast, final

from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

from tools.charter.multitunnel.advanced import AdvancedControl
from tools.charter.multitunnel.operations import OperationsStore
from tools.charter.multitunnel.recovery import RecoveryStore
from tools.charter.multitunnel.registry import Registry
from tools.charter.multitunnel.trust import GrantStore

if TYPE_CHECKING:
    from pathlib import Path

    from starlette.requests import Request
    from starlette.responses import Response
type JsonRecord = dict[
    str,
    str | int | dict[str, str | int | float | bool | list[str]],
]
type JsonValue = str | int | float | bool | list[str] | JsonRecord | None


@final
class Constants:
    """Fleet API limits and protocol choices.

    Attributes:
        max_payload: Maximum accepted JSON message bytes.
        max_commands: Maximum returned command batch.
        min_token_length: Required security token length.
        online_seconds: Heartbeat freshness window.
        websocket_protocol_count: Authenticated control socket protocol count.
        name_format: Strict machine/service naming.

    """

    max_payload: Final[int] = 32768
    max_commands: Final[int] = 20
    min_token_length: Final[int] = 32
    online_seconds: Final[float] = 45.0
    websocket_protocol_count: Final[int] = 2
    name_format: Final[str] = r"[a-z][a-z0-9_-]{0,49}"


def digest(*, token: str) -> str:
    """Hash a bearer credential before persistence.

    Args:
        token: Random opaque credential.

    Returns:
        SHA-256 hexadecimal digest.

    """
    return sha256(data=token.encode(encoding="utf-8")).hexdigest()


@final
class FleetStore:
    """Durable machine registry, inventory and allowlisted command delivery."""

    def __init__(self, *, path: Path) -> None:
        """Open an exclusive-permissions SQLite state directory.

        Args:
            path: Durable database file location.

        """
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.parent.chmod(mode=0o700)
        self.path: Path = path
        with connect(database=path, timeout=10.0) as db:
            _ = db.execute(
                """CREATE TABLE IF NOT EXISTS machines (
                    name TEXT PRIMARY KEY, credential TEXT NOT NULL,
                    last_seen REAL NOT NULL, inventory TEXT NOT NULL)""",
            )
            _ = db.execute(
                dedent(
                    text=(
                        "    CREATE TABLE IF NOT EXISTS commands (\n"
                        "                        id INTEGER PRIMARY KEY"
                        " AUTOINCREMENT, machine TEXT NOT NULL,\n"
                        "                        action TEXT NOT NULL,"
                        " service TEXT NOT NULL, issued REAL NOT NULL,\n"
                        "                        completed REAL, outcome"
                        " TEXT)"
                    ),
                ),
            )
        path.chmod(mode=0o600)

    def enroll(self, *, machine: str) -> str:
        """Issue a new credential, revoking the previous machine credential.

        Args:
            machine: Validated unique machine ID.

        Returns:
            Newly generated bearer secret.

        Raises:
            ValueError: Machine name is invalid.

        """
        if fullmatch(pattern=Constants.name_format, string=machine) is None:
            msg: str = "Invalid machine ID"
            raise ValueError(msg)
        secret: str = token_urlsafe(nbytes=48)
        with connect(database=self.path, timeout=10.0) as db:
            _ = db.execute(
                (
                    dedent(
                        text=(
                            "    INSERT INTO machines VALUES(?, ?, ?, ?) O"
                            "N CONFLICT(name)\n                        DO "
                            "UPDATE SET credential=excluded.credential,\n "
                            "                       last_seen=excluded.las"
                            "t_seen, inventory=excluded.inventory"
                        ),
                    )
                ),
                (machine, digest(token=secret), 0.0, "{}"),
            )
            _ = db.execute("DELETE FROM commands WHERE machine=?", (machine,))
        return secret

    def authenticate(self, *, machine: str, token: str) -> bool:
        """Verify a machine credential using constant-time comparison.

        Args:
            machine: Registered machine identifier.
            token: Supplied bearer credential.

        Returns:
            Whether the credential matches its persisted hash.

        """
        with connect(database=self.path, timeout=10.0) as db:
            row: tuple[str] | None = cast(
                typ="tuple[str] | None",
                val=db.execute(
                    "SELECT credential FROM machines WHERE name=?",
                    (machine,),
                ).fetchone(),
            )
        return (
            row is not None
            and len(token) >= Constants.min_token_length
            and compare_digest(row[0], digest(token=token))
        )

    def heartbeat(self, *, machine: str, inventory: str) -> None:
        """Replace one machine's bounded inventory snapshot.

        Args:
            machine: Authenticated machine identifier.
            inventory: JSON-encoded service and resource status.

        Raises:
            ValueError: Supplied inventory exceeds the configured limit.

        """
        if len(inventory.encode(encoding="utf-8")) > Constants.max_payload:
            msg: str = "Inventory too large"
            raise ValueError(msg)
        with connect(database=self.path, timeout=10.0) as db:
            _ = db.execute(
                "UPDATE machines SET last_seen=?, inventory=? WHERE name=?",
                (time(), inventory, machine),
            )

    def machines(
        self,
    ) -> list[
        dict[
            str,
            str | float | dict[str, str | int | float | bool | list[str]],
        ]
    ]:
        """List machine heartbeats and reported inventories.

        Returns:
            Read-only fleet snapshots without bearer tokens.

        """
        with connect(database=self.path, timeout=10.0) as db:
            rows: list[tuple[str, float, str]] = cast(
                typ="list[tuple[str, float, str]]",
                val=db.execute(
                    "SELECT name, last_seen, inventory "
                    "FROM machines ORDER BY name",
                ).fetchall(),
            )
        return [
            {
                "name": name,
                "last_seen": seen,
                "inventory": cast(
                    typ="dict[str, str | int | float | bool | list[str]]",
                    val=loads(s=inventory),
                ),
            }
            for name, seen, inventory in rows
        ]

    def routes(self) -> list[dict[str, str | bool]]:
        """Select reported service endpoints.

        Select reported service endpoints, preferring reachable recent
        agents.

        Returns:
            Ordered candidates for clients implementing URL fallback.

        """
        candidates: list[dict[str, str | bool | float]] = []
        for record in self.machines():
            inventory: dict[str, str | int | float | bool | list[str]] = cast(
                typ="dict[str, str | int | float | bool | list[str]]",
                val=record["inventory"],
            )
            names: list[str] = cast(
                typ="list[str]",
                val=inventory.get("services", []),
            )
            urls: list[str] = cast(
                typ="list[str]",
                val=inventory.get("urls", []),
            )
            ready: list[str] = cast(
                typ="list[str]",
                val=inventory.get("ready", []),
            )
            seen: float = cast(typ="float", val=record["last_seen"])
            online: bool = time() - seen < Constants.online_seconds
            for name, url in zip(names, urls, strict=False):
                if url.startswith("https://"):
                    candidates.append(
                        {
                            "service": name,
                            "url": url,
                            "machine": cast(typ="str", val=record["name"]),
                            "ready": online and name in ready,
                            "online": online,
                            "last_seen": seen,
                        },
                    )
        candidates.sort(
            key=lambda item: (
                not bool(item["ready"]),
                not bool(item["online"]),
                -cast(typ="float", val=item["last_seen"]),
                str(object=item["url"]),
            ),
        )
        return [
            {
                "service": cast(typ="str", val=item["service"]),
                "url": cast(typ="str", val=item["url"]),
                "machine": cast(typ="str", val=item["machine"]),
                "ready": cast(typ="bool", val=item["ready"]),
                "online": cast(typ="bool", val=item["online"]),
            }
            for item in candidates
        ]

    def enqueue(self, *, machine: str, action: str, service: str = "") -> int:
        """Queue a remote allowlisted action, never arbitrary shell input.

        Args:
            machine: Destination machine.
            action: One of `reload`, `restart`, or `status`.
            service: Local service name for a targeted restart.

        Returns:
            Durable command ID.

        Raises:
            ValueError: Action or destination is invalid.

        """
        if (
            action not in {"reload", "restart", "status"}
            or (
                action == "restart"
                and fullmatch(pattern=Constants.name_format, string=service)
                is None
            )
            or (action != "restart" and service)
        ):
            msg: str = "Invalid control action"
            raise ValueError(msg)
        with connect(database=self.path, timeout=10.0) as db:
            if (
                db.execute(
                    "SELECT 1 FROM machines WHERE name=?",
                    (machine,),
                ).fetchone()
                is None
            ):
                msg = "Unknown machine"
                raise ValueError(msg)
            cursor: Cursor = db.execute(
                (
                    "INSERT INTO commands (machine, action, service, issued) "
                    "VALUES(?, ?, ?, ?)"
                ),
                (machine, action, service, time()),
            )
            return cursor.lastrowid or 0

    def pending(self, *, machine: str) -> list[dict[str, str | int]]:
        """Fetch a bounded batch of unacknowledged machine commands.

        Args:
            machine: Authenticated machine identifier.

        Returns:
            Command IDs and allowlisted actions.

        """
        with connect(database=self.path, timeout=10.0) as db:
            rows: list[tuple[int, str, str]] = cast(
                typ="list[tuple[int, str, str]]",
                val=db.execute(
                    (
                        dedent(
                            text=(
                                "    SELECT id, action, service FROM"
                                " commands\n"
                                "                        WHERE machine=? AND"
                                " completed IS NULL ORDER BY id LIMIT ?"
                            ),
                        )
                    ),
                    (machine, Constants.max_commands),
                ).fetchall(),
            )
        return [
            {"id": identifier, "action": action, "service": service}
            for identifier, action, service in rows
        ]

    def acknowledge(
        self,
        *,
        machine: str,
        command_id: int,
        outcome: str,
    ) -> bool:
        """Mark only an authenticated machine's own command completed.

        Args:
            machine: Authenticated machine identifier.
            command_id: Issued command ID.
            outcome: Bounded completion description.

        Returns:
            Whether a pending command was updated.

        """
        with connect(database=self.path, timeout=10.0) as db:
            cursor: Cursor = db.execute(
                """UPDATE commands SET completed=?, outcome=?
                    WHERE id=? AND machine=? AND completed IS NULL""",
                (time(), outcome[:120], command_id, machine),
            )
            return cursor.rowcount == 1


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Control:
    """Control-plane dependencies and operator authentication.

    Attributes:
        store: Durable fleet registry.
        audits: Structured audit persistence.
        operator_token: Operator bearer secret from a secure environment.

    """

    store: FleetStore
    audits: OperationsStore
    operator_token: str

    async def handle(self, request: Request) -> Response:
        """Dispatch authenticated control-plane API calls.

        Dispatch authenticated control-plane API calls without shell
        execution.

        Args:
            request: Incoming routed request.

        Returns:
            JSON response without secrets except initial enrollment.

        """
        path: str = request.url.path
        auth: str = request.headers.get("authorization", "")
        machine: str = request.headers.get("x-multitunnel-machine", "")
        is_agent: bool = path in {
            "/v1/agent/heartbeat",
            "/v1/agent/commands",
            "/v1/agent/ack",
        }
        if (
            is_agent and not self._machine(machine=machine, authorization=auth)
        ) or (not is_agent and not self._operator(authorization=auth)):
            self.audits.audit(
                action="control_auth",
                service=machine,
                actor=request.client.host if request.client else "unknown",
                outcome="denied",
            )
            return JSONResponse(
                content={"error": "Unauthorized"},
                status_code=401,
            )
        if request.method == "GET":
            return self._get(path=path, machine=machine)
        return await self._post(request=request, path=path, machine=machine)

    async def stream(self, websocket: WebSocket) -> None:
        """Push fleet snapshots to an authenticated operator WebSocket.

        Args:
            websocket: WebSocket handshake.

        """
        # WebSocket credentials use the subprotocol, never query-string tokens.
        protocols: list[str] = cast(
            typ="list[str]",
            val=websocket.scope.get("subprotocols", []),
        )
        if (
            len(protocols) != Constants.websocket_protocol_count
            or protocols[0] != "tools.charter.multitunnel.operator"
            or not self._operator(authorization=f"Bearer {protocols[1]}")
        ):
            await websocket.close(code=4401)
            return
        await websocket.accept(
            subprotocol="tools.charter.multitunnel.operator",
        )
        try:
            while True:
                await websocket.send_json(
                    data={
                        "machines": self.store.machines(),
                        "metrics": self.audits.metrics(),
                    },
                )
                await sleep(delay=2.0)
        except (WebSocketDisconnect, RuntimeError, OSError):
            return

    @staticmethod
    def _bearer(*, authorization: str) -> str:
        """Extract a well-formed Authorization bearer header.

        Args:
            authorization: Raw header text.

        Returns:
            Credential or empty text.

        """
        return authorization[7:] if authorization.startswith("Bearer ") else ""

    @staticmethod
    async def _payload(*, request: Request) -> JsonRecord:
        """Parse a bounded JSON dictionary with no ambient form decoding.

        Args:
            request: Incoming HTTP request.

        Returns:
            Validated shape of the submitted JSON dictionary.

        Raises:
            ValueError: Input is too large.
            TypeError: JSON document is not an object.

        """
        chunks: list[bytes] = []
        total: int = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > Constants.max_payload:
                msg: str = "Request exceeds control-plane limit"
                raise ValueError(msg)
            chunks.append(chunk)
        document: (
            str
            | int
            | float
            | bool
            | list[str]
            | dict[
                str,
                str | int | dict[str, str | int | float | bool | list[str]],
            ]
            | None
        ) = cast(typ="JsonValue", val=loads(s=b"".join(chunks)))
        if not isinstance(document, dict):
            msg = "Expected JSON object"
            raise TypeError(msg)
        return document

    def _get(self, *, path: str, machine: str) -> Response:
        """Read authorized machine inventory, routes, audit or commands.

        Args:
            path: Validated API route.
            machine: Authenticated machine name for agent requests.

        Returns:
            Read-only JSON response.

        """
        if path == "/v1/machines":
            return JSONResponse(content={"machines": self.store.machines()})
        if path == "/v1/routes":
            return JSONResponse(content={"routes": self.store.routes()})
        if path == "/v1/services":
            return JSONResponse(
                content={
                    "services": [
                        {
                            "machine": machine_info["name"],
                            "inventory": machine_info["inventory"],
                        }
                        for machine_info in self.store.machines()
                    ],
                },
            )
        if path == "/v1/events":
            return JSONResponse(
                content={
                    "events": [
                        asdict(obj=event) for event in self.audits.recent()
                    ],
                },
            )
        if path == "/v1/metrics":
            return JSONResponse(content={"metrics": self.audits.metrics()})
        return JSONResponse(
            content=(
                {"commands": self.store.pending(machine=machine)}
                if path == "/v1/agent/commands"
                else {"error": "Unknown route"}
            ),
            status_code=200 if path == "/v1/agent/commands" else 404,
        )

    async def _post(
        self,
        *,
        request: Request,
        path: str,
        machine: str,
    ) -> Response:
        """Apply a bounded authenticated management or machine operation.

        Args:
            request: Authenticated request containing bounded JSON.
            path: Validated API route.
            machine: Authenticated machine name for agent requests.

        Returns:
            Explicit JSON operation status.

        """
        try:
            payload: JsonRecord = await self._payload(request=request)
            if path == "/v1/enroll":
                name: str = str(object=payload.get("machine", ""))
                token: str = self.store.enroll(machine=name)
                self.audits.audit(
                    action="enroll",
                    service=name,
                    actor="operator",
                    outcome="success",
                )
                return JSONResponse(
                    content={"machine": name, "token": token},
                    status_code=201,
                    headers={"Cache-Control": "no-store"},
                )
            if path == "/v1/commands":
                destination: str = str(object=payload.get("machine", ""))
                action: str = str(object=payload.get("action", ""))
                service: str = str(object=payload.get("service", ""))
                command_id: int = self.store.enqueue(
                    machine=destination,
                    action=action,
                    service=service,
                )
                self.audits.audit(
                    action="command",
                    service=destination,
                    actor="operator",
                    outcome=action,
                )
                return JSONResponse(
                    content={"id": command_id},
                    status_code=202,
                )
            if path == "/v1/agent/heartbeat":
                inventory: str = dumps(obj=payload, separators=(",", ":"))
                self.store.heartbeat(machine=machine, inventory=inventory)
                self.audits.increment(name="heartbeats")
                return JSONResponse(content={"ok": True})
            if path == "/v1/agent/ack":
                completed: bool = self.store.acknowledge(
                    machine=machine,
                    command_id=int(str(object=payload.get("id", 0))),
                    outcome=str(object=payload.get("outcome", "")),
                )
                return JSONResponse(content={"ok": completed})
        except (ValueError, TypeError, OverflowError, JSONDecodeError) as exc:
            return JSONResponse(
                content={"error": str(object=exc)[:120]},
                status_code=400,
            )
        return JSONResponse(
            content={"error": "Unknown route"},
            status_code=404,
        )

    def _operator(self, *, authorization: str) -> bool:
        """Validate the operator credential independently of machine secrets.

        Args:
            authorization: Supplied Authorization header.

        Returns:
            Whether authorized as an operator.

        """
        token: str = self._bearer(authorization=authorization)
        return len(token) >= Constants.min_token_length and compare_digest(
            token,
            self.operator_token,
        )

    def _machine(self, *, machine: str, authorization: str) -> bool:
        """Validate a machine-specific bearer credential.

        Args:
            machine: Machine ID.
            authorization: Bearer header.

        Returns:
            Whether the machine is enrolled.

        """
        return self.store.authenticate(
            machine=machine,
            token=self._bearer(authorization=authorization),
        )


def create_control(*, state_dir: Path, operator_token: str) -> Starlette:
    """Construct an authenticated private fleet management API.

    Args:
        state_dir: Restricted persistent state directory.
        operator_token: Secret from environment or OS keyring.

    Returns:
        Fully configured Starlette application.

    Raises:
        ValueError: Operator credential is too short.

    """
    if len(operator_token) < Constants.min_token_length:
        msg: str = "Operator token requires at least 32 characters"
        raise ValueError(msg)
    control: Control = Control(
        store=FleetStore(path=state_dir / "fleet.sqlite"),
        audits=OperationsStore(path=state_dir / "operations.sqlite"),
        operator_token=operator_token,
    )
    routes: list[Route | WebSocketRoute] = [
        Route(path=path, endpoint=control.handle, methods=methods)
        for path, methods in (
            ("/v1/machines", ["GET"]),
            ("/v1/routes", ["GET"]),
            ("/v1/services", ["GET"]),
            ("/v1/events", ["GET"]),
            ("/v1/metrics", ["GET"]),
            ("/v1/enroll", ["POST"]),
            ("/v1/commands", ["POST"]),
            ("/v1/agent/heartbeat", ["POST"]),
            ("/v1/agent/commands", ["GET"]),
            ("/v1/agent/ack", ["POST"]),
        )
    ]
    advanced: AdvancedControl = AdvancedControl(
        fleet=control.store,
        grants=GrantStore(path=state_dir / "grants.sqlite"),
        registry=Registry(path=state_dir / "registry.sqlite"),
        recovery=RecoveryStore(path=state_dir / "recovery.sqlite"),
        audits=control.audits,
        bootstrap=operator_token,
    )
    routes.extend(
        Route(path=path, endpoint=advanced.handle, methods=methods)
        for path, methods in (
            ("/v2/machines", ["GET"]),
            ("/v2/routes", ["GET"]),
            ("/v2/registry", ["GET", "POST"]),
            ("/v2/events", ["GET"]),
            ("/v2/stream", ["GET"]),
            ("/v2/metrics", ["GET"]),
            ("/v2/grants", ["POST"]),
            ("/v2/grants/revoke", ["POST"]),
            ("/v2/commands", ["POST"]),
            ("/v2/enroll", ["POST"]),
            ("/v2/leader", ["GET", "POST"]),
            ("/v2/backup", ["POST"]),
        )
    )
    routes.append(
        Route(path="/console", endpoint=advanced.dashboard, methods=["GET"]),
    )
    routes.extend(
        (
            Route(
                path="/console/code.js",
                endpoint=advanced.javascript,
                methods=["GET"],
            ),
            Route(
                path="/console/style.css",
                endpoint=advanced.stylesheet,
                methods=["GET"],
            ),
        ),
    )
    routes.append(WebSocketRoute(path="/v1/ws", endpoint=control.stream))
    return Starlette(routes=routes)
