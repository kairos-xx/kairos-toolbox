# Copyright (c) 2026 Project contributors.
"""HTTP handlers for host facts, district commands and URIs."""

from __future__ import annotations

from asyncio import to_thread
from pathlib import Path
from threading import Lock
from time import time
from typing import TYPE_CHECKING, Final, cast, final

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from qrpen.engine import ErrorCorrection, QrCode

from .authorization_policy import AuthorizationPolicy
from .district_commands import CommandError, DistrictCommands
from .host_info import HostInfo
from .invitation import InvitationIssuer
from .json_config import JsonValue
from .observer_authorization import (
    ObserverAuthorization,
    ObserverAuthorizationRequest,
    ObserverAuthorizationStore,
)
from .receiver_audit import ReceiverAuditStore, ReceiverFingerprint
from .remote_grant import Constants as GrantConstants
from .remote_grant import RemoteGrant, RemoteGrantStore
from .remote_pairing import RemotePairing
from .uri_registry import UriCreation

if TYPE_CHECKING:
    from collections.abc import Callable
    from os import stat_result

    from .authorization_policy import SecondFactor
    from .invitation import InvitationUse
    from .remote_pairing import PendingApproval
    from .uri_registry import IssuedUri, UriRegistry
    from .widgets import CommandResult
type Body = dict[str, JsonValue]


@final
class ApiConstants:
    """Group API constants.

    Attributes:
        bad_request: Status for a malformed body.
        not_implemented: Status when URI support is not installed.
        no_store: Header that keeps live data out of caches.
        process_rows: Processes listed with the host facts.
        default_ttl: Lifetime of a URI when the caller does not choose.
        broker_arguments: Maximum arguments accepted by read operations.

    """

    bad_request: Final[int] = 400
    not_implemented: Final[int] = 501
    no_store: Final[dict[str, str]] = {"Cache-Control": "no-store"}
    process_rows: Final[int] = 5
    default_ttl: Final[int] = 600
    broker_arguments: Final[int] = 2


@final
class ApiRoutes:
    """Serve the endpoints behind the command palette and the URI screen."""

    def __init__(
        self,
        *,
        commands: DistrictCommands,
        uri_factory: Callable[[], UriRegistry],
        home: Path,
        mobile_link: Callable[[str], str] | None = None,
    ) -> None:
        """Bind the handlers to the layers they serve.

        The URI registry needs the optional Bowman package, so it is built the
        first time a URI endpoint is used rather than when the server starts.

        Args:
            commands: The command layer.
            uri_factory: Builds the URI registry on first use.
            home: Home directory holding the district state.
            mobile_link: Mints a phone-browser URL for view-only tickets.

        """
        self._commands: DistrictCommands = commands
        self._uri_factory: Callable[[], UriRegistry] = uri_factory
        self._uris: UriRegistry | None = None
        self._lock: Lock = Lock()
        self._home: Path = home
        self._mobile_link: Callable[[str], str] | None = mobile_link

    async def host(self) -> JSONResponse:
        """Describe the machine the district runs on.

        Returns:
            The host snapshot.

        """
        snapshot: Body = (
            await to_thread(
                HostInfo.collect,
                home=self._home,
                process_limit=ApiConstants.process_rows,
                now=time(),
            )
        ).as_json()
        return self._json(body=snapshot)

    async def catalog(self) -> JSONResponse:
        """List every command with its inputs.

        Returns:
            The catalogue.

        """
        return self._json(
            body={
                "commands": [
                    spec.as_json() for spec in DistrictCommands.catalog()
                ],
            },
        )

    async def run_command(self, name: str, request: Request) -> JSONResponse:
        """Run one command.

        Args:
            name: Command name.
            request: Request whose body carries ``values`` and ``confirmed``.

        Returns:
            The command's widgets.

        Raises:
            HTTPException: When the request or command input is invalid.

        """
        body: Body = await self._body(request=request)
        values: dict[str, str] = self._values(body=body)
        confirmed: JsonValue = body.get("confirmed", False)
        if not isinstance(confirmed, bool):
            raise HTTPException(
                status_code=ApiConstants.bad_request,
                detail="'confirmed' must be true or false.",
            )
        return await self._result(
            work=lambda: self._commands.run(
                name=name,
                values=values,
                confirmed=confirmed,
            ),
        )

    async def list_uris(self) -> JSONResponse:
        """List the issued URIs.

        Returns:
            Every ticket, newest first.

        """
        return self._json(
            body={
                "items": [item.as_json() for item in self._registry().items()],
            },
        )

    async def create_uri(self, request: Request) -> JSONResponse:
        """Issue a URI.

        Args:
            request: Request whose body names the command and its input.

        Returns:
            The issued ticket.

        Raises:
            HTTPException: When the request or URI command is invalid.
            _fail: When URI creation reports a command failure.

        """
        body: Body = await self._body(request=request)
        command: JsonValue = body.get("command", "")
        ttl: JsonValue = body.get("ttlSeconds", ApiConstants.default_ttl)
        confirmed: JsonValue = body.get("confirmed", False)
        short: JsonValue = body.get("short")
        single_use: JsonValue = body.get("singleUse", True)
        if (
            not isinstance(command, str)
            or not isinstance(ttl, int)
            or isinstance(ttl, bool)
            or not isinstance(confirmed, bool)
            or not isinstance(single_use, bool)
            or (short is not None and not isinstance(short, bool))
        ):
            raise HTTPException(
                status_code=ApiConstants.bad_request,
                detail="Give a command, a lifetime in seconds and a "
                "true or false confirmation.",
            )
        try:
            issued: Body = (
                self._registry()
                .create(
                    command=command,
                    values=self._values(body=body),
                    ttl_seconds=ttl,
                    creation=UriCreation(
                        confirmed=confirmed,
                        single_use=single_use,
                        short=short,
                        policies=self._object(body=body, name="policies"),
                        properties=self._object(body=body, name="properties"),
                    ),
                )
                .as_json()
            )
        except CommandError as error:
            raise self._fail(error=error) from error
        return self._json(body=issued)

    async def revoke_uri(self, uri_id: str) -> JSONResponse:
        """Cancel a URI.

        Args:
            uri_id: Ticket identifier.

        Returns:
            The ticket, now revoked.

        Raises:
            HTTPException: When the URI cannot be revoked.
            _fail: When URI revocation reports a command failure.

        """
        try:
            revoked: Body = self._registry().revoke(uri_id=uri_id).as_json()
        except CommandError as error:
            raise self._fail(error=error) from error
        return self._json(body=revoked)

    async def uri_qr(self, uri_id: str) -> JSONResponse:
        """Render one issued URI as a scannable QR matrix.

        Args:
            uri_id: Ticket identifier.

        Returns:
            URI metadata and rows of dark/light modules.

        Raises:
            _fail: When the URI does not exist.
            HTTPException: When the mobile link cannot be built.

        """
        ticket: IssuedUri
        try:
            ticket = self._registry().get(uri_id=uri_id)
        except CommandError as error:
            raise self._fail(error=error) from error
        uri: str = ticket.uri
        target: str = uri
        if ticket.command == "view" and self._mobile_link is not None:
            session_id: str = ticket.values.get("session", "")
            try:
                target = self._mobile_link(session_id)
            except (HTTPException, RuntimeError) as error:
                raise HTTPException(
                    status_code=409,
                    detail=str(object=error.detail)
                    if isinstance(error, HTTPException)
                    else str(object=error),
                ) from error
        code: QrCode = QrCode(
            data=target.encode(),
            error_correction=ErrorCorrection.low,
        )
        modules: list[JsonValue] = [
            cast(typ="list[JsonValue]", val=list(row)) for row in code.modules
        ]
        return self._json(
            body={
                "uri": uri,
                "target": target,
                "size": code.size,
                "modules": modules,
            },
        )

    async def run_uri(self, uri_id: str) -> JSONResponse:
        """Run a URI's command once.

        Args:
            uri_id: Ticket identifier.

        Returns:
            The command's widgets.

        """
        return await self._result(
            work=lambda: self._registry().run(uri_id=uri_id),
        )

    async def redeem_invitation(
        self,
        invitation_id: str,
        request: Request,
    ) -> JSONResponse:
        """Redeem a bearer invitation and audit passive receiver facts.

        Args:
            invitation_id: High-entropy invitation capability identifier.
            request: Receiver request providing unprivileged network hints.

        Returns:
            Assigned receiver instance, fingerprint summary, and view result.

        Raises:
            _fail: When invitation redemption reports a command failure.

        """
        body: Body = await self._body(request=request)
        request_value: JsonValue | None = body.get("requestId")
        ticket: IssuedUri = self._registry().get(uri_id=invitation_id)
        session_id: str = ticket.values.get("session", "")
        tunnel_value: JsonValue | None = ticket.policies.get("tunnel")
        tunnel: dict[str, JsonValue] = (
            cast(typ="dict[str, JsonValue]", val=tunnel_value)
            if isinstance(tunnel_value, dict)
            else {}
        )
        second_factor: SecondFactor = AuthorizationPolicy.load(
            home=self._home,
        ).second_factor(tunnel=tunnel)
        if second_factor == "code":
            if not isinstance(request_value, str) or not request_value:
                pending: PendingApproval = RemotePairing(
                    home=self._home,
                ).create(session_id=session_id)
                return self._json(
                    body={
                        "pending": True,
                        "requestId": pending.request_id,
                        "code": pending.code,
                        "authorization": {"secondFactor": "code"},
                    },
                )
            approved: bool = RemotePairing(home=self._home).consume(
                request_id=request_value,
                session_id=session_id,
            )
            if not approved:
                return JSONResponse(
                    content={"pending": True, "requestId": request_value},
                    status_code=202,
                    headers=ApiConstants.no_store,
                )
        try:
            used: InvitationUse = await to_thread(
                InvitationIssuer(registry=self._registry()).redeem,
                invitation_id=invitation_id,
            )
        except CommandError as error:
            raise self._fail(error=error) from error
        peer: str = request.client.host if request.client is not None else ""
        fingerprint: ReceiverFingerprint = ReceiverFingerprint.from_http(
            peer=peer,
            transport=request.url.scheme,
            headers=request.headers,
        )
        await to_thread(
            ReceiverAuditStore(home=self._home).record,
            invitation_id=invitation_id,
            use_number=used.number,
            receiver=used.receiver,
            fingerprint=fingerprint,
        )
        ticket = self._registry().get(uri_id=invitation_id)
        grant: RemoteGrant = await to_thread(
            RemoteGrantStore(home=self._home).issue,
            ticket=ticket,
            receiver=used.receiver,
        )
        result: Body = used.result.as_json()
        result["invitation"] = {
            "receiver": used.receiver,
            "useNumber": used.number,
            "fingerprint": fingerprint.as_json(),
            "authorization": {"secondFactor": second_factor},
            "grant": grant.as_json(),
        }
        return self._json(body=result)

    def invitation(self, *, invitation_id: str) -> IssuedUri:
        """Return one invitation through the canonical registry.

        Args:
            invitation_id: High-entropy invitation identifier.

        Returns:
            Current invitation view.

        """
        return self._registry().get(uri_id=invitation_id)

    def invitation_second_factor(self, *, invitation_id: str) -> str:
        """Resolve the host-required factor for an invitation handshake.

        Args:
            invitation_id: High-entropy invitation capability identifier.

        Returns:
            ``"code"`` when host policy requires owner approval, else
            ``"none"``.

        """
        ticket: IssuedUri = self.invitation(invitation_id=invitation_id)
        tunnel_value: JsonValue | None = ticket.policies.get("tunnel")
        tunnel: dict[str, JsonValue] = (
            cast(typ="dict[str, JsonValue]", val=tunnel_value)
            if isinstance(tunnel_value, dict)
            else {}
        )
        return AuthorizationPolicy.load(home=self._home).second_factor(
            tunnel=tunnel,
        )

    async def redeem_browser_invitation(
        self,
        *,
        invitation_id: str,
        request: Request,
    ) -> ObserverAuthorization:
        """Redeem an invitation into a manageable browser authorization.

        Args:
            invitation_id: High-entropy invitation capability identifier.
            request: Browser request used for fingerprinting.

        Returns:
            The persisted observer authorization.

        """
        used: InvitationUse = await to_thread(
            InvitationIssuer(registry=self._registry()).redeem,
            invitation_id=invitation_id,
        )
        peer: str = request.client.host if request.client is not None else ""
        fingerprint: ReceiverFingerprint = ReceiverFingerprint.from_http(
            peer=peer,
            transport=request.url.scheme,
            headers=request.headers,
        )
        await to_thread(
            ReceiverAuditStore(home=self._home).record,
            invitation_id=invitation_id,
            use_number=used.number,
            receiver=used.receiver,
            fingerprint=fingerprint,
        )
        ticket: IssuedUri = self._registry().get(uri_id=invitation_id)
        scopes: dict[str, JsonValue] = dict(ticket.policies)
        return await to_thread(
            ObserverAuthorizationStore(home=self._home).issue,
            request=ObserverAuthorizationRequest(
                session_id=ticket.values.get("session", ""),
                observer=used.receiver,
                kind=str(object=ticket.properties.get("receiverKind", "web")),
                invitation_id=invitation_id,
                expires_at=ticket.expires_at,
                scopes=scopes,
                fingerprint=fingerprint.as_json(),
            ),
        )

    async def observer_authorizations(self) -> JSONResponse:
        """List observer authorizations for owner-side management.

        Returns:
            Every recorded authorization in management order.

        """
        grants: tuple[ObserverAuthorization, ...] = await to_thread(
            ObserverAuthorizationStore(home=self._home).list,
        )
        return self._json(
            body={"authorizations": [item.as_json() for item in grants]},
        )

    async def revoke_observer_authorization(
        self,
        authorization_id: str,
    ) -> JSONResponse:
        """Revoke one observer authorization immediately.

        Args:
            authorization_id: Owner-visible identity of the grant.

        Returns:
            Confirmation naming the revoked authorization.

        Raises:
            HTTPException: When the authorization does not exist.

        """
        revoked: bool = await to_thread(
            ObserverAuthorizationStore(home=self._home).revoke,
            authorization_id=authorization_id,
        )
        if not revoked:
            raise HTTPException(
                status_code=404,
                detail="Authorization not found.",
            )
        return self._json(body={"id": authorization_id, "revoked": True})

    async def tunnel_command(
        self,
        session_id: str,
        request: Request,
    ) -> JSONResponse:
        """Run one grant-authorized argv command inside an allowed root.

        Args:
            session_id: District shell addressed by the receiver.
            request: JSON argv/cwd request with bearer authorization.

        Returns:
            Bounded stdout, stderr, and exit status.

        Raises:
            HTTPException: When authentication, policy, or input fails.

        """
        authorization: str = request.headers.get("authorization", "")
        prefix: str = "Bearer "
        grant: RemoteGrant | None = (
            None
            if not authorization.startswith(prefix)
            else RemoteGrantStore(home=self._home).get(
                token=authorization.removeprefix(prefix),
                session_id=session_id,
            )
        )
        if grant is None:
            raise HTTPException(status_code=401, detail="Remote grant denied.")
        ticket: IssuedUri = self._registry().get(uri_id=grant.invitation_id)
        if ticket.state.value not in {"active", "used"}:
            raise HTTPException(
                status_code=403,
                detail="Invitation is closed.",
            )
        body: Body = await self._body(request=request)
        raw_arguments: JsonValue = body.get("arguments", [])
        raw_cwd: JsonValue = body.get("cwd", "")
        if not isinstance(raw_arguments, list) or not isinstance(raw_cwd, str):
            raise HTTPException(
                status_code=400,
                detail="Give arguments and cwd.",
            )
        arguments: tuple[str, ...] = tuple(
            value for value in raw_arguments if isinstance(value, str)
        )
        if len(arguments) != len(raw_arguments) or not arguments:
            raise HTTPException(
                status_code=400,
                detail="Arguments must be text.",
            )
        roots_value: JsonValue | None = grant.policy.get("folders")
        roots: tuple[Path, ...] = self._resolved_roots(value=roots_value)
        if not roots:
            raise HTTPException(status_code=403, detail="No folder is shared.")
        cwd: Path = (roots[0] if not raw_cwd else Path(raw_cwd)).resolve()
        if not any(cwd == root or root in cwd.parents for root in roots):
            raise HTTPException(
                status_code=403,
                detail="Folder is outside the grant.",
            )
        command_name: str = Path(arguments[0]).name
        if command_name not in GrantConstants.read_commands:
            raise HTTPException(
                status_code=403,
                detail="Command is outside policy.",
            )
        status: int
        output: str
        error: str
        status, output, error = await to_thread(
            self._broker_command,
            arguments=arguments,
            cwd=cwd,
            roots=roots,
        )
        return self._json(
            body={
                "exitCode": status,
                "stdout": output[: GrantConstants.maximum_output],
                "stderr": error[: GrantConstants.maximum_output],
                "receiver": grant.receiver,
            },
        )

    async def redeem_uri(self, request: Request) -> JSONResponse:
        """Verify and run a URI that was pasted in.

        Args:
            request: Request whose body carries the ``uri``.

        Returns:
            The command's widgets.

        Raises:
            HTTPException: When the request or pasted URI is invalid.

        """
        body: Body = await self._body(request=request)
        uri: JsonValue = body.get("uri", "")
        if not isinstance(uri, str) or not uri:
            raise HTTPException(
                status_code=ApiConstants.bad_request,
                detail="Paste a URI to redeem.",
            )
        return await self._result(
            work=lambda: self._registry().redeem(uri=uri),
        )

    @staticmethod
    def _resolved_roots(*, value: JsonValue | None) -> tuple[Path, ...]:
        """Resolve policy roots outside the asynchronous handler.

        Args:
            value: Raw ``roots`` policy list from the saved grant.

        Returns:
            Resolved root paths, or empty when the value is malformed.

        """
        if not isinstance(value, list):
            return ()
        roots: list[Path] = []
        for item in value:
            if not isinstance(item, str):
                return ()
            roots.append(Path(item).resolve())
        return tuple(roots)

    @staticmethod
    def _broker_command(
        *,
        arguments: tuple[str, ...],
        cwd: Path,
        roots: tuple[Path, ...],
    ) -> tuple[int, str, str]:
        """Run one cross-platform read operation without a child process.

        Args:
            arguments: Command argv, where the first word names the
                operation.
            cwd: Working directory relative paths resolve against.
            roots: Policy roots the target must stay inside.

        Returns:
            Exit status, standard output, and standard error text.

        """
        command: str = arguments[0]
        target: Path = (
            cwd if len(arguments) == 1 else (cwd / arguments[1]).resolve()
        )
        if len(arguments) > ApiConstants.broker_arguments or not any(
            target == root or root in target.parents for root in roots
        ):
            return 2, "", "Path or arguments are outside policy.\n"
        try:
            if command == "pwd":
                return 0, f"{cwd}\n", ""
            if command == "ls":
                names: str = "\n".join(
                    sorted(item.name for item in target.iterdir()),
                )
                return 0, names + ("\n" if names else ""), ""
            if command == "cat":
                return 0, target.read_text(encoding="utf-8"), ""
        except (OSError, UnicodeError) as exception:
            return 1, "", f"{exception}\n"
        else:
            details: stat_result = target.stat()
            return (
                0,
                f"path={target}\nsize={details.st_size}\n"
                f"mode={details.st_mode:o}\n",
                "",
            )

    @staticmethod
    async def _body(*, request: Request) -> Body:
        """Read a request body that must be a JSON object.

        Args:
            request: The request.

        Returns:
            The decoded object.

        Raises:
            HTTPException: When the body is not a JSON object.

        """
        try:
            decoded: JsonValue = cast(
                typ="JsonValue",
                val=await request.json(),
            )
        except ValueError as error:
            raise HTTPException(
                status_code=ApiConstants.bad_request,
                detail="The request body must be JSON.",
            ) from error
        if not isinstance(decoded, dict):
            raise HTTPException(
                status_code=ApiConstants.bad_request,
                detail="The request body must be a JSON object.",
            )
        return decoded

    @staticmethod
    def _values(*, body: Body) -> dict[str, str]:
        """Read the ``values`` object of a body as text.

        Args:
            body: The decoded body.

        Returns:
            Each value as text.

        Raises:
            HTTPException: When ``values`` is not an object.

        """
        raw: JsonValue = body.get("values", {})
        if not isinstance(raw, dict):
            raise HTTPException(
                status_code=ApiConstants.bad_request,
                detail="'values' must be an object.",
            )
        return {
            name: "" if value is None else str(object=value)
            for name, value in raw.items()
        }

    @staticmethod
    def _object(*, body: Body, name: str) -> dict[str, JsonValue]:
        """Read optional policy/property metadata as a JSON object.

        Args:
            body: Decoded request body.
            name: Field to read.

        Returns:
            Independent metadata mapping.

        Raises:
            HTTPException: When the field is not an object.

        """
        raw: JsonValue = body.get(name, {})
        if not isinstance(raw, dict):
            raise HTTPException(
                status_code=ApiConstants.bad_request,
                detail=f"'{name}' must be an object.",
            )
        return dict(raw)

    @staticmethod
    def _fail(*, error: CommandError) -> HTTPException:
        """Turn a command failure into an HTTP error.

        Args:
            error: The failure.

        Returns:
            The error to raise.

        """
        return HTTPException(status_code=error.status, detail=error.message)

    @staticmethod
    def _json(*, body: Body) -> JSONResponse:
        """Wrap live data so no cache keeps it.

        Args:
            body: The data.

        Returns:
            The response.

        """
        return JSONResponse(content=body, headers=ApiConstants.no_store)

    def _registry(self) -> UriRegistry:
        """Return the one URI registry, building it on first use.

        Returns:
            The registry shared by every request.

        Raises:
            HTTPException: When URI support is not installed.

        """
        with self._lock:
            if self._uris is None:
                try:
                    self._uris = self._uri_factory()
                except ImportError as error:
                    raise HTTPException(
                        status_code=ApiConstants.not_implemented,
                        detail=("URI support needs the bowman package."),
                    ) from error
            return self._uris

    async def _result(
        self,
        *,
        work: Callable[[], CommandResult],
    ) -> JSONResponse:
        """Run blocking command work off the event loop.

        Args:
            work: The work to run.

        Returns:
            The widgets the work produced.

        Raises:
            HTTPException: When the command work fails.
            _fail: When command execution reports a command failure.

        """
        try:
            result: CommandResult = await to_thread(work)
        except CommandError as error:
            raise self._fail(error=error) from error
        return self._json(body=result.as_json())
