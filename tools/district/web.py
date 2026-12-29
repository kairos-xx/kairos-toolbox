# Copyright (c) 2026 Project contributors.
"""Demand-driven FastAPI dashboard for District session observability."""

from __future__ import annotations

from asyncio import CancelledError, Task, create_task, sleep, to_thread
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from html import escape
from http.client import HTTPConnection, HTTPResponse
from importlib import import_module
from io import BytesIO
from json import dumps, loads
from os import environ, getpid
from pathlib import Path
from shlex import quote as shell_quote
from shutil import get_terminal_size
from socket import AF_INET, SO_REUSEADDR, SOCK_STREAM, SOL_SOCKET, socket
from subprocess import CalledProcessError
from sys import stderr, stdout
from textwrap import dedent
from time import monotonic
from typing import TYPE_CHECKING, Final, cast, final, override
from urllib.parse import SplitResult, urlencode, urlsplit
from webbrowser import open as open_browser

from bowman.errors import AuthorizationError
from fastapi import (
    Depends,
    FastAPI,
    HTTPException,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles
from mcp_shipyard.monitoring.http import McpHttpRoutes
from uvicorn import Config, Server

from district.activity_api import ActivityRoutes
from district.activity_sampler import ActivitySampler
from district.activity_store import ActivityStore
from district.district_commands import DistrictCommands
from district.exposure import (
    Exposure,
    ExposureError,
    PublicEndpoint,
    fixed_port,
    open_exposure,
)
from district.exposure_watch import ExposureWatch, public_route_answers
from district.identity import IdentityStore, ProcessIdentity
from district.idle_policy import IdlePolicy
from district.lan_access import lan_policy, verified_lan_request, vouched
from district.links import DistrictLinks
from district.monitoring import Monitor, SessionSnapshot
from district.network_origin import PublicAddresses, request_public_address
from district.observer_authorization import (
    ObserverAuthorization,
    ObserverAuthorizationRequest,
    ObserverAuthorizationStore,
)
from district.pairing import (
    LanAddress,
    LanNetwork,
    PairingAuth,
    PairingConstants,
    PairingKind,
    PairingUnavailableError,
    PeerKind,
)
from district.passkeys import Ceremony, Passkeys
from district.privacy import PrivacyPolicy
from district.product import Product
from district.public_link import clear_base, publish_base
from district.qr import PairingBanner
from district.receiver_audit import ReceiverFingerprint
from district.remote_pairing import PendingApproval, RemotePairing
from district.resources import ResourceCollector, ResourceSnapshot
from district.storage import DistrictDatabase
from district.web_api import ApiRoutes
from district.web_takeover import WebTakeover
from mcp.tools.district.server import DistrictMcpServer

type JsonValue = (
    str | int | float | bool | list[JsonValue] | dict[str, JsonValue]
)
type JsonObject = dict[str, JsonValue]
if TYPE_CHECKING:
    from collections.abc import Mapping
    from os import PathLike, stat_result
    from types import ModuleType

    from fastapi.params import Depends as DependsMarker
    from local_access import LanPolicy
    from starlette.responses import Response as StarletteResponse
    from starlette.types import ASGIApp, Scope

    from district.core import District, ExecResult
    from district.json_config import JsonObject as ConfigJsonObject
    from district.models import SessionEntry
    from district.uri_registry import IssuedUri, UriRegistry


class WebConstants:
    """Group web-dashboard constants.

    Attributes:
        default_host: Default host.
        local_host: Wildcard IPv4 host.
        loopback_hosts: Allowed loopback hosts.
        default_port: Default port.
        refresh_seconds: Refresh seconds.
        health_timeout_seconds: Health timeout seconds.
        response_ok: Successful HTTP status code.
        health_path: Health-check endpoint.
        history_limit: Per-session metric history length.
        event_limit: Maximum activity events per payload.
        command_limit: Maximum command records per payload.
        pair_path: Route that exchanges a pairing token for a session.
        link_path: Route that redeems a Bowman presentation.
        favicon_path: Route answering the browser's unprompted icon request.
        unauthorized: Status for a request without a valid session.
        no_content: Status of a favicon the server does not ship.
        forbidden: Status for a cross-origin or unusable pairing request.
        policy_close: WebSocket close code for a refused handshake.
        redirect: Status of the redirect that follows a pairing.
        transcript_limit: Most commands one transcript request returns.
        versioned_assets: District asset links carrying a version.
        versioned_monitor_assets: Shared monitor links carrying a version.
        version_length: Characters of the asset fingerprint kept.
        temporary_redirect: Status of a redirect preserving the method.
        observer_cookie: Browser cookie carrying an observer credential.

    """

    default_host: Final[str] = "127.0.0.1"
    local_host: Final[str] = "0." * 4
    loopback_hosts: Final[frozenset[str]] = frozenset(
        {"127.0.0.1", "localhost", "::1"},
    )
    default_port: Final[int] = 8765
    refresh_seconds: Final[float] = 0.5
    health_timeout_seconds: Final[float] = 0.35
    response_ok: Final[int] = 200
    health_path: Final[str] = "/health"
    history_limit: Final[int] = 120
    event_limit: Final[int] = 40
    command_limit: Final[int] = 40
    pair_path: Final[str] = "/pair"
    link_path: Final[str] = "/b/v1/{token}"
    favicon_path: Final[str] = "/favicon.ico"
    unauthorized: Final[int] = 401
    no_content: Final[int] = 204
    forbidden: Final[int] = 403
    policy_close: Final[int] = 1008
    redirect: Final[int] = 303
    temporary_redirect: Final[int] = 307
    observer_cookie: Final[str] = "district_observer"
    transcript_limit: Final[int] = 30
    versioned_assets: Final[tuple[str, ...]] = (
        "js/app.js",
        "js/console.js",
        "js/activity/activity.js",
        "css/styles.css",
        "css/console.css",
        "css/activity.css",
    )
    versioned_monitor_assets: Final[tuple[str, ...]] = (
        "js/mcp/mcp.js",
        "css/styles.css",
        "css/foundation.css",
        "css/shell.css",
        "css/workspace.css",
    )
    version_length: Final[int] = 10


class LiteRelease:
    """Stable release assets used by the dependency-free shell bootstrap.

    Attributes:
        archive: Stable GitHub release URL for the lite zipapp.
        checksums: Release checksum manifest covering the lite zipapp.

    """

    archive: Final[str] = (
        "https://github.com/kairos-xx/kairos-toolbox/releases/latest/"
        "download/district-lite.pyz"
    )
    checksums: Final[str] = (
        "https://github.com/kairos-xx/kairos-toolbox/releases/latest/"
        "download/SHA256SUMS.txt"
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class WebPairing:
    """Choose whether web startup emits a LAN or shortened pairing link.

    Attributes:
        lan: Whether the dashboard listens on and pairs through the LAN.
        short: Whether the pairing presentation uses a short District URI.
        session_id: Optional shell opened after local browser pairing.

    """

    lan: bool = False
    short: bool = False
    session_id: str = ""


@final
class RevalidatedFiles(StaticFiles):
    """Serve static files that a browser must revalidate before reuse.

    Without a ``Cache-Control`` header a browser may reuse a script for hours
    from its ``Last-Modified`` age alone, so a phone would keep running the
    previous console after an upgrade. ``no-cache`` keeps the ETag, so an
    unchanged file still costs only a 304.
    """

    @override
    def file_response(
        self,
        full_path: PathLike[str] | str,
        stat_result: stat_result,
        scope: Scope,
        status_code: int = 200,
    ) -> StarletteResponse:
        """Build the file response and mark it revalidate-always.

        Args:
            full_path: File being served.
            stat_result: Its ``os.stat`` result.
            scope: ASGI scope of the request.
            status_code: Response status.

        Returns:
            The file (or ``304``) response.

        """
        response: StarletteResponse = super().file_response(
            full_path=full_path,
            stat_result=stat_result,
            scope=scope,
            status_code=status_code,
        )
        response.headers["Cache-Control"] = "no-cache"
        return response


@final
class PairingPages:
    """Group the small HTML pages shown outside a paired session.

    Attributes:
        required: Shown to a device that has not been paired.
        refused: Shown when a pairing link cannot be used.

    """

    required: Final[str] = (
        "<!doctype html><meta charset=utf-8>"
        "<meta name=viewport content='width=device-width,initial-scale=1'>"
        "<title>District Terminal</title>"
        "<body style='font:16px system-ui;margin:2rem;max-width:32rem'>"
        "<h1>Pair this device</h1>"
        "<p>This console only opens for devices you pair. On the computer "
        "that runs District Terminal, run "
        "<code>district --web --qr</code> and scan "
        "the code with this device's camera.</p></body>"
    )
    refused: Final[str] = (
        "<!doctype html><meta charset=utf-8>"
        "<meta name=viewport content='width=device-width,initial-scale=1'>"
        "<title>District Terminal</title>"
        "<body style='font:16px system-ui;margin:2rem;max-width:32rem'>"
        "<h1>This link cannot be used</h1>"
        "<p>It has expired, was already used, or was opened from a network "
        "other than the computer's. Run "
        "<code>district --web --qr</code> again "
        "and scan the new code from the same Wi-Fi network.</p></body>"
    )


class WebDashboard:
    """Serve one reusable, demand-driven District web dashboard."""

    def __init__(
        self,
        *,
        service: District,
        home: Path | None = None,
        assets: Path | None = None,
    ) -> None:
        """Initialize the dashboard.

        Args:
            service: District Terminal service.
            home: District Terminal state home.
            assets: Web assets directory; the packaged one when omitted.

        """
        self.service: District = service
        self._home: Path = home or Path.home()
        self.database: DistrictDatabase = DistrictDatabase(home=self._home)
        self.takeover: WebTakeover = WebTakeover()
        self.activity_store: ActivityStore = ActivityStore(
            path=self.database.path,
        )
        self.activity_sampler: ActivitySampler = ActivitySampler(
            source=service,
            store=self.activity_store,
        )
        self.activity: ActivityRoutes = ActivityRoutes(
            store=self.activity_store,
        )
        self._assets: Path = assets or Path(__file__).parent / "web"
        self._monitor_assets: Path = self._assets / "monitor"
        if not self._monitor_assets.is_dir():
            self._monitor_assets = (
                Path(__file__).resolve().parents[2]
                / "frontend"
                / "monitor"
                / "web"
            )
        self.consumers: int = 0
        self.idle_policy: IdlePolicy = IdlePolicy.load(home=self._home)
        self._sampler: Task[None] | None = None
        self._started_at: float = monotonic()
        self._started_stamp: str = datetime.now(tz=UTC).isoformat()
        self.history: dict[str, dict[str, deque[float]]] = {}
        self.payload_cache: str = self._idle_payload()
        # Pairing is switched on by ``run``; without it (library use and
        # tests) every route is open, exactly as before.
        self.auth: PairingAuth | None = None
        self.links: DistrictLinks = DistrictLinks(home=self._home)
        self.public_url: str | None = None
        self.public_addresses: PublicAddresses = PublicAddresses()
        self.lan_policy: LanPolicy | None = None
        self.mcp: McpHttpRoutes = McpHttpRoutes(
            classify_peer=lambda peer: LanNetwork.classify(peer=peer).value,
            realm="district",
            server=DistrictMcpServer(
                service=service,
                streams=(BytesIO(), BytesIO()),
                read_only=bool(environ.get("DISTRICT_MCP_READ_ONLY")),
                home=self._home,
            ),
            access=self.mcp_access,
        )
        commands: DistrictCommands = DistrictCommands(
            service=service,
            home=self._home,
        )
        self.api: ApiRoutes = ApiRoutes(
            commands=commands,
            uri_factory=lambda: self._uri_registry(commands=commands),
            home=self._home,
            mobile_link=self.mobile_console_link,
        )

    @classmethod
    def viewer_payload(cls, *, payload: str, session_id: str) -> str:
        """Reduce a live payload to the session granted by a viewer cookie.

        Args:
            payload: Full owner payload.
            session_id: Only district the viewer may observe.

        Returns:
            Serialized payload without other sessions or activity metadata.

        """
        value: JsonValue = cast(typ="JsonValue", val=loads(s=payload))
        if not isinstance(value, dict):
            return dumps(obj={"sessions": [], "events": [], "commands": []})
        raw_sessions: JsonValue = value.get("sessions", [])
        source: list[JsonValue] = (
            raw_sessions if isinstance(raw_sessions, list) else []
        )
        sessions: list[dict[str, JsonValue]] = [
            cast(typ="dict[str, JsonValue]", val=item)
            for item in source
            if isinstance(item, dict) and item.get("id") == session_id
        ]
        value["sessions"] = cast(typ="JsonValue", val=sessions)
        value["totals"] = cast(
            typ="JsonValue",
            val=cls._totals(sessions=sessions),
        )
        value["events"] = []
        value["commands"] = []
        return dumps(obj=value, separators=(",", ":"))

    @staticmethod
    def port(*, host: str, requested: int) -> int:
        """Resolve an available TCP port.

        Args:
            host: Host.
            requested: Requested port.

        Returns:
            Requested or dynamically allocated port.

        """
        if requested > 0:
            return requested
        with socket(family=AF_INET, type=SOCK_STREAM) as probe:
            probe.bind((host, 0))
            address: tuple[str, int] = cast(
                typ="tuple[str, int]",
                val=probe.getsockname(),
            )
            return address[1]

    @staticmethod
    def session_payload(*, entry: SessionEntry) -> dict[str, JsonValue]:
        """Build one session dashboard payload.

        Args:
            entry: Session entry.

        Returns:
            JSON-compatible session payload.

        """
        snapshot: SessionSnapshot = Monitor.snapshot(entry=entry)
        resources: ResourceSnapshot = ResourceCollector.collect(entry=entry)
        return {
            "id": entry.id,
            "agent": entry.agent,
            "agentSession": entry.agent_session,
            "agentState": entry.agent_state,
            "state": snapshot.state,
            "command": snapshot.current_command,
            "cwd": entry.cwd,
            "surface": entry.surface,
            "editor": entry.editor,
            "backend": entry.backend,
            "workspace": entry.workspace,
            "attribution": entry.attribution,
            "hostId": entry.host_id,
            "output": snapshot.output,
            "clients": snapshot.clients,
            "ageSeconds": snapshot.age_seconds,
            "lastActivityAt": entry.last_activity_at,
            "reconnectable": snapshot.reconnectable,
            "processCount": resources.process_count,
            "cpuPercent": resources.cpu_percent,
            "rssBytes": resources.rss_bytes,
            "vmsBytes": resources.vms_bytes,
            "readBytes": resources.read_bytes,
            "writeBytes": resources.write_bytes,
            "ports": cast(
                typ="JsonValue",
                val=list(resources.listening_ports),
            ),
            "connections": cast(
                typ="JsonValue",
                val=list(resources.connections),
            ),
            "networkBytesSupported": resources.network_bytes_supported,
            "partialResources": resources.partial,
            "processes": [
                {
                    "pid": item.pid,
                    "parentPid": item.parent_pid,
                    "name": item.name,
                    "command": item.command,
                    "cpuPercent": item.cpu_percent,
                    "rssBytes": item.rss_bytes,
                    "readBytes": item.read_bytes,
                    "writeBytes": item.write_bytes,
                    "ports": list(item.listening_ports),
                }
                for item in resources.processes
            ],
        }

    @staticmethod
    def health_check(*, url: str) -> bool:
        """Check the local dashboard health endpoint over HTTP.

        Args:
            url: Registered dashboard URL.

        Returns:
            Whether the dashboard responds successfully.

        """
        try:
            parsed: SplitResult = urlsplit(url=url)
        except ValueError:
            return False
        if parsed.scheme != "http":
            return False
        hostname: str | None = parsed.hostname
        if hostname is None:
            return False
        try:
            port: int = parsed.port or WebConstants.default_port
        except ValueError:
            return False
        connection: HTTPConnection = HTTPConnection(
            host=hostname,
            port=port,
            timeout=WebConstants.health_timeout_seconds,
        )
        try:
            connection.request(method="GET", url=WebConstants.health_path)
            response: HTTPResponse = connection.getresponse()
            return response.status == WebConstants.response_ok
        finally:
            connection.close()

    @staticmethod
    def same_origin(*, headers: Mapping[str, str]) -> bool:
        """Check that a browser request did not come from another site.

        Browsers attach ``Origin`` to cross-site requests and WebSocket
        handshakes; it must name the host the request was sent to.

        Args:
            headers: Request headers, lower-case keys.

        Returns:
            ``True`` when there is no ``Origin`` or it matches ``Host``.

        """
        origin: str | None = headers.get("origin")
        if not origin:
            return True
        return urlsplit(url=origin).netloc == headers.get("host", "")

    @staticmethod
    def console_destination(*, session_id: str, readonly: bool = True) -> str:
        """Return the console path for one district.

        Args:
            session_id: Session the console should open.
            readonly: Whether the console must prevent shell input.

        Returns:
            Console path carrying the session and access mode in its query.

        """
        values: dict[str, str] = {"session": session_id}
        if readonly:
            values["readonly"] = "1"
        query: str = urlencode(query=values)
        return f"/console?{query}"

    def application(self) -> FastAPI:
        """Build the FastAPI application.

        When pairing is active (``self.auth`` is set by :meth:`run`) every
        route except the static assets, ``/health``, pairing/Bowman handoff
        routes and ``/favicon.ico`` needs a paired browser's session cookie.

        Returns:
            Configured FastAPI application.

        """
        app: FastAPI = FastAPI(
            title="District Terminal Control Plane",
            docs_url=None,
            redoc_url=None,
            openapi_url=None,
        )
        app.mount(
            path="/assets",
            app=RevalidatedFiles(directory=self._assets),
            name="assets",
        )
        app.mount(
            path="/monitor-assets",
            app=RevalidatedFiles(directory=self._monitor_assets),
            name="monitor-assets",
        )
        guard: list[DependsMarker] = [Depends(dependency=self.require_session)]
        owner_guard: list[DependsMarker] = [
            Depends(dependency=self.require_owner),
        ]
        app.add_api_route(
            path="/",
            endpoint=self._index,
            methods=["GET"],
            response_model=None,
        )
        app.add_api_route(
            path="/console",
            endpoint=self._console,
            methods=["GET"],
            response_model=None,
        )
        app.add_api_route(
            path="/activity",
            endpoint=self._activity,
            methods=["GET"],
            response_model=None,
        )
        app.add_api_route(
            path=WebConstants.favicon_path,
            endpoint=self._favicon,
            methods=["GET"],
            response_model=None,
        )
        app.add_api_route(
            path=WebConstants.pair_path,
            endpoint=self._pair,
            methods=["GET"],
            response_model=None,
        )
        app.add_api_route(
            path=WebConstants.link_path,
            endpoint=self._bowman_link,
            methods=["GET"],
            response_model=None,
        )
        app.add_api_route(
            path="/api/invitations/{invitation_id}/redeem",
            endpoint=self.api.redeem_invitation,
            methods=["POST"],
            response_model=None,
        )
        app.add_api_route(
            path="/api/tunnel/v1/{session_id}/command",
            endpoint=self.api.tunnel_command,
            methods=["POST"],
            response_model=None,
        )
        app.add_api_route(
            path="/district/invitation/v1/{invitation_id}",
            endpoint=self._public_invitation,
            methods=["GET"],
            response_model=None,
        )
        app.add_api_route(
            path="/pair-probe",
            endpoint=self._pair_probe,
            methods=["GET"],
            response_model=None,
        )
        app.add_api_route(
            path="/district/session/v1/{session}",
            endpoint=self._public_session,
            methods=["GET"],
            response_model=None,
        )
        app.add_api_route(
            path="/district/session/v1/{session}/history",
            endpoint=self._canonical_history,
            methods=["GET"],
            response_model=None,
        )
        app.add_api_route(
            path=(
                "/district/session/v1/{session}/history/{command_id}/"
                "line/{line}"
            ),
            endpoint=self._canonical_history_line,
            methods=["GET"],
            response_model=None,
        )
        app.add_api_route(
            path="/district/session/v1/{session}/metrics",
            endpoint=self._canonical_metrics,
            methods=["GET"],
            response_model=None,
        )
        app.add_api_route(
            path="/pair-approval",
            endpoint=self._pair_approval,
            methods=["GET"],
            response_model=None,
        )
        app.add_api_route(
            path="/passkey/register",
            endpoint=self._passkey_register,
            methods=["POST"],
            response_model=None,
        )
        app.add_api_route(
            path="/passkey/enroll",
            endpoint=self._passkey_enroll,
            methods=["GET"],
            response_model=None,
        )
        app.add_api_route(
            path="/passkey/authenticate",
            endpoint=self._passkey_authenticate,
            methods=["POST"],
            response_model=None,
        )
        app.add_api_route(
            path="/health",
            endpoint=self._health,
            methods=["GET"],
        )
        app.add_api_route(
            path="/api/sessions/{session_id}/transcript",
            endpoint=self.transcript,
            methods=["GET"],
            dependencies=guard,
            response_model=None,
        )
        app.add_api_route(
            path="/api/sessions/{session_id}/observers",
            endpoint=self.observers,
            methods=["GET"],
            dependencies=guard,
            response_model=None,
        )
        app.add_api_route(
            path="/api/sessions/{session_id}/exec",
            endpoint=self.execute,
            methods=["POST"],
            dependencies=owner_guard,
        )
        app.add_api_route(
            path="/api/sessions/{session_id}/send",
            endpoint=self.send,
            methods=["POST"],
            dependencies=owner_guard,
        )
        app.add_api_route(
            path="/api/sessions/{session_id}/{action}",
            endpoint=self.action,
            methods=["POST"],
            dependencies=owner_guard,
        )
        app.add_api_route(
            path="/api/host",
            endpoint=self.api.host,
            methods=["GET"],
            dependencies=guard,
            response_model=None,
        )
        app.add_api_route(
            path="/api/activity/capabilities",
            endpoint=self.activity.capabilities,
            methods=["GET"],
            dependencies=guard,
            response_model=None,
        )
        app.add_api_route(
            path="/api/activity/tree",
            endpoint=self.activity.tree,
            methods=["GET"],
            dependencies=guard,
            response_model=None,
        )
        app.add_api_route(
            path="/api/activity/series",
            endpoint=self.activity.series,
            methods=["GET"],
            dependencies=guard,
            response_model=None,
        )
        app.add_api_route(
            path="/api/activity/io",
            endpoint=self.activity.io,
            methods=["GET"],
            dependencies=owner_guard,
            response_model=None,
        )
        for path, endpoint, methods in (
            ("/api/commands", self.api.catalog, ["GET"]),
            ("/api/commands/{name}", self.api.run_command, ["POST"]),
            ("/api/uris", self.api.list_uris, ["GET"]),
            ("/api/uris", self.api.create_uri, ["POST"]),
            ("/api/uris/redeem", self.api.redeem_uri, ["POST"]),
            ("/api/uris/{uri_id}/qr", self.api.uri_qr, ["GET"]),
            ("/api/uris/{uri_id}/run", self.api.run_uri, ["POST"]),
            ("/api/uris/{uri_id}/revoke", self.api.revoke_uri, ["POST"]),
            ("/api/authorizations", self.api.observer_authorizations, ["GET"]),
            (
                "/api/authorizations/{authorization_id}/revoke",
                self.api.revoke_observer_authorization,
                ["POST"],
            ),
        ):
            app.add_api_route(
                path=path,
                endpoint=endpoint,
                methods=methods,
                dependencies=owner_guard,
                response_model=None,
            )
        app.add_api_route(
            path="/mcp/dashboard",
            endpoint=self._mcp_dashboard,
            methods=["GET"],
            dependencies=owner_guard,
            response_model=None,
        )
        for path, endpoint, methods in (
            ("/mcp", self.mcp.post, ["POST"]),
            ("/mcp", self.mcp.get, ["GET"]),
            ("/mcp", self.mcp.delete, ["DELETE"]),
            ("/mcp/metrics", self.mcp.metrics, ["GET"]),
            ("/api/mcp/stats", self.mcp.stats, ["GET"]),
            ("/api/mcp/history", self.mcp.history, ["GET"]),
        ):
            app.add_api_route(
                path=path,
                endpoint=endpoint,
                methods=methods,
                response_model=None,
            )
        app.add_api_websocket_route(
            path="/ws",
            endpoint=self._websocket_endpoint,
        )
        app.add_api_websocket_route(
            path="/ws/activity",
            endpoint=self._websocket_endpoint,
        )
        return app

    def authorized(
        self,
        *,
        headers: Mapping[str, str],
        cookies: Mapping[str, str],
    ) -> bool:
        """Decide whether a request belongs to a paired device.

        Args:
            headers: Request headers, lower-case keys.
            cookies: Request cookies.

        Returns:
            ``True`` when pairing is off, or the session cookie is valid
            and the request is not cross-site.

        """
        if self.auth is None:
            return True
        cookie: str | None = cookies.get(PairingConstants.cookie)
        observer_cookie: str | None = cookies.get(WebConstants.observer_cookie)
        if observer_cookie is not None:
            return (
                self.same_origin(headers=headers)
                and ObserverAuthorizationStore(home=self._home).get(
                    token=observer_cookie,
                )
                is not None
            )
        return self.same_origin(headers=headers) and (
            self.auth.valid_session(cookie=cookie)
            or self.auth.viewer_session(cookie=cookie) is not None
        )

    def viewer_session(self, *, cookies: Mapping[str, str]) -> str | None:
        """Return the district bound to a read-only browser credential.

        Args:
            cookies: Request cookies.

        Returns:
            Bound session id, or ``None`` for owner/unpaired requests.

        """
        if self.auth is None:
            return None
        observer_cookie: str | None = cookies.get(WebConstants.observer_cookie)
        if observer_cookie is not None:
            authorization: ObserverAuthorization | None = (
                ObserverAuthorizationStore(home=self._home).get(
                    token=observer_cookie,
                )
            )
            return None if authorization is None else authorization.session_id
        return self.auth.viewer_session(
            cookie=cookies.get(PairingConstants.cookie),
        )

    def mcp_access(
        self,
        *,
        headers: Mapping[str, str],
        cookies: Mapping[str, str],
    ) -> str:
        """Decide whether a request may use the MCP endpoint.

        The endpoint can run shell commands, so it needs full owner
        control: an owner session cookie, or that same signed value sent
        as ``Authorization: Bearer`` by a client with no cookie jar. A
        view-only credential is refused. A cross-site ``Origin`` is
        refused for every credential.

        Args:
            headers: Request headers, lower-case keys.
            cookies: Request cookies.

        Returns:
            An empty string when allowed, otherwise ``unauthorized``,
            ``forbidden`` or ``view_only``.

        """
        if self.auth is None:
            return ""
        if not self.same_origin(headers=headers):
            return "forbidden"
        scheme, _, token = headers.get("authorization", "").partition(" ")
        if scheme.lower() == "bearer" and token.strip():
            return (
                ""
                if self.auth.valid_session(cookie=token.strip())
                else "unauthorized"
            )
        if self.auth.valid_session(
            cookie=cookies.get(PairingConstants.cookie),
        ):
            return ""
        if self.authorized(headers=headers, cookies=cookies):
            return "view_only"
        return "unauthorized"

    async def require_session(self, request: Request) -> None:
        """Reject API calls from devices that are not paired.

        Args:
            request: Incoming request.

        Raises:
            HTTPException: With 401 when there is no valid session, or 403
                for a cross-site request.

        """
        if self.auth is None:
            return
        if not self.same_origin(headers=request.headers):
            raise HTTPException(
                status_code=WebConstants.forbidden,
                detail="Cross-origin request refused",
            )
        if not self.authorized(
            headers=request.headers,
            cookies=request.cookies,
        ):
            raise HTTPException(
                status_code=WebConstants.unauthorized,
                detail="Pair this device first",
            )

    async def require_owner(self, request: Request) -> None:
        """Reject control requests from unpaired or view-only devices.

        Args:
            request: Incoming request.

        Raises:
            HTTPException: With 401/403 when full local control is absent.

        """
        await self.require_session(request=request)
        if self.auth is not None and not self.auth.valid_session(
            cookie=request.cookies.get(PairingConstants.cookie),
        ):
            raise HTTPException(
                status_code=WebConstants.forbidden,
                detail="This shared session is view only",
            )

    def run(
        self,
        *,
        host: str,
        port: int,
        browser: bool = True,
        exposure: Exposure | None = None,
        pairing: WebPairing | None = None,
    ) -> int:
        """Reuse a healthy server or run the singleton web server.

        Every device must be paired before it can use the console: the
        browser opened here receives a one-time local link, and ``lan``
        additionally listens on the host's local network and prints a QR
        code that pairs a phone on that network.

        Args:
            host: Host.
            port: Port.
            browser: Whether to open a browser.
            exposure: Public-exposure choices; ``direct`` (or the
                ``[tool.charter]`` settings) when omitted.
            pairing: LAN and shortened-link presentation choices.

        Returns:
            Process exit code.

        Raises:
            ValueError: When the host is not a loopback host.
            ExposureError: When the selected charter backend fails.
            PairingUnavailableError: When ``lan`` is requested but the host
                has no local network to listen on.

        """
        selected_pairing: WebPairing = pairing or WebPairing()
        if host not in WebConstants.loopback_hosts:
            msg: str = (
                "District Terminal web dashboard only accepts loopback hosts. "
                "Use --qr to listen on the local network."
            )
            raise ValueError(msg)
        auth: PairingAuth = PairingAuth.for_home(home=self._home)
        self.auth = auth
        existing: str | None = self.running_url()
        if existing is not None and not self._retire_previous():
            return self._reuse(
                existing=existing,
                browser=browser,
                lan=selected_pairing.lan,
                short=selected_pairing.short,
                session_id=selected_pairing.session_id,
            )
        address: LanAddress | None = self._lan_address(
            lan=selected_pairing.lan,
        )
        route_port: int = fixed_port(exposure=exposure)
        requested: int = route_port or port
        selected_port: int = self.port(
            host=host,
            requested=(
                requested
                if route_port or requested <= 0
                else self.takeover.free_port(
                    hosts=(
                        (host,) if address is None else (host, address.address)
                    ),
                    preferred=requested,
                )
            ),
        )
        endpoint: PublicEndpoint | None = open_exposure(
            port=selected_port,
            exposure=exposure,
        )
        lan_url: str | None = (
            None
            if address is None
            else f"http://{address.address}:{selected_port}/"
        )
        self._advertise(endpoint=endpoint, lan_url=lan_url)
        watch: ExposureWatch | None = (
            None
            if endpoint is None
            else self._watch(
                endpoint=endpoint,
                lan_url=lan_url,
                port=selected_port,
                exposure=exposure,
            )
        )
        url_host: str = (
            WebConstants.default_host
            if host in {WebConstants.local_host, "::"}
            else host
        )
        url: str = f"http://{url_host}:{selected_port}/"
        pid: int = getpid()
        identity: ProcessIdentity = ProcessIdentity.capture(pid=pid)
        self.database.set_web_server(
            pid=pid,
            started_token=identity.started_token,
            host=host if address is None else address.address,
            port=selected_port,
            url=url,
        )
        if endpoint is not None:
            _ = stdout.write(f"Public URL: {endpoint.url}\n")
        if address is not None:
            self._announce(
                link=self.pair_link(
                    base=f"http://{address.address}:{selected_port}/",
                    kind=PairingKind.lan,
                    session_id=selected_pairing.session_id,
                ),
            )
        if browser:
            _ = open_browser(
                url=self.pair_link(
                    base=url,
                    kind=PairingKind.local,
                    session_id=selected_pairing.session_id,
                ),
                new=2,
            )
        self.lan_policy = (
            None if address is None else lan_policy(addresses=[address])
        )
        served: ASGIApp = (
            self.application()
            if address is None
            else vouched(app=self.application(), address=address)
        )
        config: Config = Config(
            app=served,
            host=host,
            port=selected_port,
            log_level="warning",
            proxy_headers=False,
        )
        server: Server = Server(config=config)
        sockets: list[socket] = (
            []
            if address is None
            else self._sockets(host=host, address=address, port=selected_port)
        )
        if watch is not None:
            watch.start()
        try:
            if sockets:
                server.run(sockets=sockets)
            else:
                server.run()
        finally:
            for bound in sockets:
                bound.close()
            if watch is not None:
                watch.close()
                watch.endpoint.charter.close()
            clear_base(home=self._home)
            self.database.clear_web_server()
        return 0

    def pair_link(
        self,
        *,
        base: str,
        kind: PairingKind,
        session_id: str = "",
        short: bool = False,
    ) -> str:
        """Compose a one-time link that pairs the device that opens it.

        Args:
            base: Origin the link points at, with a trailing slash.
            kind: ``local`` for a browser on this computer, ``lan`` for a
                phone on the same network.
            session_id: Optional district to open in constrained view mode.
            short: Emit a ``district://s/<code>`` short pairing link.

        Returns:
            A Bowman web presentation of the pairing request.

        """
        auth: PairingAuth = cast(typ="PairingAuth", val=self.auth)
        link: str = self.links.pairing(
            base=base,
            pairing_token=auth.mint(kind=kind),
            pairing_kind=kind,
            qr=kind is PairingKind.lan,
            short=short,
        ).value
        if session_id == "":
            return link
        separator: str = "&" if "?" in link else "?"
        return f"{link}{separator}{urlencode(query={'session': session_id})}"

    def mobile_console_link(self, session_id: str) -> str:
        """Mint a one-use browser link that opens one shell read-only.

        Args:
            session_id: Live district to watch.

        Returns:
            Phone-reachable LAN Bowman presentation.

        Raises:
            PairingUnavailableError: When the server is loopback-only.

        """
        _ = self._entry(session_id=session_id)
        record: tuple[int, str, str, int, str] | None = (
            self.database.web_server()
        )
        if record is None or record[2] in WebConstants.loopback_hosts:
            msg: str = (
                "Phone sharing needs a reachable dashboard. Restart it "
                "with `district --web --qr`."
            )
            raise PairingUnavailableError(msg)
        return self.pair_link(
            base=f"http://{record[2]}:{record[3]}/",
            kind=PairingKind.lan,
            session_id=session_id,
        )

    def running_url(self) -> str | None:
        """Return the validated singleton server URL when healthy.

        Returns:
            Valid running dashboard URL, if available.

        """
        record: tuple[int, str, str, int, str] | None = (
            self.database.web_server()
        )
        if record is None:
            return None
        pid, token, _, _, url = record
        try:
            identity: ProcessIdentity = ProcessIdentity.capture(pid=pid)
            if token and identity.started_token != token:
                self.database.clear_web_server()
                return None
            if self.health_check(url=url):
                return url
        except OSError:
            pass
        self.database.clear_web_server()
        return None

    def payload(self) -> str:
        """Serialize live sessions, history, and activity for delivery.

        Returns:
            Serialized dashboard payload.

        """
        entries: tuple[SessionEntry, ...] = self.service.list_entries()
        live_ids: set[str] = {entry.id for entry in entries}
        for stale in tuple(key for key in self.history if key not in live_ids):
            del self.history[stale]
        sessions: list[dict[str, JsonValue]] = []
        for entry in entries:
            session: dict[str, JsonValue] = self.session_payload(entry=entry)
            history: dict[str, list[float]] = self._record(
                entry_id=entry.id,
                cpu=cast(typ="float", val=session["cpuPercent"]),
                rss=cast(typ="float", val=session["rssBytes"]),
            )
            session["cpuHistory"] = cast(typ="JsonValue", val=history["cpu"])
            session["rssHistory"] = cast(typ="JsonValue", val=history["rss"])
            sessions.append(session)
        return dumps(
            obj={
                "sessions": sessions,
                "server": self._server_payload(mode="LIVE"),
                "totals": self._totals(sessions=sessions),
                "events": self._recent_events(),
                "commands": self._recent_commands(),
            },
            separators=(",", ":"),
        )

    async def transcript(self, session_id: str, request: Request) -> Response:
        """Return a session's recent commands with their output.

        Hook-backed sessions have no terminal pane to mirror, so the console
        shows what they ran instead. The output is read on request rather
        than carried in every live update.

        Args:
            session_id: Session identifier; one that has ended still answers.
            request: Request carrying the paired browser credential.

        Returns:
            The newest commands, oldest first, and whether the privacy
            policy saves their output at all.

        Raises:
            HTTPException: When the viewer is paired to another session.

        """
        viewer: str | None = self.viewer_session(cookies=request.cookies)
        if viewer is not None and viewer != session_id:
            raise HTTPException(
                status_code=WebConstants.forbidden,
                detail="This share is bound to another session",
            )
        rows: tuple[str, ...] = await to_thread(
            self.database.command_transcript,
            session_id=session_id,
            limit=WebConstants.transcript_limit,
        )
        return JSONResponse(
            content={
                "session": session_id,
                "persistOutput": PrivacyPolicy.load(
                    home=self._home,
                ).persist_output,
                "commands": [loads(s=row) for row in rows],
            },
            headers={"Cache-Control": "no-store"},
        )

    async def observers(
        self,
        session_id: str,
        request: Request,
    ) -> dict[str, JsonValue]:
        """Return current non-agent observer presence for one session.

        Args:
            session_id: Session whose observers are counted.
            request: HTTP request carrying the ``excluding`` parameter.

        Returns:
            Session identifier and live observer count.

        """
        _ = self._entry(session_id=session_id)
        excluding: str = request.query_params.get("excluding", "")
        count: int = await to_thread(
            self.database.observer_count,
            session_id=session_id,
            lease_seconds=self.idle_policy.observer_lease_seconds,
            excluding=excluding,
        )
        return {"session": session_id, "observers": count}

    async def execute(
        self,
        session_id: str,
        request: Request,
    ) -> dict[str, JsonValue]:
        """Run one shell command inside a session from the dashboard.

        Args:
            session_id: Session identifier.
            request: HTTP request carrying the JSON body.

        Returns:
            Captured output and exit status.

        Raises:
            HTTPException: On invalid input, unknown session, or timeout.

        """
        _ = self._entry(session_id=session_id)
        body: JsonValue = cast(typ="JsonValue", val=await request.json())
        command_value: JsonValue = (
            body.get("command", "") if isinstance(body, dict) else ""
        )
        command: str = command_value if isinstance(command_value, str) else ""
        if not command.strip():
            raise HTTPException(status_code=400, detail="Command is required")
        try:
            result: ExecResult = self.service.execute(
                session_id=session_id,
                command=command.strip(),
            )
        except KeyError as error:
            raise HTTPException(
                status_code=404,
                detail="Session ended during execution",
            ) from error
        except TimeoutError as error:
            raise HTTPException(
                status_code=504,
                detail="Command timed out",
            ) from error
        return {
            "status": "ok",
            "session": session_id,
            "output": result.output,
            "exitStatus": result.exit_status,
        }

    async def send(
        self,
        session_id: str,
        request: Request,
    ) -> dict[str, JsonValue]:
        """Inject literal text and key presses into a session pane.

        Args:
            session_id: Session identifier.
            request: HTTP request carrying the JSON body.

        Returns:
            Send acknowledgement.

        Raises:
            HTTPException: On invalid input, unknown session, or backend
                rejection.

        """
        _ = self._entry(session_id=session_id)
        body: JsonValue = cast(typ="JsonValue", val=await request.json())
        mapping: dict[str, JsonValue] = body if isinstance(body, dict) else {}
        text_value: JsonValue = mapping.get("text", "")
        if not isinstance(text_value, str):
            raise HTTPException(
                status_code=400,
                detail="'text' must be a string",
            )
        key_value: JsonValue = mapping.get("key", "")
        if not isinstance(key_value, str):
            raise HTTPException(
                status_code=400,
                detail="'key' must be a string",
            )
        enter_value: JsonValue | None = mapping.get("enter")
        if enter_value is not None and not isinstance(enter_value, bool):
            raise HTTPException(
                status_code=400,
                detail="'enter' must be a boolean",
            )
        keys: list[str] = [key_value] if key_value else []
        if bool(text_value) if enter_value is None else enter_value:
            keys.append("Enter")
        if not text_value and not keys:
            raise HTTPException(
                status_code=400,
                detail="Provide 'text', 'key' or 'enter'",
            )
        try:
            self.service.send(
                session_id=session_id,
                text=text_value,
                keys=tuple(keys),
            )
        except KeyError as error:
            raise HTTPException(
                status_code=404,
                detail="Session ended",
            ) from error
        except ValueError as error:
            raise HTTPException(
                status_code=400,
                detail=str(object=error),
            ) from error
        except (RuntimeError, CalledProcessError, OSError) as error:
            raise HTTPException(
                status_code=502,
                detail="Backend rejected input",
            ) from error
        return {"status": "ok", "session": session_id}

    async def action(self, session_id: str, action: str) -> dict[str, str]:
        """Handle a dashboard session action.

        Args:
            session_id: Session identifier.
            action: Requested action.

        Returns:
            Action result.

        Raises:
            HTTPException: If the session or action is invalid.

        """
        entry: SessionEntry = self._entry(session_id=session_id)
        if action == "kill":
            self.service.kill(session_id=session_id)
            return {"status": "killed", "session": session_id}
        commands: dict[str, str] = {
            "attach": f"district {session_id}",
            "view": f"district --view {session_id}",
            "history": f"district --history {session_id}",
        }
        command: str | None = commands.get(action)
        if command is None:
            raise HTTPException(status_code=400, detail="Unsupported action")
        if action == "attach" and not entry.reconnectable:
            raise HTTPException(
                status_code=409,
                detail="Session is not reconnectable",
            )
        return {"status": "command", "command": command}

    def asset_version(self) -> str:
        """Fingerprint the web assets by name, size and modification time.

        Returns:
            A short hex string that changes whenever an asset changes.

        """
        parts: list[str] = []
        for root in (self._assets, self._monitor_assets):
            for path in sorted(root.rglob(pattern="*")):
                if path.is_file():
                    info: stat_result = path.stat()
                    parts.append(
                        f"{root.name}/{path.relative_to(root)}"
                        f":{info.st_size}:{info.st_mtime_ns}",
                    )
        digest: str = sha256(data="|".join(parts).encode()).hexdigest()
        return digest[: WebConstants.version_length]

    @staticmethod
    def _lan_address(*, lan: bool) -> LanAddress | None:
        """Pick the network address a phone would use, when LAN is on.

        Args:
            lan: Whether LAN pairing was requested.

        Returns:
            The host's address on its local network, or ``None`` when LAN
            pairing is off.

        Raises:
            PairingUnavailableError: When LAN pairing is on but the host is
                not on a private network.

        """
        if not lan:
            return None
        address: LanAddress | None = LanNetwork.primary()
        if address is None:
            msg: str = (
                "This computer is not on a private network (Wi-Fi or "
                "Ethernet), so a phone cannot reach it. Connect and retry."
            )
            raise PairingUnavailableError(msg)
        return address

    @staticmethod
    def _sockets(*, host: str, address: LanAddress, port: int) -> list[socket]:
        """Bind the loopback address and the LAN address, nothing wider.

        The loopback listener serves the local browser and any charter agent;
        the LAN listener serves paired phones. No wildcard address is bound,
        so other interfaces (VPNs, bridges) are not exposed.

        Args:
            host: Loopback host.
            address: The host's LAN address.
            port: Port to bind on both addresses.

        Returns:
            The bound sockets.

        """
        bound: list[socket] = []
        for where in (host, address.address):
            listener: socket = socket(family=AF_INET, type=SOCK_STREAM)
            listener.setsockopt(SOL_SOCKET, SO_REUSEADDR, 1)
            listener.bind((where, port))
            bound.append(listener)
        return bound

    @staticmethod
    def _totals(
        *,
        sessions: list[dict[str, JsonValue]],
    ) -> dict[str, JsonValue]:
        """Aggregate session counts and resource consumption.

        Args:
            sessions: Serialized session payloads.

        Returns:
            Aggregate dashboard totals.

        """
        states: list[str] = [
            str(object=session["state"]) for session in sessions
        ]
        return {
            "sessions": len(sessions),
            "active": sum(state not in {"IDLE", "DEAD"} for state in states),
            "idle": states.count("IDLE"),
            "dead": states.count("DEAD"),
            "cpuPercent": round(
                number=sum(
                    cast(typ="float", val=session["cpuPercent"])
                    for session in sessions
                ),
                ndigits=1,
            ),
            "rssBytes": sum(
                cast(typ="int", val=session["rssBytes"])
                for session in sessions
            ),
            "processes": sum(
                cast(typ="int", val=session["processCount"])
                for session in sessions
            ),
            "clients": sum(
                cast(typ="int", val=session["clients"]) for session in sessions
            ),
        }

    @staticmethod
    def _private(*, response: Response) -> Response:
        """Keep a pairing response out of caches and referrers.

        Args:
            response: The response to harden.

        Returns:
            The same response.

        """
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @staticmethod
    async def _favicon() -> Response:
        """Answer the icon every browser requests unprompted.

        The control plane ships no icon, and an empty answer keeps the
        browser console free of a 404 on every page load.

        Returns:
            An empty ``204 No Content`` response.

        """
        return Response(status_code=WebConstants.no_content)

    @staticmethod
    def _passkey_identity(*, request: Request) -> tuple[str, str] | None:
        """Return a stable WebAuthn RP and origin for an HTTPS request.

        Args:
            request: Incoming browser request to derive identity from.

        Returns:
            ``(rp_id, origin)`` pair, or ``None`` when the request is not
            HTTPS and not loopback.

        """
        forwarded_host: str = request.headers.get("x-forwarded-host", "")
        host: str = forwarded_host.split(sep=",", maxsplit=1)[0].strip()
        if not host:
            host = request.headers.get("host", "").strip()
        parsed: SplitResult = urlsplit(url=f"//{host}")
        if not parsed.hostname:
            return None
        forwarded_proto: str = request.headers.get(
            "x-forwarded-proto",
            request.url.scheme,
        )
        scheme: str = forwarded_proto.split(sep=",", maxsplit=1)[0].strip()
        if (
            scheme != "https"
            and parsed.hostname not in WebConstants.loopback_hosts
        ):
            return None
        origin: str = f"{scheme}://{host}"
        return parsed.hostname, origin

    @staticmethod
    def _wants_json(*, request: Request) -> bool:
        """Return whether a canonical GET requests its data representation.

        Args:
            request: Incoming canonical request.

        Returns:
            Whether the request asks for a JSON response.

        """
        return (
            "json" in request.query_params
            or "application/json" in request.headers.get("accept", "")
        )

    @staticmethod
    def _set_observer_cookie(
        *,
        response: Response,
        request: Request,
        authorization: ObserverAuthorization,
    ) -> None:
        """Attach one server-revalidated observer credential.

        Args:
            response: Response the cookie is written to.
            request: Incoming request used to detect HTTPS transport.
            authorization: Issued observer grant holding the credential.

        """
        response.set_cookie(
            key=WebConstants.observer_cookie,
            value=authorization.token,
            max_age=max(
                1,
                int(
                    (
                        authorization.expires_at - datetime.now(tz=UTC)
                    ).total_seconds(),
                ),
            ),
            httponly=True,
            samesite="lax",
            secure=request.headers.get("x-forwarded-proto") == "https",
            path="/",
        )

    def _advertise(
        self,
        *,
        endpoint: PublicEndpoint | None,
        lan_url: str | None,
    ) -> None:
        """Record the public route that session links are built from.

        Args:
            endpoint: The running public endpoint, or ``None`` for none.
            lan_url: The host's local-network origin, when it has one.

        """
        self.public_url = (
            endpoint.charter_url.rstrip("/") if endpoint is not None else None
        )
        if self.public_url is not None and lan_url is not None:
            publish_base(home=self._home, url=self.public_url, lan_url=lan_url)
        else:
            clear_base(home=self._home)

    def _watch(
        self,
        *,
        endpoint: PublicEndpoint,
        lan_url: str | None,
        port: int,
        exposure: Exposure | None,
    ) -> ExposureWatch:
        """Build the watchdog that keeps the public route truthful.

        While the route is down no public link is advertised, so QR codes
        and short links never point at a dead URL; when it is reopened the
        new route is advertised and announced.

        Args:
            endpoint: The endpoint that was just advertised.
            lan_url: The host's local-network origin, when it has one.
            port: Local port the dashboard listens on.
            exposure: Resolved exposure choices used to reopen it.

        Returns:
            The watchdog; the caller starts and closes it.

        """
        host_id: str = IdentityStore(home=self._home).host_id()

        def publish(opened: PublicEndpoint) -> None:
            """Advertise a recovered or reopened route.

            Args:
                opened: The endpoint that answers again.

            """
            self._advertise(endpoint=opened, lan_url=lan_url)
            _ = stdout.write(f"Public URL: {opened.url}\n")

        def reopen() -> PublicEndpoint:
            """Open the exposure again.

            Returns:
                A fresh endpoint.

            Raises:
                ExposureError: When no endpoint could be opened.

            """
            fresh: PublicEndpoint | None = open_exposure(
                port=port,
                exposure=exposure,
            )
            if fresh is None:
                msg: str = "the exposure backend opened no endpoint"
                raise ExposureError(msg)
            return fresh

        return ExposureWatch(
            endpoint=endpoint,
            reopen=reopen,
            publish=publish,
            withdraw=lambda: self._advertise(endpoint=None, lan_url=lan_url),
            probe=lambda url: public_route_answers(
                url=url,
                host_id=host_id,
                timeout=5.0,
            ),
        )

    def _retire_previous(self) -> bool:
        """End the previous District web server, leaving shells running.

        Shells are not children of the web server, so the replacement
        serves them from the shared database as soon as it starts.

        Returns:
            ``True`` when the previous server was District and has ended.

        """
        record: tuple[int, str, str, int, str] | None = (
            self.database.web_server()
        )
        if record is None or self.takeover.retire(pid=record[0]) is None:
            return False
        self.database.clear_web_server()
        _ = stderr.write(
            f"district --web: replaced the previous server (pid {record[0]})"
            " and kept its shells.\n",
        )
        return True

    def _reuse(
        self,
        *,
        existing: str,
        browser: bool,
        lan: bool,
        short: bool = False,
        session_id: str = "",
    ) -> int:
        """Use the dashboard that is already running.

        Pairing links are signed with the shared key, so this process can
        mint them for the running server without talking to it.

        Args:
            existing: Base URL of the running dashboard.
            browser: Whether to open a browser.
            short: Emit a ``district://s/<code>`` short pairing link.
            lan: Whether a phone pairing QR code was requested.
            session_id: Optional shell that constrains the phone to viewing.

        Returns:
            Process exit code.

        """
        record: tuple[int, str, str, int, str] | None = (
            self.database.web_server()
        )
        if lan:
            if record is None or record[2] in WebConstants.loopback_hosts:
                _ = stderr.write(
                    dedent(
                        text=(
                            "    district --web: the running dashboard listens"
                            " on loopback only. Stop it, then run `district"
                            " --web --qr`.\n"
                            "    "
                        ),
                    ),
                )
                return 1
            self._announce(
                link=self.pair_link(
                    base=f"http://{record[2]}:{record[3]}/",
                    kind=PairingKind.lan,
                    session_id=session_id,
                    short=short,
                ),
            )
            return 0
        if browser:
            _ = open_browser(
                url=self.pair_link(
                    base=existing,
                    kind=PairingKind.local,
                    session_id=session_id,
                ),
                new=2,
            )
        return 0

    def _announce(self, *, link: str) -> None:
        """Print the pairing QR code with its link beside it.

        Args:
            link: The one-time LAN pairing link.

        """
        minutes: int = int(PairingConstants.pairing_seconds // 60)
        headline: list[str] = [
            "District Terminal remote console",
            "Scan with your phone's camera.",
            "Works only on the same Wi-Fi/LAN as this computer.",
            f"One use, valid for {minutes} minutes.",
        ]
        if self.public_url is not None:
            headline.append(f"Away from this network, use {self.public_url}")
        _ = stdout.write(
            PairingBanner.render(
                url=link,
                headline=headline,
                columns=get_terminal_size(fallback=(100, 24)).columns,
                color=stdout.isatty() and "NO_COLOR" not in environ,
            ),
        )

    def _idle_payload(self) -> str:
        """Serialize the idle dashboard state.

        Returns:
            Serialized idle payload.

        """
        return dumps(
            obj={
                "sessions": [],
                "server": self._server_payload(mode="IDLE"),
                "totals": self._totals(sessions=[]),
                "events": self._recent_events(),
                "commands": self._recent_commands(),
            },
            separators=(",", ":"),
        )

    def _server_payload(self, *, mode: str) -> dict[str, JsonValue]:
        """Serialize server identity and liveness metadata.

        Args:
            mode: Sampling mode.

        Returns:
            Server metadata payload.

        """
        return {
            "mode": mode,
            "consumers": self.consumers,
            "version": Product.version,
            "pid": getpid(),
            "startedAt": self._started_stamp,
            "uptimeSeconds": round(
                number=monotonic() - self._started_at,
                ndigits=1,
            ),
            "sampleMs": int(WebConstants.refresh_seconds * 1000),
        }

    def _recent_events(self) -> list[JsonValue]:
        """Return the newest persisted observability events.

        Returns:
            Parsed event payloads, oldest first.

        """
        return [
            cast(typ="JsonValue", val=loads(s=row))
            for row in self.database.event_json()[-WebConstants.event_limit :]
        ]

    def _recent_commands(self) -> list[JsonValue]:
        """Return the newest persisted command records.

        Returns:
            Parsed command payloads, oldest first.

        """
        return [
            cast(typ="JsonValue", val=loads(s=row))
            for row in self.database.command_json()[
                -WebConstants.command_limit :
            ]
        ]

    def _record(
        self,
        *,
        entry_id: str,
        cpu: float,
        rss: float,
    ) -> dict[str, list[float]]:
        """Append one sample to the per-session metric history.

        Args:
            entry_id: Session identifier.
            cpu: CPU percent sample.
            rss: RSS byte sample.

        Returns:
            Metric history arrays for the session.

        """
        history: dict[str, deque[float]] = self.history.setdefault(
            entry_id,
            {
                "cpu": deque(maxlen=WebConstants.history_limit),
                "rss": deque(maxlen=WebConstants.history_limit),
            },
        )
        history["cpu"].append(cpu)
        history["rss"].append(rss)
        return {"cpu": list(history["cpu"]), "rss": list(history["rss"])}

    def _uri_registry(self, *, commands: DistrictCommands) -> UriRegistry:
        """Build the URI registry, loading the Bowman package only now.

        Args:
            commands: The command layer URIs run through.

        Returns:
            The registry.

        """
        module: ModuleType = import_module(
            name=".uri_registry",
            package=__package__,
        )
        return cast(
            typ="UriRegistry",
            val=module.UriRegistry(
                commands=commands,
                home=self._home,
                clock=lambda: datetime.now(tz=UTC),
            ),
        )

    async def _index(self, request: Request) -> Response:
        """Return the dashboard document to a paired device.

        Args:
            request: Incoming request.

        Returns:
            The dashboard, or a page explaining how to pair.

        """
        if (
            moved := await self._lan_page(request=request, owner=True)
        ) is not None:
            return moved
        viewer: str | None = self.viewer_session(cookies=request.cookies)
        if viewer is not None:
            return RedirectResponse(
                url=self.console_destination(session_id=viewer),
                status_code=WebConstants.redirect,
            )
        return self._page(request=request, name="index.html")

    async def _console(self, request: Request) -> Response:
        """Return the full-screen console document to a paired device.

        Args:
            request: Incoming request.

        Returns:
            The console, or a page explaining how to pair.

        """
        if (
            moved := await self._lan_page(request=request, owner=False)
        ) is not None:
            return moved
        viewer: str | None = self.viewer_session(cookies=request.cookies)
        requested: str = request.query_params.get("session", "")
        if viewer is not None and requested != viewer:
            return RedirectResponse(
                url=self.console_destination(session_id=viewer),
                status_code=WebConstants.redirect,
            )
        return self._page(request=request, name="console.html")

    async def _activity(self, request: Request) -> Response:
        """Return the responsive process Activity workspace.

        Args:
            request: Incoming request.

        Returns:
            Authenticated Activity document.

        """
        return self._page(request=request, name="activity.html")

    async def _mcp_dashboard(self, request: Request) -> Response:
        """Return the MCP observability dashboard to the paired owner.

        Args:
            request: Incoming request.

        Returns:
            Authenticated MCP dashboard document.

        """
        return self._page(request=request, name="mcp.html")

    def _page(self, *, request: Request, name: str) -> Response:
        """Serve one HTML document, or the pairing page without a session.

        The document's asset links carry a version taken from the asset
        files, so a browser holding an older copy of a script fetches the new
        one instead of running it against the new markup.

        Args:
            request: Incoming request.
            name: File name inside the web assets.

        Returns:
            The document, or a page explaining how to pair.

        """
        if not self.authorized(
            headers=request.headers,
            cookies=request.cookies,
        ):
            return HTMLResponse(
                content=PairingPages.required,
                status_code=WebConstants.unauthorized,
            )
        source: Path = (
            self._monitor_assets if name == "mcp.html" else self._assets
        )
        document: str = (source / name).read_text(encoding="utf-8")
        version: str = self.asset_version()
        for prefix, assets in (
            ("/assets", WebConstants.versioned_assets),
            ("/monitor-assets", WebConstants.versioned_monitor_assets),
        ):
            for asset in assets:
                document = document.replace(
                    f'"{prefix}/{asset}"',
                    f'"{prefix}/{asset}?v={version}"',
                )
        return HTMLResponse(
            content=document,
            headers={"Cache-Control": "no-cache"},
        )

    async def _pair(
        self,
        request: Request,
        t: str | None = None,
        session: str | None = None,
    ) -> Response:
        """Exchange a one-time link for a signed-in browser.

        A loopback request already proves that the browser is on the District
        host, so it opens as the owner without relying on a one-time token.
        A ``lan`` token is accepted only from a device on the host's local
        network, and it then stays on that local address rather than going
        back out through the charter.

        Args:
            request: Incoming request.
            t: The token from the link.
            session: Optional district to open in read-only mode.

        Returns:
            A redirect into the console, or a page explaining the refusal.

        """
        auth: PairingAuth | None = self.auth
        if auth is None:
            return RedirectResponse(url="/", status_code=WebConstants.redirect)
        peer: PeerKind = LanNetwork.classify(
            peer=request.client.host if request.client else None,
        )
        if (
            peer is PeerKind.lan
            and self.lan_policy is not None
            and not verified_lan_request(
                request=request,
                policy=self.lan_policy,
            )
        ):
            peer = PeerKind.other
        local_owner: bool = peer is PeerKind.loopback
        allowed: set[PairingKind] = set()
        if peer is PeerKind.lan:
            allowed.add(PairingKind.lan)
        kind: PairingKind | None = PairingKind.local if local_owner else None
        if kind is None and t:
            kind = auth.redeem(token=t, kinds=frozenset(allowed))
        if kind is None:
            return self._private(
                response=HTMLResponse(
                    content=PairingPages.refused,
                    status_code=WebConstants.forbidden,
                ),
            )
        destination: str = "/"
        if session is not None:
            try:
                _ = self._entry(session_id=session)
            except HTTPException:
                if not local_owner:
                    return self._private(
                        response=HTMLResponse(
                            content=PairingPages.refused,
                            status_code=WebConstants.forbidden,
                        ),
                    )
            destination = (
                (f"/passkey/enroll?{urlencode(query={'session': session})}")
                if not local_owner and self._passkey_identity(request=request)
                else self.console_destination(
                    session_id=session,
                    readonly=not local_owner,
                )
            )
        return self._paired_redirect(
            request=request,
            auth=auth,
            destination=destination,
            session=session,
            local_owner=local_owner,
        )

    def _paired_redirect(
        self,
        *,
        request: Request,
        auth: PairingAuth,
        destination: str,
        session: str | None,
        local_owner: bool,
    ) -> Response:
        """Set owner or observer credentials on one pairing redirect.

        Args:
            request: Incoming pairing request.
            auth: Pairing credential minter.
            destination: Where the redirect sends the browser.
            session: District session being paired, or ``None`` for owner
                sign-in.
            local_owner: Whether the browser belongs to the local owner.

        Returns:
            The redirect carrying the session or observer cookie.

        """
        signed_in: RedirectResponse = RedirectResponse(
            url=destination,
            status_code=WebConstants.redirect,
        )
        owner_cookie: bool = local_owner or session is None
        session_id: str = session if session is not None else ""
        cookie_value: str = (
            auth.mint(kind=PairingKind.session)
            if owner_cookie
            else auth.mint_viewer(session_id=session_id)
        )
        signed_in.set_cookie(
            key=PairingConstants.cookie,
            value=cookie_value,
            max_age=int(
                PairingConstants.session_seconds
                if owner_cookie
                else PairingConstants.viewer_seconds,
            ),
            httponly=True,
            samesite="lax",
            secure=request.headers.get("x-forwarded-proto") == "https",
            path="/",
        )
        if not owner_cookie:
            authorization: ObserverAuthorization = self._issue_paired_observer(
                request=request,
                session_id=session_id,
            )
            self._set_observer_cookie(
                response=signed_in,
                request=request,
                authorization=authorization,
            )
        return self._private(response=signed_in)

    def _issue_paired_observer(
        self,
        *,
        request: Request,
        session_id: str,
    ) -> ObserverAuthorization:
        """Create the auditable grant behind a paired browser cookie.

        Args:
            request: Incoming pairing request used for fingerprinting.
            session_id: District session the observer may view.

        Returns:
            The persisted observer authorization.

        """
        fingerprint: ReceiverFingerprint = ReceiverFingerprint.from_http(
            peer="" if request.client is None else request.client.host,
            transport=request.url.scheme,
            headers=request.headers,
        )
        return ObserverAuthorizationStore(home=self._home).issue(
            request=ObserverAuthorizationRequest(
                session_id=session_id,
                observer="paired_browser",
                kind="web",
                invitation_id="",
                expires_at=datetime.fromtimestamp(
                    timestamp=(
                        datetime.now(tz=UTC).timestamp()
                        + PairingConstants.viewer_seconds
                    ),
                    tz=UTC,
                ),
                scopes={
                    "web": {
                        "mode": "lite",
                        "sessions": [session_id],
                        "surfaces": ["shell", "history", "metrics"],
                    },
                },
                fingerprint=fingerprint.as_json(),
            ),
        )

    async def _bowman_link(
        self,
        request: Request,
        token: str,
        session: str | None = None,
    ) -> Response:
        """Redeem a Bowman URL presentation through the pairing flow.

        Args:
            request: Incoming request used for proximity and cookie policy.
            token: URL-safe canonical request from the handoff path.
            session: Optional district deep link carried by the presentation.

        Returns:
            Pairing response or a private refusal page.

        """
        try:
            pairing_token: str = self.links.redeem_pairing(token=token)
        except (AuthorizationError, ValueError):
            return await self._pair(request=request, session=session)
        return await self._pair(
            request=request,
            t=pairing_token,
            session=session,
        )

    async def _shares_gateway(self, *, request: Request) -> bool:
        """Tell whether a tunnelled browser is on the host's own network.

        The browser's public address, as the tunnel reports it, is compared
        with the host's. The host's addresses are re-learned periodically,
        off the event loop, because providers rotate them. A match only
        selects the convenient LAN redirect; the LAN listener still checks
        the peer and redeems a one-time token itself.

        Args:
            request: Incoming public request.

        Returns:
            Whether both public addresses match.

        """
        client: str | None = request_public_address(
            headers=request.headers,
            direct_address=(
                "" if request.client is None else request.client.host
            ),
        )
        return client is not None and client in await to_thread(
            self.public_addresses.current,
        )

    def _lan_origin(self) -> str | None:
        """Return the address a device on the host's network can reach.

        Returns:
            The LAN origin with a trailing slash, or ``None`` when the
            dashboard listens only on loopback.

        """
        record: tuple[int, str, str, int, str] | None = (
            self.database.web_server()
        )
        if record is None or record[2] in WebConstants.loopback_hosts:
            return None
        return f"http://{record[2]}:{record[3]}/"

    async def _lan_page(
        self,
        *,
        request: Request,
        owner: bool,
    ) -> Response | None:
        """Move a signed-in tunnel visitor onto the host's LAN address.

        Only a browser that already holds a valid credential is moved, and
        the LAN link carries exactly that credential: an owner stays an
        owner and a viewer stays bound to its one session. A visitor with no
        credential is never given one here. ``?remote=1`` keeps the browser
        on the tunnel, for a network that isolates its devices from each
        other.

        Args:
            request: Incoming public request.
            owner: Whether an owner cookie may be moved; a console deep link
                belongs to its viewer only.

        Returns:
            A redirect to the LAN origin, or ``None`` to keep serving here.

        """
        auth: PairingAuth | None = self.auth
        origin: str | None = self._lan_origin()
        if (
            auth is None
            or origin is None
            or request.query_params.get("remote", "").lower() in {"1", "true"}
        ):
            return None
        viewer: str | None = self.viewer_session(cookies=request.cookies)
        signed_in_owner: bool = owner and auth.valid_session(
            cookie=request.cookies.get(PairingConstants.cookie),
        )
        if not (signed_in_owner or viewer is not None):
            return None
        if not await self._shares_gateway(request=request):
            return None
        return self._private(
            response=RedirectResponse(
                url=self.pair_link(
                    base=origin,
                    kind=PairingKind.lan,
                    session_id="" if signed_in_owner else viewer or "",
                ),
                status_code=WebConstants.temporary_redirect,
            ),
        )

    async def _pair_probe(
        self,
        request: Request,
        target: str,
        session: str,
    ) -> Response:
        """Redirect a public QR visit through the host's LAN listener.

        Args:
            request: Public browser request.
            target: Signed one-use LAN pairing presentation.
            session: District session requested by the phone.

        Returns:
            Static handoff page or a private refusal page.

        """
        parsed: SplitResult = urlsplit(url=target)
        record: tuple[int, str, str, int, str] | None = (
            self.database.web_server()
        )
        expected: str = "" if record is None else f"{record[2]}:{record[3]}"
        if parsed.scheme != "http" or parsed.netloc != expected:
            return self._private(
                response=HTMLResponse(
                    content=PairingPages.refused,
                    status_code=WebConstants.forbidden,
                ),
            )
        _ = self._entry(session_id=session)
        force_code: bool = request.query_params.get("code", "").lower() in {
            "1",
            "true",
        }
        if not force_code and await self._shares_gateway(request=request):
            return self._private(
                response=RedirectResponse(
                    url=target,
                    status_code=WebConstants.temporary_redirect,
                ),
            )
        identity: tuple[str, str] | None = self._passkey_identity(
            request=request,
        )
        if identity is not None and not force_code:
            rp_id, origin = identity
            ceremony: Ceremony | None = Passkeys(
                home=self._home,
            ).begin_authentication(
                session_id=session,
                rp_id=rp_id,
                origin=origin,
            )
            if ceremony is not None:
                return self._passkey_page(
                    ceremony=ceremony,
                    session_id=session,
                )
        pending: PendingApproval = RemotePairing(home=self._home).create(
            session_id=session,
        )
        document: str = (self._assets / "pair-probe.html").read_text(
            encoding="utf-8",
        )
        document = document.replace("__PAIR_CODE__", pending.code)
        document = document.replace(
            "__PAIR_REQUEST__",
            dumps(obj=pending.request_id),
        )
        document = document.replace("__PAIR_SESSION__", dumps(obj=session))
        document = document.replace(
            "__PAIR_INVITATION__",
            dumps(obj=request.query_params.get("invitation", "")),
        )
        return self._private(response=HTMLResponse(content=document))

    async def _public_invitation(
        self,
        request: Request,
        invitation_id: str,
    ) -> Response:
        """Enter the existing LAN-or-code pairing flow for an invitation.

        Args:
            request: Incoming invitation request.
            invitation_id: Invitation identifier from the URL.

        Returns:
            The redirect or redemption response for the browser.

        Raises:
            HTTPException: When the invitation is unknown, closed, or
                denied by policy.

        """
        try:
            ticket: IssuedUri = self.api.invitation(
                invitation_id=invitation_id,
            )
        except Exception as error:
            raise HTTPException(
                status_code=404,
                detail="Invitation not found",
            ) from error
        session: str = ticket.values.get("session", "")
        if (
            not session
            or ticket.expires_at <= datetime.now(tz=UTC)
            or ticket.state.value not in {"active", "used"}
        ):
            raise HTTPException(status_code=403, detail="Invitation is closed")
        viewer: str | None = self.viewer_session(cookies=request.cookies)
        if viewer == session:
            return RedirectResponse(
                url=self.console_destination(
                    session_id=session,
                    readonly=True,
                ),
                status_code=WebConstants.temporary_redirect,
            )
        if (
            self.api.invitation_second_factor(invitation_id=invitation_id)
            == "none"
        ):
            authorization: ObserverAuthorization = (
                await self.api.redeem_browser_invitation(
                    invitation_id=invitation_id,
                    request=request,
                )
            )
            response: RedirectResponse = RedirectResponse(
                url=self.console_destination(
                    session_id=session,
                    readonly=True,
                ),
                status_code=WebConstants.temporary_redirect,
            )
            auth: PairingAuth = cast(typ="PairingAuth", val=self.auth)
            response.set_cookie(
                key=PairingConstants.cookie,
                value=auth.mint_viewer(session_id=session),
                max_age=max(
                    1,
                    int(
                        (
                            authorization.expires_at - datetime.now(tz=UTC)
                        ).total_seconds(),
                    ),
                ),
                httponly=True,
                samesite="lax",
                secure=request.headers.get("x-forwarded-proto") == "https",
                path="/",
            )
            self._set_observer_cookie(
                response=response,
                request=request,
                authorization=authorization,
            )
            return self._private(response=response)
        target: str = (
            f"/district/session/v1/{session}?invitation={invitation_id}"
            "&code=true"
        )
        return RedirectResponse(
            url=target,
            status_code=WebConstants.temporary_redirect,
        )

    def _canonical_access(self, *, request: Request, session: str) -> bool:
        """Return whether this request can read one canonical session route.

        Args:
            request: Incoming canonical request.
            session: Session identifier in the route.

        Returns:
            Whether the request is authorized for the session.

        """
        viewer: str | None = self.viewer_session(cookies=request.cookies)
        return self.authorized(
            headers=request.headers,
            cookies=request.cookies,
        ) and (viewer is None or viewer == session)

    async def _canonical_history(
        self,
        request: Request,
        session: str,
    ) -> Response:
        """Resolve a session history URI as HTML navigation or JSON.

        Args:
            request: Incoming canonical request.
            session: Session identifier in the route.

        Returns:
            JSON history payload or a redirect to the console.

        """
        if (
            shell := self._shell_response(request=request, session=session)
        ) is not None:
            return shell
        if not self._canonical_access(request=request, session=session):
            return await self._public_session(request=request, session=session)
        records: tuple[str, ...] = await to_thread(
            self.database.command_transcript,
            session_id=session,
            limit=WebConstants.transcript_limit,
        )
        commands: list[JsonValue] = [
            cast(typ="JsonValue", val=loads(s=record)) for record in records
        ]
        if self._wants_json(request=request):
            return JSONResponse(
                content={
                    "session": session,
                    "uri": f"district://session/v1/{session}/history",
                    "persistOutput": PrivacyPolicy.load(
                        home=self._home,
                    ).persist_output,
                    "commands": commands,
                },
                headers={"Cache-Control": "no-store"},
            )
        return RedirectResponse(
            url=f"/console?session={session}&history=1",
            status_code=WebConstants.temporary_redirect,
        )

    async def _canonical_history_line(
        self,
        request: Request,
        session: str,
        command_id: str,
        line: int,
    ) -> Response:
        """Resolve one stable command-output line as navigation or JSON.

        Args:
            request: Incoming canonical request.
            session: Session identifier in the route.
            command_id: Command whose output line is requested.
            line: One-based output line number.

        Returns:
            JSON line payload or a redirect to the console.

        Raises:
            HTTPException: If the command or line does not exist.

        """
        if (
            shell := self._shell_response(request=request, session=session)
        ) is not None:
            return shell
        if not self._canonical_access(request=request, session=session):
            return await self._public_session(request=request, session=session)
        records: tuple[str, ...] = await to_thread(
            self.database.command_transcript,
            session_id=session,
            limit=WebConstants.transcript_limit,
        )
        record: dict[str, JsonValue] | None = next(
            (
                value
                for raw in records
                if isinstance(
                    (value := cast(typ="JsonValue", val=loads(s=raw))),
                    dict,
                )
                and value.get("command_id") == command_id
            ),
            None,
        )
        if record is None:
            raise HTTPException(
                status_code=404,
                detail="History command not found",
            )
        output: JsonValue = record.get("output", "")
        lines: list[str] = str(object=output).splitlines()
        if line < 1 or line > len(lines):
            raise HTTPException(
                status_code=404,
                detail="History line not found",
            )
        path: str = (
            f"district://session/v1/{session}/history/{command_id}/line/{line}"
        )
        if self._wants_json(request=request):
            return JSONResponse(
                content={
                    "session": session,
                    "command": record,
                    "line": line,
                    "text": lines[line - 1],
                    "uri": path,
                },
                headers={"Cache-Control": "no-store"},
            )
        return RedirectResponse(
            url=(
                f"/console?session={session}&command={command_id}&line={line}"
            ),
            status_code=WebConstants.temporary_redirect,
        )

    async def _canonical_metrics(
        self,
        request: Request,
        session: str,
    ) -> Response:
        """Resolve metric instants or spans through one canonical GET route.

        Args:
            request: Incoming canonical request.
            session: Session identifier in the route.

        Returns:
            JSON metrics payload or a redirect to the activity view.

        Raises:
            HTTPException: If the requested metrics view is unknown.

        """
        if (
            shell := self._shell_response(request=request, session=session)
        ) is not None:
            return shell
        if not self._canonical_access(request=request, session=session):
            return await self._public_session(request=request, session=session)
        if not self._wants_json(request=request):
            parameters: list[tuple[str, str]] = [
                (name, value)
                for name, value in request.query_params.multi_items()
                if name not in {"json", "session"}
            ]
            parameters.insert(0, ("session", session))
            return RedirectResponse(
                url=f"/activity?{urlencode(query=parameters)}",
                status_code=WebConstants.temporary_redirect,
            )
        view: str = request.query_params.get("view", "tree")
        if view == "capabilities":
            content: object = self.activity.capabilities()
        elif view == "tree":
            content = self.activity.tree(request=request)
        elif view == "series":
            content = self.activity.series(request=request)
        elif view == "io":
            content = self.activity.io(session=session, request=request)
        else:
            raise HTTPException(status_code=400, detail="Unknown metrics view")
        return JSONResponse(
            content={
                "session": session,
                "uri": f"district://session/v1/{session}/metrics",
                "view": view,
                "data": content,
            },
            headers={"Cache-Control": "no-store"},
        )

    async def _public_session(
        self,
        request: Request,
        session: str,
    ) -> Response:
        """Translate a path-preserving public Arrow into secure pairing.

        Args:
            request: Public browser request.
            session: District session address from the canonical path.

        Returns:
            LAN redirect or the off-LAN reverse-approval page.

        Raises:
            HTTPException: When no LAN listener is available.

        """
        if (
            shell := self._shell_response(request=request, session=session)
        ) is not None:
            return shell
        if self._wants_json(request=request) and self._canonical_access(
            request=request,
            session=session,
        ):
            return JSONResponse(
                content={
                    "session": self.session_payload(
                        entry=self._entry(session_id=session),
                    ),
                    "uri": f"district://session/v1/{session}",
                },
                headers={"Cache-Control": "no-store"},
            )
        auth: PairingAuth | None = self.auth
        viewer: str | None = (
            None
            if auth is None
            else auth.viewer_session(
                cookie=request.cookies.get(PairingConstants.cookie),
            )
        )
        if viewer == session:
            return self._private(
                response=RedirectResponse(
                    url=self.console_destination(
                        session_id=session,
                        readonly=True,
                    ),
                    status_code=WebConstants.temporary_redirect,
                ),
            )
        record: tuple[int, str, str, int, str] | None = (
            self.database.web_server()
        )
        if record is None:
            raise HTTPException(status_code=503, detail="District is offline")
        target: str = self.pair_link(
            base=f"http://{record[2]}:{record[3]}/",
            kind=PairingKind.lan,
            session_id=session,
        )
        return await self._pair_probe(
            request=request,
            target=target,
            session=session,
        )

    def _shell_response(
        self,
        *,
        request: Request,
        session: str,
    ) -> Response | None:
        """Hand a canonical URL to District installed on the receiver.

        Args:
            request: Incoming canonical GET request.
            session: Public District session address.

        Returns:
            Native shell URI redirect or JSON representation when requested.

        """
        if "shell" not in request.query_params:
            return None
        suffix: str = request.url.path.removeprefix("/district/session")
        parameters: list[tuple[str, str]] = [
            (name, value)
            for name, value in request.query_params.multi_items()
            if name != "json"
        ]
        shell_uri: str = f"district://session{suffix}"
        if parameters:
            shell_uri += f"?{urlencode(query=parameters)}"
        result: dict[str, JsonValue] = {
            "session": session,
            "shell": True,
            "command": f"district {session}",
            "uri": shell_uri,
        }
        if self._wants_json(request=request):
            return JSONResponse(content=result)
        if (
            request.headers.get("user-agent", "")
            .lower()
            .startswith(("curl/", "wget/"))
        ):
            host: str | None = request.query_params.get("host")
            lite_arguments: str = shell_quote(s=session)
            if host is not None:
                lite_arguments = (
                    f"{shell_quote(s=session)} --host {shell_quote(s=host)} "
                    "--connect"
                )
            district_delegate: tuple[str, ...] = ()
            if host is None:
                district_delegate = (
                    "if command -v district >/dev/null 2>&1; then",
                    f"  exec district {shell_quote(s=session)}",
                    "fi",
                )
            script: str = "\n".join(
                (
                    "#!/bin/sh",
                    "set -eu",
                    *district_delegate,
                    "python_command=$(command -v python3"
                    " || command -v python || true)",
                    'if [ -z "$python_command" ]; then',
                    (
                        '  printf "%s\\n" "District lite requires Python 3 '
                        'on this receiver." >&2'
                    ),
                    "  exit 127",
                    "fi",
                    "work=${TMPDIR:-/tmp}/district-lite-$$",
                    'archive="$work.pyz"',
                    'sums="$work.sha256"',
                    'trap \'rm -f "$archive" "$sums"\' EXIT HUP INT TERM',
                    f"curl -fsSL {shell_quote(s=LiteRelease.archive)}"
                    ' -o "$archive"',
                    f"curl -fsSL {shell_quote(s=LiteRelease.checksums)}"
                    ' -o "$sums"',
                    "expected=$(awk '$2 ~ /district-lite\\.pyz$/"
                    ' {print $1; exit}\' "$sums")',
                    'if [ -z "$expected" ]; then',
                    '  printf "%s\\n" "District lite checksum is '
                    'missing." >&2',
                    "  exit 1",
                    "fi",
                    "if command -v sha256sum >/dev/null 2>&1; then",
                    "  actual=$(sha256sum \"$archive\" | awk '{print $1}')",
                    "else",
                    '  actual=$(shasum -a 256 "$archive"'
                    " | awk '{print $1}')",
                    "fi",
                    'if [ "$actual" != "$expected" ]; then',
                    '  printf "%s\\n" "District lite checksum failed." >&2',
                    "  exit 1",
                    "fi",
                    f'exec "$python_command" "$archive" {lite_arguments}',
                    "",
                ),
            )
            return Response(
                content=script,
                media_type="application/x-sh",
                headers={"Cache-Control": "no-store"},
            )
        return RedirectResponse(
            url=shell_uri,
            status_code=WebConstants.temporary_redirect,
        )

    async def _pair_approval(
        self,
        request: Request,
        request_id: str,
        session: str,
        invitation: str = "",
    ) -> Response:
        """Exchange a host-approved code request for viewer access.

        Args:
            request: Waiting mobile request.
            request_id: Remote approval identity.
            session: District session bound to the approval.
            invitation: Optional invitation sharing the pairing handshake.

        Returns:
            Poll response, setting the viewer cookie after approval.

        """
        _ = self._entry(session_id=session)
        approved: bool = RemotePairing(home=self._home).consume(
            request_id=request_id,
            session_id=session,
        )
        destination: str = self.console_destination(
            session_id=session,
            readonly=True,
        )
        if approved and self._passkey_identity(request=request):
            destination = (
                f"/passkey/enroll?{urlencode(query={'session': session})}"
            )
        response: JSONResponse = JSONResponse(
            content={"approved": approved, "url": destination},
            headers={"Cache-Control": "no-store"},
        )
        if approved:
            authorization: ObserverAuthorization
            if invitation:
                authorization = await self.api.redeem_browser_invitation(
                    invitation_id=invitation,
                    request=request,
                )
            else:
                authorization = self._issue_paired_observer(
                    request=request,
                    session_id=session,
                )
            max_age: int = max(
                1,
                int(
                    (
                        authorization.expires_at - datetime.now(tz=UTC)
                    ).total_seconds(),
                ),
            )
            auth: PairingAuth = cast(typ="PairingAuth", val=self.auth)
            response.set_cookie(
                key=PairingConstants.cookie,
                value=auth.mint_viewer(session_id=session),
                max_age=max_age,
                httponly=True,
                samesite="lax",
                secure=request.headers.get("x-forwarded-proto") == "https",
                path="/",
            )
            self._set_observer_cookie(
                response=response,
                request=request,
                authorization=authorization,
            )
        return self._private(response=response)

    async def _passkey_enroll(
        self,
        request: Request,
        session: str,
    ) -> Response:
        """Offer passkey enrollment after a trusted phone pairing.

        Args:
            request: Approved browser request.
            session: Session bound to its viewer cookie.

        Returns:
            Enrollment page or a pairing refusal.

        Raises:
            HTTPException: If the viewer session does not match the page
                session or the request has no valid passkey identity.

        """
        viewer: str | None = self.viewer_session(cookies=request.cookies)
        identity: tuple[str, str] | None = self._passkey_identity(
            request=request,
        )
        if viewer != session or identity is None:
            raise HTTPException(status_code=403, detail="Pairing required")
        rp_id, origin = identity
        ceremony: Ceremony = Passkeys(home=self._home).begin_registration(
            session_id=session,
            rp_id=rp_id,
            origin=origin,
        )
        document: str = (self._assets / "passkey-enroll.html").read_text(
            encoding="utf-8",
        )
        document = document.replace(
            "__PASSKEY_REGISTRATION__",
            escape(
                s=dumps(
                    obj={
                        "request_id": ceremony.request_id,
                        "options": ceremony.options,
                    },
                ),
                quote=True,
            ),
        )
        document = document.replace(
            "__PASSKEY_DESTINATION__",
            dumps(
                obj=self.console_destination(
                    session_id=session,
                    readonly=True,
                ),
            ),
        )
        return self._private(response=HTMLResponse(content=document))

    async def _passkey_register(self, request: Request) -> Response:
        """Store a passkey created after an approved pairing.

        Args:
            request: Browser response and viewer cookie.

        Returns:
            Registration result.

        Raises:
            HTTPException: If the pairing context or attestation is invalid.

        """
        payload: JsonObject = cast(typ="JsonObject", val=await request.json())
        request_id: JsonValue | None = payload.get("request_id")
        credential: JsonValue | None = payload.get("credential")
        identity: tuple[str, str] | None = self._passkey_identity(
            request=request,
        )
        viewer: str | None = self.viewer_session(cookies=request.cookies)
        if (
            identity is None
            or viewer is None
            or not isinstance(request_id, str)
            or not isinstance(credential, dict)
        ):
            raise HTTPException(status_code=403, detail="Pairing required")
        rp_id, origin = identity
        session_id: str | None = Passkeys(home=self._home).finish_registration(
            request_id=request_id,
            credential=cast(typ="ConfigJsonObject", val=credential),
            rp_id=rp_id,
            origin=origin,
        )
        if session_id != viewer:
            raise HTTPException(status_code=403, detail="Invalid passkey")
        return JSONResponse(content={"registered": True})

    async def _passkey_authenticate(self, request: Request) -> Response:
        """Exchange a verified platform passkey for a viewer cookie.

        Args:
            request: Browser assertion and public origin.

        Returns:
            Authentication result carrying a secure viewer cookie.

        Raises:
            HTTPException: If the assertion is malformed or fails to verify.

        """
        payload: JsonObject = cast(typ="JsonObject", val=await request.json())
        request_id: JsonValue | None = payload.get("request_id")
        credential: JsonValue | None = payload.get("credential")
        identity: tuple[str, str] | None = self._passkey_identity(
            request=request,
        )
        if (
            identity is None
            or not isinstance(request_id, str)
            or not isinstance(credential, dict)
        ):
            raise HTTPException(status_code=403, detail="Invalid passkey")
        rp_id, origin = identity
        session_id: str | None = Passkeys(
            home=self._home,
        ).finish_authentication(
            request_id=request_id,
            credential=cast(typ="ConfigJsonObject", val=credential),
            rp_id=rp_id,
            origin=origin,
        )
        if session_id is None:
            raise HTTPException(status_code=403, detail="Invalid passkey")
        response: JSONResponse = JSONResponse(
            content={
                "authenticated": True,
                "url": self.console_destination(
                    session_id=session_id,
                    readonly=True,
                ),
            },
        )
        auth: PairingAuth = cast(typ="PairingAuth", val=self.auth)
        response.set_cookie(
            key=PairingConstants.cookie,
            value=auth.mint_viewer(session_id=session_id),
            max_age=int(PairingConstants.viewer_seconds),
            httponly=True,
            samesite="lax",
            secure=True,
            path="/",
        )
        return self._private(response=response)

    def _passkey_page(
        self,
        *,
        ceremony: Ceremony,
        session_id: str,
    ) -> Response:
        """Render the platform-authenticator page for a known phone.

        Args:
            ceremony: Pending WebAuthn ceremony to embed in the page.
            session_id: District session the page authenticates.

        Returns:
            HTML page driving the browser passkey ceremony.

        """
        document: str = (self._assets / "passkey-auth.html").read_text(
            encoding="utf-8",
        )
        document = document.replace(
            "__PASSKEY_OPTIONS__",
            escape(s=dumps(obj=ceremony.options), quote=True),
        )
        document = document.replace(
            "__PASSKEY_REQUEST__",
            dumps(obj=ceremony.request_id),
        )
        document = document.replace(
            "__PASSKEY_SESSION__",
            dumps(obj=session_id),
        )
        return self._private(response=HTMLResponse(content=document))

    async def _health(self) -> dict[str, str | int | float]:
        """Return web-server health information.

        Returns:
            Current server status.

        """
        return {
            "status": "ok",
            "hostId": IdentityStore(home=self._home).host_id(),
            "mode": "LIVE" if self.consumers else "IDLE",
            "consumers": self.consumers,
            "version": Product.version,
            "uptimeSeconds": round(
                number=monotonic() - self._started_at,
                ndigits=1,
            ),
        }

    def _entry(self, *, session_id: str) -> SessionEntry:
        """Resolve one registered session.

        Args:
            session_id: Session identifier.

        Returns:
            Matching session.

        Raises:
            HTTPException: If no matching session exists.

        """
        entries: tuple[SessionEntry, ...] = self.service.list_entries()
        entry: SessionEntry | None = next(
            (item for item in entries if item.id == session_id),
            None,
        )
        if entry is None:
            raise HTTPException(status_code=404, detail="Unknown session")
        return entry

    async def _websocket_endpoint(self, websocket: WebSocket) -> None:
        """Serve live dashboard state over one WebSocket.

        Args:
            websocket: Connected WebSocket.

        """
        if not self.authorized(
            headers=websocket.headers,
            cookies=websocket.cookies,
        ):
            await websocket.close(code=WebConstants.policy_close)
            return
        viewer: str | None = self.viewer_session(cookies=websocket.cookies)
        requested: str | None = websocket.query_params.get("session")
        observer: str = websocket.query_params.get("observer", "")
        if viewer is not None and requested != viewer:
            await websocket.close(code=WebConstants.policy_close)
            return
        await websocket.accept()
        watched: tuple[str, ...] = self._observed_sessions(requested=requested)
        await self._consumer_joined(observer=observer, sessions=watched)
        previous: str = ""
        try:
            while True:
                payload: str = self.payload_cache
                if viewer is not None:
                    payload = self.viewer_payload(
                        payload=payload,
                        session_id=viewer,
                    )
                if payload != previous:
                    await websocket.send_text(data=payload)
                    previous = payload
                await self._observer_seen(observer=observer, sessions=watched)
                await sleep(delay=WebConstants.refresh_seconds)
        except WebSocketDisconnect:
            return
        finally:
            self._consumer_left(observer=observer)

    def _observed_sessions(self, *, requested: str | None) -> tuple[str, ...]:
        """Resolve the sessions watched by one WebSocket.

        Args:
            requested: Explicitly requested session, when provided.

        Returns:
            The requested session, or every known session.

        """
        if requested:
            return (requested,)
        return tuple(entry.id for entry in self.service.list_entries())

    async def _observer_seen(
        self,
        *,
        observer: str,
        sessions: tuple[str, ...],
    ) -> None:
        """Renew browser-presence leases for watched sessions.

        Args:
            observer: Opaque identity of the observing browser.
            sessions: Sessions the browser is watching.

        """
        if not observer:
            return
        for session_id in sessions:
            await to_thread(
                self.database.observer_seen,
                token=f"{observer}:{session_id}",
                session_id=session_id,
                kind="web",
            )

    async def _consumer_joined(
        self,
        *,
        observer: str = "",
        sessions: tuple[str, ...] = (),
    ) -> None:
        """Wake live sampling for the first browser consumer.

        Sampling walks the process table, so it runs on a worker thread and
        never stalls the event loop that serves every other request.

        Args:
            observer: Opaque identity of the joining browser.
            sessions: Sessions the browser is watching.

        """
        self.consumers += 1
        await self._observer_seen(observer=observer, sessions=sessions)
        _ = await to_thread(self.activity_sampler.sample)
        self.payload_cache = await to_thread(self.payload)
        if self._sampler is None or self._sampler.done():
            self._sampler = create_task(coro=self._sample_loop())

    def _consumer_left(self, *, observer: str = "") -> None:
        """Stop expensive sampling after the final consumer leaves.

        Args:
            observer: Opaque identity of the departing browser.

        """
        if observer:
            for entry in self.service.list_entries():
                self.database.observer_left(token=f"{observer}:{entry.id}")
        self.consumers = max(0, self.consumers - 1)
        if self.consumers == 0 and self._sampler is not None:
            _ = self._sampler.cancel()
            self._sampler = None
            self.payload_cache = self._idle_payload()

    async def _sample_loop(self) -> None:
        """Sample once per interval regardless of browser client count."""
        try:
            while self.consumers > 0:
                _ = await to_thread(self.activity_sampler.sample)
                self.payload_cache = await to_thread(self.payload)
                await sleep(delay=WebConstants.refresh_seconds)
        except CancelledError:
            return
