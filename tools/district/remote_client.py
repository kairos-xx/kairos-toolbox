# Copyright (c) 2026 Project contributors.
"""Receiver-side persistent client for invitation-authorized tunnels."""

from __future__ import annotations

from base64 import urlsafe_b64decode
from dataclasses import dataclass
from datetime import UTC, datetime
from http.client import HTTPConnection, HTTPResponse, HTTPSConnection
from json import dumps, loads
from shlex import split
from socket import create_connection
from sys import stderr, stdin, stdout
from time import monotonic, sleep
from typing import TYPE_CHECKING, Final, cast, final
from urllib.parse import SplitResult, urlsplit
from zlib import decompress

from .product import secure_private_file, state_directory

if TYPE_CHECKING:
    from pathlib import Path

    from .json_config import JsonValue


@final
class Constants:
    """Group receiver protocol and persistence constants.

    Attributes:
        host_prefix: Versioned compressed host descriptor prefix.
        directory: Private state directory for receiver grants.
        timeout: Network operation timeout in seconds.
        lan_timeout: How long to wait for a host's local address before
            using its public route, in seconds.
        bad_response: First HTTP client/server error status.

    """

    host_prefix: Final[str] = "dlh1."
    directory: Final[str] = "remote-receivers"
    timeout: Final[int] = 30
    lan_timeout: Final[float] = 0.6
    bad_response: Final[int] = 400


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class HostRoute:
    """Decoded host route and invitation capability.

    Attributes:
        base_url: HTTP(S) origin serving District.
        invitation: High-entropy invitation identifier.
        lan_url: Origin of the host's local-network listener, if it has one.
        host_id: Identity that listener must report before it is trusted.

    """

    base_url: str
    invitation: str
    lan_url: str | None = None
    host_id: str | None = None

    @classmethod
    def decode(cls, *, token: str) -> HostRoute:
        """Decode the lite-compatible compressed host token.

        Args:
            token: Versioned URL-safe compressed descriptor.

        Returns:
            Validated route and invitation.

        Raises:
            TypeError: When required routing data is absent.
            ValueError: When the compressed payload cannot be decoded.

        """
        if not token.startswith(Constants.host_prefix):
            msg: str = "invalid District host descriptor"
            raise TypeError(msg)
        payload: str = token.removeprefix(Constants.host_prefix)
        raw: bytes = decompress(
            urlsafe_b64decode(s=payload + "=" * (-len(payload) % 4)),
        )
        document: dict[str, object] = cast(
            typ="dict[str, object]",
            val=loads(s=raw.decode(encoding="utf-8")),
        )
        metadata: object = document.get("metadata")
        address: object = document.get("address")
        port: object = document.get("port")
        if not isinstance(metadata, dict):
            msg = "host descriptor has no metadata"
            raise TypeError(msg)
        values: dict[object, object] = cast(
            typ="dict[object, object]",
            val=metadata,
        )
        invitation: object = values.get("invitation")
        scheme: object = values.get("scheme", "https")
        if (
            not isinstance(address, str)
            or not isinstance(port, int)
            or not isinstance(invitation, str)
            or not isinstance(scheme, str)
            or scheme not in {"http", "https"}
        ):
            msg = "host descriptor lacks a usable route or invitation"
            raise TypeError(msg)
        lan: object = values.get("lan")
        host_id: object = values.get("hostId")
        base_url: str = f"{scheme}://{address}:{port}"
        if (
            isinstance(lan, str)
            and lan.startswith("http://")
            and isinstance(host_id, str)
            and host_id
        ):
            return cls(
                base_url=base_url,
                invitation=invitation,
                lan_url=lan,
                host_id=host_id,
            )
        return cls(base_url=base_url, invitation=invitation)


@final
class RemoteReceiver:
    """Persist grants and run policy-checked remote commands."""

    def __init__(self, *, home: Path) -> None:
        """Bind receiver state to one local user.

        Args:
            home: Local receiver home.

        """
        self._directory: Path = (
            state_directory(home=home) / Constants.directory
        )
        self._directory.mkdir(parents=True, exist_ok=True)

    def connect(self, *, session_id: str, host: str) -> dict[str, JsonValue]:
        """Redeem an invitation and persist its scoped grant.

        Args:
            session_id: Remote District shell identifier.
            host: Compressed route containing the invitation ID.

        Returns:
            Stored receiver document.

        Raises:
            TypeError: When the host descriptor or returned grant is
                malformed.

        """
        route: HostRoute = HostRoute.decode(token=host)
        base_url: str = self._base(
            base_url=route.base_url,
            lan_url=route.lan_url,
            host_id=route.host_id,
        )
        response: dict[str, JsonValue] = self._request(
            url=f"{base_url}/api/invitations/{route.invitation}/redeem",
            body={},
            token=None,
        )
        response = self._await_approval(
            base_url=base_url,
            invitation=route.invitation,
            response=response,
        )
        invitation: JsonValue | None = response.get("invitation")
        if not isinstance(invitation, dict):
            msg: str = "host did not return an invitation grant"
            raise TypeError(msg)
        grant: JsonValue | None = invitation.get("grant")
        if not isinstance(grant, dict) or grant.get("session") != session_id:
            msg = "host returned a grant for another shell"
            raise TypeError(msg)
        document: dict[str, JsonValue] = {
            "baseUrl": route.base_url,
            "grant": dict(grant),
        }
        if route.lan_url is not None and route.host_id is not None:
            document["lanUrl"] = route.lan_url
            document["hostId"] = route.host_id
        path: Path = self._path(session_id=session_id)
        _ = path.write_text(
            data=dumps(obj=document, separators=(",", ":"), sort_keys=True),
            encoding="utf-8",
        )
        secure_private_file(path=path)
        return document

    def execute(
        self,
        *,
        session_id: str,
        arguments: tuple[str, ...],
        cwd: str = "",
    ) -> int:
        """Execute one argv request with a saved unexpired grant.

        Args:
            session_id: Remote District shell identifier.
            arguments: Command and arguments, never shell-parsed remotely.
            cwd: Optional absolute directory inside an allowed root.

        Returns:
            Remote process exit status.

        Raises:
            TypeError: When the saved grant is malformed or incomplete.
            ValueError: When the saved grant has expired or the host refuses
                the request.

        """
        document: dict[str, JsonValue] = self._load(session_id=session_id)
        grant: JsonValue | None = document.get("grant")
        base_url: JsonValue | None = document.get("baseUrl")
        if not isinstance(grant, dict) or not isinstance(base_url, str):
            msg: str = "saved District receiver grant is malformed"
            raise TypeError(msg)
        token: JsonValue | None = grant.get("token")
        expires: JsonValue | None = grant.get("expiresAt")
        if not isinstance(token, str) or not isinstance(expires, str):
            msg = "saved District receiver grant is incomplete"
            raise TypeError(msg)
        if datetime.fromisoformat(expires) <= datetime.now(tz=UTC):
            msg = "saved District receiver grant has expired"
            raise ValueError(msg)
        body: dict[str, JsonValue] = {
            "arguments": [
                cast(typ="JsonValue", val=argument) for argument in arguments
            ],
            "cwd": cwd,
        }
        lan_url: JsonValue | None = document.get("lanUrl")
        host_id: JsonValue | None = document.get("hostId")
        response: dict[str, JsonValue] = self._request(
            url=(
                self._base(
                    base_url=base_url,
                    lan_url=lan_url if isinstance(lan_url, str) else None,
                    host_id=host_id if isinstance(host_id, str) else None,
                )
                + f"/api/tunnel/v1/{session_id}/command"
            ),
            body=body,
            token=token,
        )
        output: JsonValue | None = response.get("stdout")
        error: JsonValue | None = response.get("stderr")
        status: JsonValue | None = response.get("exitCode")
        if isinstance(output, str):
            _ = stdout.write(output)
        if isinstance(error, str):
            _ = stderr.write(error)
        return status if isinstance(status, int) else 1

    def shell(self, *, session_id: str) -> int:
        """Run a small local REPL over policy-checked argv requests.

        Args:
            session_id: Remote District shell identifier.

        Returns:
            Exit status after EOF or ``exit``.

        """
        while True:
            _ = stdout.write(f"district {session_id}> ")
            stdout.flush()
            line: str = stdin.readline()
            if not line or line.strip() in {"exit", "quit"}:
                return 0
            arguments: tuple[str, ...] = tuple(split(s=line))
            if arguments:
                _ = self.execute(session_id=session_id, arguments=arguments)

    def has(self, *, session_id: str) -> bool:
        """Return whether saved receiver state exists.

        Args:
            session_id: Remote District shell identifier.

        Returns:
            Whether a local grant document exists.

        """
        return self._path(session_id=session_id).is_file()

    @staticmethod
    def _base(
        *,
        base_url: str,
        lan_url: str | None,
        host_id: str | None,
    ) -> str:
        """Pick the route to the host: its local address when it is nearby.

        The local address is used only when it answers quickly and reports
        the host's identity, because a private address such as
        ``192.168.1.20`` also exists on unrelated networks. The public route
        is the fallback, so being away from home changes nothing.

        Args:
            base_url: The host's public origin.
            lan_url: The host's local-network origin, if it has one.
            host_id: Identity the local listener must report.

        Returns:
            The origin requests are sent to.

        """
        if lan_url is None or host_id is None:
            return base_url
        parts: SplitResult = urlsplit(url=lan_url)
        if parts.hostname is None:
            return base_url
        try:
            with create_connection(
                address=(parts.hostname, parts.port or 80),
                timeout=Constants.lan_timeout,
            ):
                pass
            connection: HTTPConnection = HTTPConnection(
                host=parts.hostname,
                port=parts.port,
                timeout=Constants.lan_timeout,
            )
            try:
                connection.request(method="GET", url="/health")
                reply: HTTPResponse = connection.getresponse()
                document: object = loads(
                    s=reply.read().decode(encoding="utf-8"),
                )
            finally:
                connection.close()
        except (OSError, ValueError):
            return base_url
        confirmed: bool = (
            isinstance(document, dict)
            and cast(typ="dict[str, object]", val=document).get("hostId")
            == host_id
        )
        return lan_url.rstrip("/") if confirmed else base_url

    @staticmethod
    def _request(
        *,
        url: str,
        body: dict[str, JsonValue],
        token: str | None,
    ) -> dict[str, JsonValue]:
        """POST JSON and return a JSON object.

        Args:
            url: Absolute endpoint URL.
            body: JSON request body.
            token: Optional bearer token.

        Returns:
            Decoded response object.

        Raises:
            TypeError: When the host returns a non-object JSON payload.
            ValueError: When the host refuses or returns malformed data.

        """
        parts: SplitResult = urlsplit(url=url)
        if parts.scheme not in {"http", "https"} or parts.hostname is None:
            msg = "District tunnel URL must use HTTP or HTTPS"
            raise ValueError(msg)
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        connection: HTTPConnection = (
            HTTPSConnection(
                host=parts.hostname,
                port=parts.port,
                timeout=Constants.timeout,
            )
            if parts.scheme == "https"
            else HTTPConnection(
                host=parts.hostname,
                port=parts.port,
                timeout=Constants.timeout,
            )
        )
        try:
            connection.request(
                method="POST",
                url=parts.path or "/",
                body=dumps(obj=body).encode(encoding="utf-8"),
                headers=headers,
            )
            response: HTTPResponse = connection.getresponse()
            if response.status >= Constants.bad_response:
                msg = (
                    f"District tunnel refused request: HTTP {response.status}"
                )
                raise ValueError(msg)
            decoded: object = loads(s=response.read().decode(encoding="utf-8"))
        except (TimeoutError, OSError) as error:
            msg: str = f"District tunnel request failed: {error}"
            raise ValueError(msg) from error
        finally:
            connection.close()
        if not isinstance(decoded, dict):
            msg = "District tunnel returned malformed JSON"
            raise TypeError(msg)
        return cast(typ="dict[str, JsonValue]", val=decoded)

    def _await_approval(
        self,
        *,
        base_url: str,
        invitation: str,
        response: dict[str, JsonValue],
    ) -> dict[str, JsonValue]:
        """Display and poll one six-digit reverse-approval challenge.

        Args:
            base_url: Host base URL decoded from the descriptor.
            invitation: Invitation identifier being redeemed.
            response: First redeem response, possibly pending approval.

        Returns:
            The final redeem response once the host decides.

        Raises:
            TimeoutError: When the host keeps the request pending beyond the
                polling deadline.

        """
        request_id: JsonValue | None = response.get("requestId")
        code: JsonValue | None = response.get("code")
        if not isinstance(request_id, str) or not isinstance(code, str):
            return response
        _ = stdout.write(
            f"Approval code: {code}\nWaiting for the District host...\n",
        )
        deadline: float = monotonic() + 300
        current: dict[str, JsonValue] = response
        while current.get("pending") is True and monotonic() < deadline:
            sleep(1)
            current = self._request(
                url=f"{base_url}/api/invitations/{invitation}/redeem",
                body={"requestId": request_id},
                token=None,
            )
        if current.get("pending") is True:
            msg: str = "District invitation approval timed out"
            raise TimeoutError(msg)
        return current

    def _load(self, *, session_id: str) -> dict[str, JsonValue]:
        """Load one saved receiver document.

        Args:
            session_id: Remote District shell identifier.

        Returns:
            Parsed receiver document.

        """
        return cast(
            typ="dict[str, JsonValue]",
            val=loads(
                s=self._path(session_id=session_id).read_text(
                    encoding="utf-8",
                ),
            ),
        )

    def _path(self, *, session_id: str) -> Path:
        """Return the private receiver file for one session.

        Args:
            session_id: Remote District shell identifier.

        Returns:
            Receiver file path.

        """
        return self._directory / f"{session_id}.json"
