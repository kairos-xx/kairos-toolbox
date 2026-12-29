# Copyright (c) 2026 Project contributors.
"""Issue named, expiring invitations through District's URI policy engine."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from base64 import urlsafe_b64encode
from dataclasses import dataclass, field
from datetime import UTC, datetime
from json import dumps
from pathlib import Path
from re import fullmatch
from sys import stderr, stdout
from typing import TYPE_CHECKING, Final, final
from urllib.parse import urlsplit
from zlib import compress

from .district_commands import CommandError, DistrictCommands
from .identity import IdentityStore
from .public_link import PublicSessionLink, invitation_link, public_base
from .storage import DistrictDatabase
from .uri_registry import IssuedUri, UriCreation, UriRegistry

if TYPE_CHECKING:
    from collections.abc import Callable
    from re import Match
    from urllib.parse import SplitResult

    from .core import District
    from .json_config import JsonValue
    from .widgets import CommandResult


@final
class Constants:
    """Group invitation input constraints.

    Attributes:
        name_pattern: Receiver labels accepted as private metadata.
        duration_pattern: Compact duration syntax accepted by the CLI.
        duration_units: Seconds represented by each duration suffix.

    """

    name_pattern: Final[str] = r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}"
    duration_pattern: Final[str] = r"([1-9][0-9]*)([smhd])"
    duration_units: Final[dict[str, int]] = {
        "s": 1,
        "m": 60,
        "h": 3600,
        "d": 86_400,
    }


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class TunnelPolicy:
    """Authorization requested for a future receiver tunnel.

    Attributes:
        access: ``observe`` or ``control`` access class.
        folders: Canonical folder roots visible through the tunnel.
        write_files: Whether file mutation is permitted inside those roots.
        shell_input: Whether interactive shell input is permitted.
        execute_commands: Whether starting commands is permitted.
        network_access: Whether the grant may use external networks.
        elevation: Whether privilege elevation is permitted.
        device_access: Whether device nodes are permitted.

    """

    access: str
    folders: tuple[str, ...]
    write_files: bool
    shell_input: bool
    execute_commands: bool
    network_access: bool = False
    elevation: bool = False
    device_access: bool = False

    def as_policy(self) -> dict[str, JsonValue]:
        """Render JSON-compatible authorization fields.

        Returns:
            Policy fields stored beside the signed capability.

        Raises:
            ValueError: When policy combinations or folder roots are unsafe.

        """
        if self.access not in {"observe", "control"}:
            msg: str = f"invalid invitation access: {self.access!r}"
            raise ValueError(msg)
        if self.access == "observe" and (
            self.write_files or self.shell_input or self.execute_commands
        ):
            msg = "observe invitations cannot mutate files or control a shell"
            raise ValueError(msg)
        roots: list[str] = []
        for folder in self.folders:
            path: Path = Path(folder).expanduser()
            if not path.is_absolute():
                msg = f"invitation folder must be absolute: {folder!r}"
                raise ValueError(msg)
            if not self.device_access and (
                path == Path("/dev") or Path("/dev") in path.parents
            ):
                msg = "device folders require explicit device access"
                raise ValueError(msg)
            roots.append(str(object=path.resolve(strict=False)))
        serialized_roots: list[JsonValue] = [*roots]
        return {
            "access": self.access,
            "folders": serialized_roots,
            "writeFiles": self.write_files,
            "shellInput": self.shell_input,
            "executeCommands": self.execute_commands,
            "networkAccess": self.network_access,
            "elevation": self.elevation,
            "deviceAccess": self.device_access,
        }


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class WebAccessPolicy:
    """Restrict browser presentation independently from tunnel access.

    Attributes:
        mode: Browser surface tier, ``lite`` or ``full``.
        additional_sessions: Extra District sessions the browser may view.

    """

    mode: str = "lite"
    additional_sessions: tuple[str, ...] = ()

    def as_policy(self, *, primary_session: str) -> dict[str, JsonValue]:
        """Render the browser surfaces and District allowlist.

        Args:
            primary_session: District session the invitation was issued for.

        Returns:
            Serializable web policy with mode, sessions and surfaces.

        Raises:
            ValueError: When the mode is unknown or a shared District id is
                malformed.

        """
        if self.mode not in {"lite", "full"}:
            msg: str = f"invalid web access mode: {self.mode!r}"
            raise ValueError(msg)
        sessions: list[JsonValue] = list(
            dict.fromkeys((primary_session, *self.additional_sessions)),
        )
        for session in sessions:
            if (
                not isinstance(session, str)
                or fullmatch(pattern=Constants.name_pattern, string=session)
                is None
            ):
                msg = f"invalid shared District id: {session!r}"
                raise ValueError(msg)
        surfaces: list[JsonValue] = ["shell", "history", "metrics"]
        if self.mode == "full":
            surfaces.extend(("dashboard", "activity"))
        return {"mode": self.mode, "sessions": sessions, "surfaces": surfaces}


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class InvitationRequest:
    """Describe one receiver and its existing URI policies.

    Attributes:
        session_id: District shell shared by the invitation.
        receiver_name: Private, human-chosen receiver label.
        receiver_kind: Private receiver classification such as ``agent``.
        ttl_seconds: Cryptographically enforced invitation lifetime.
        tunnel: Authorization for a future receiver tunnel.
        web: Browser surface policy applied beside the tunnel.
        short: Whether Bowman may shorten the signed URI.
        single_use: Whether first redemption spends the invitation.

    """

    session_id: str
    receiver_name: str
    receiver_kind: str
    ttl_seconds: int
    tunnel: TunnelPolicy
    web: WebAccessPolicy = field(default_factory=WebAccessPolicy)
    short: bool = False
    single_use: bool = True


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class InvitationUse:
    """Result and receiver instance assigned to one redemption.

    Attributes:
        receiver: Private receiver instance label for this redemption.
        number: Monotonic redemption number within the invitation.
        result: Canonical District command result.

    """

    receiver: str
    number: int
    result: CommandResult


@final
class InvitationIssuer:
    """Create shell invitations in the canonical capability store."""

    def __init__(self, *, registry: UriRegistry) -> None:
        """Bind the invitation facade to the existing URI registry.

        Args:
            registry: Canonical signed-URI policy implementation.

        """
        self._registry: UriRegistry = registry

    def issue(self, *, request: InvitationRequest) -> IssuedUri:
        """Issue an invitation without putting receiver data in its URI.

        Args:
            request: Session, receiver presentation, and policy choices.

        Returns:
            Active signed view capability.

        Raises:
            ValueError: When receiver presentation or policy is malformed.

        """
        self._validate_label(name="receiver name", value=request.receiver_name)
        self._validate_label(name="receiver kind", value=request.receiver_kind)
        tunnel: dict[str, JsonValue] = request.tunnel.as_policy()
        return self._registry.create(
            command="view",
            values={"session": request.session_id},
            ttl_seconds=request.ttl_seconds,
            creation=UriCreation(
                confirmed=False,
                single_use=request.single_use,
                short=request.short,
                policies={
                    "tunnel": tunnel,
                    "web": request.web.as_policy(
                        primary_session=request.session_id,
                    ),
                },
                properties={
                    "receiverName": request.receiver_name,
                    "receiverKind": request.receiver_kind,
                },
            ),
        )

    def redeem(self, *, invitation_id: str) -> InvitationUse:
        """Redeem an invitation and assign its private receiver instance.

        Args:
            invitation_id: High-entropy capability identifier.

        Returns:
            Command result and stable use-order receiver label.

        """
        result: CommandResult = self._registry.run(uri_id=invitation_id)
        ticket: IssuedUri = self._registry.get(uri_id=invitation_id)
        base: object = ticket.properties.get("receiverName", "receiver")
        receiver: str = str(object=base)
        if ticket.policies.get("singleUse") is False:
            receiver = f"{receiver}_{ticket.use_count:02d}"
        return InvitationUse(
            receiver=receiver,
            number=ticket.use_count,
            result=result,
        )

    @staticmethod
    def _validate_label(*, name: str, value: str) -> None:
        """Validate one private receiver label.

        Args:
            name: Label name used in an error.
            value: Label value to validate.

        Raises:
            ValueError: When the label is not bounded and portable.

        """
        if fullmatch(pattern=Constants.name_pattern, string=value) is None:
            msg: str = f"invalid {name}: {value!r}"
            raise ValueError(msg)


def duration_seconds(*, value: str) -> int:
    """Convert a compact duration such as ``1h`` to seconds.

    Args:
        value: Positive integer plus ``s``, ``m``, ``h`` or ``d``.

    Returns:
        Duration in seconds.

    Raises:
        ValueError: When the duration syntax is invalid.

    """
    match: Match[str] | None = fullmatch(
        pattern=Constants.duration_pattern,
        string=value,
    )
    if match is None:
        msg: str = "duration must use a positive number plus s, m, h, or d"
        raise ValueError(msg)
    return int(match.group(1)) * Constants.duration_units[match.group(2)]


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class LanHint:
    """Where a receiver on the host's own network can reach it.

    Attributes:
        origin: Origin of the host's local-network listener.
        host_id: Identity the receiver confirms before using ``origin``.

    """

    origin: str
    host_id: str


def host_descriptor(
    *,
    address: str,
    port: int,
    invitation: str,
    scheme: str = "http",
    lan: LanHint | None = None,
) -> str:
    """Encode a lite-compatible route carrying an invitation capability.

    Args:
        address: District web host address.
        port: District web host port.
        invitation: High-entropy invitation identifier.
        scheme: Validated HTTP transport used by the receiver.
        lan: The host's local-network listener. A receiver on that network
            connects there directly instead of through ``address``.

    Returns:
        Versioned compressed route descriptor.

    """
    metadata: dict[str, str] = {"scheme": scheme, "invitation": invitation}
    if lan is not None:
        metadata["lan"] = lan.origin
        metadata["hostId"] = lan.host_id
    document: bytes = dumps(
        obj={"v": 1, "address": address, "port": port, "metadata": metadata},
        separators=(",", ":"),
        sort_keys=True,
    ).encode(encoding="utf-8")
    return "dlh1." + urlsafe_b64encode(s=compress(document)).decode(
        encoding="ascii",
    ).rstrip("=")


def invitation_descriptor(
    *,
    home: Path,
    server: tuple[int, str, str, int, str],
    invitation: str,
) -> str:
    """Encode the route a receiver should use to redeem one invitation.

    The permanent public origin is the primary route, so the receiver can
    reach the host from anywhere. The host's local address rides along as a
    hint, and the receiver prefers it when it is on the same network.

    Args:
        home: Home directory owning District state.
        server: The running dashboard's record.
        invitation: High-entropy invitation identifier.

    Returns:
        Versioned compressed route descriptor.

    """
    local: str = f"http://{server[2]}:{server[3]}"
    reachable: bool = server[2] not in {"127.0.0.1", "::1", "localhost"}
    public: str | None = public_base(home=home)
    if public is None:
        return host_descriptor(
            address=server[2],
            port=server[3],
            invitation=invitation,
        )
    parts: SplitResult = urlsplit(url=public)
    return host_descriptor(
        address=parts.hostname or "",
        port=parts.port or 443,
        invitation=invitation,
        scheme="https",
        lan=(
            LanHint(origin=local, host_id=IdentityStore(home=home).host_id())
            if reachable
            else None
        ),
    )


def parser() -> ArgumentParser:
    """Build the invitation command parser.

    Returns:
        Parser for ``district --invite`` arguments.

    """
    result: ArgumentParser = ArgumentParser(prog="district --invite")
    _ = result.add_argument("session_id")
    _ = result.add_argument("--name", required=True)
    _ = result.add_argument("--kind", default="agent")
    _ = result.add_argument("--for", dest="duration", default="1h")
    _ = result.add_argument(
        "--access",
        choices=("observe", "control"),
        default="observe",
    )
    _ = result.add_argument("--folder", action="append", default=[])
    _ = result.add_argument("--write-files", action="store_true")
    _ = result.add_argument("--shell-input", action="store_true")
    _ = result.add_argument("--execute-commands", action="store_true")
    _ = result.add_argument("--network", action="store_true")
    _ = result.add_argument("--elevation", action="store_true")
    _ = result.add_argument("--devices", action="store_true")
    _ = result.add_argument("--short", action="store_true")
    _ = result.add_argument("--multiple", action="store_true")
    _ = result.add_argument(
        "--web-mode",
        choices=("lite", "full"),
        default="lite",
    )
    _ = result.add_argument("--share-district", action="append", default=[])
    _ = result.add_argument("--json", action="store_true")
    return result


def run_cli(
    *,
    arguments: tuple[str, ...],
    home: Path,
    service: District,
    clock: Callable[[], datetime] | None = None,
) -> int:
    """Issue and print one invitation through the existing policy engine.

    Args:
        arguments: Invitation arguments after ``--invite``.
        home: District state owner.
        service: District service used to validate the shared shell.
        clock: Optional deterministic clock for tests.

    Returns:
        Process exit status.

    """
    try:
        options: Namespace = parser().parse_args(args=arguments)
        now: Callable[[], datetime] = (
            (lambda: datetime.now(tz=UTC)) if clock is None else clock
        )
        ticket: IssuedUri = InvitationIssuer(
            registry=UriRegistry(
                commands=DistrictCommands(service=service, home=home),
                home=home,
                clock=now,
            ),
        ).issue(
            request=InvitationRequest(
                session_id=str(object=options.session_id),
                receiver_name=str(object=options.name),
                receiver_kind=str(object=options.kind),
                ttl_seconds=duration_seconds(
                    value=str(object=options.duration),
                ),
                tunnel=TunnelPolicy(
                    access=str(object=options.access),
                    folders=tuple(str(object=item) for item in options.folder),
                    write_files=bool(options.write_files),
                    shell_input=bool(options.shell_input),
                    execute_commands=bool(options.execute_commands),
                    network_access=bool(options.network),
                    elevation=bool(options.elevation),
                    device_access=bool(options.devices),
                ),
                web=WebAccessPolicy(
                    mode=str(object=options.web_mode),
                    additional_sessions=tuple(
                        str(object=item) for item in options.share_district
                    ),
                ),
                short=bool(options.short),
                single_use=not bool(options.multiple),
            ),
        )
    except (CommandError, ValueError) as error:
        _ = stderr.write(f"district --invite: {error}\n")
        return 2
    if bool(options.json):
        document: dict[str, JsonValue] = ticket.as_json()
        public: PublicSessionLink | None = invitation_link(
            home=home,
            invitation_id=ticket.id,
        )
        if public is not None:
            document["invitationUrl"] = public.url
            document["shortUrl"] = public.short_url
        server: tuple[int, str, str, int, str] | None = DistrictDatabase(
            home=home,
        ).web_server()
        if server is not None:
            token: str = invitation_descriptor(
                home=home,
                server=server,
                invitation=ticket.id,
            )
            document["shellUri"] = (
                f"district://session/v1/{options.session_id}"
                f"?shell&connect&host={token}"
            )
            document["shellUrl"] = (
                f"http://{server[2]}:{server[3]}/district/session/v1/"
                f"{options.session_id}?shell&connect&host={token}"
            )
        _ = stdout.write(dumps(obj=document, sort_keys=True) + "\n")
        return 0
    server = DistrictDatabase(home=home).web_server()
    links: str = ""
    public = invitation_link(home=home, invitation_id=ticket.id)
    if public is not None:
        links += (
            f"Invitation URL: {public.url}\nShort URL: {public.short_url}\n"
        )
    if server is not None:
        token = invitation_descriptor(
            home=home,
            server=server,
            invitation=ticket.id,
        )
        links = (
            f"Shell URI: district://session/v1/{options.session_id}"
            f"?shell&connect&host={token}\n"
            f"Shell URL: http://{server[2]}:{server[3]}/district/session/v1/"
            f"{options.session_id}?shell&connect&host={token}\n"
        )
    _ = stdout.write(
        f"Invitation {ticket.id}\n"
        f"Receiver: {options.name} ({options.kind})\n"
        f"Policy: {options.access} · expires {ticket.expires_at.isoformat()}\n"
        f"Invitation URI: {ticket.uri}\n"
        f"{links}",
    )
    return 0
