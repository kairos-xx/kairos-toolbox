"""Standard-library receiver tunnel client used by the lite archive."""

from __future__ import annotations

from datetime import UTC, datetime
from http.client import HTTPConnection, HTTPResponse, HTTPSConnection
from json import dumps, loads
from shlex import split
from sys import stderr, stdin, stdout
from time import monotonic, sleep
from typing import TYPE_CHECKING, Final, cast, final
from urllib.parse import SplitResult, urlsplit

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path
type JsonValue = (
    bool
    | int
    | float
    | str
    | list["JsonValue"]
    | dict[str, "JsonValue"]
    | None
)


@final
class Constants:
    """Group module-level constants.

    Attributes:
        bad_response: Grouped module constant.

    """

    bad_response: Final = 400


class Receiver:
    """Persist invitation grants and call policy-enforced host endpoints."""

    def __init__(self, *, home: Path) -> None:
        """Create the private receiver state directory.

        Args:
            home: Receiver home directory.

        """
        self._directory: Path = home / ".district" / "remote-receivers"
        self._directory.mkdir(mode=448, parents=True, exist_ok=True)

    def connect(
        self,
        *,
        session_id: str,
        address: str,
        port: int,
        metadata: Mapping[str, str],
    ) -> None:
        """Redeem and save the invitation carried by a host descriptor.

        Args:
            session_id: Remote shell identifier.
            address: Host IP address.
            port: Host HTTP(S) port.
            metadata: Route metadata containing scheme and invitation.

        Raises:
            TimeoutError: When the host keeps the invitation pending beyond
                the approval deadline.
            TypeError: When the descriptor or returned grant is malformed.

        """
        invitation: str = metadata.get("invitation", "")
        scheme: str = metadata.get("scheme", "https")
        if not invitation or scheme not in {"http", "https"}:
            msg: str = "host descriptor lacks invitation or scheme"
            raise TypeError(msg)
        base_url: str = f"{scheme}://{address}:{port}"
        response: dict[str, JsonValue] = self._request(
            url=f"{base_url}/api/invitations/{invitation}/redeem",
            body={},
            token=None,
        )
        request_id: JsonValue | None = response.get("requestId")
        code: JsonValue | None = response.get("code")
        if isinstance(request_id, str) and isinstance(code, str):
            _ = stdout.write(
                f"Approval code: {code}\nWaiting for the District host...\n",
            )
            deadline: float = monotonic() + 300
            while response.get("pending") is True and monotonic() < deadline:
                sleep(1)
                response = self._request(
                    url=f"{base_url}/api/invitations/{invitation}/redeem",
                    body={"requestId": request_id},
                    token=None,
                )
            if response.get("pending") is True:
                msg = "District invitation approval timed out"
                raise TimeoutError(msg)
        invitation_result: JsonValue | None = response.get("invitation")
        if not isinstance(invitation_result, dict):
            msg = "host did not return a receiver grant"
            raise TypeError(msg)
        grant: JsonValue | None = invitation_result.get("grant")
        if not isinstance(grant, dict) or grant.get("session") != session_id:
            msg = "host returned a grant for another shell"
            raise TypeError(msg)
        path: Path = self._path(session_id=session_id)
        _ = path.write_text(
            data=dumps(obj={"baseUrl": base_url, "grant": grant}),
            encoding="utf-8",
        )
        path.chmod(mode=384)

    def execute(self, *, session_id: str, arguments: tuple[str, ...]) -> int:
        """Execute one remote argv request using the saved grant.

        Args:
            session_id: Remote shell identifier.
            arguments: Remote command arguments.

        Returns:
            Remote exit status.

        Raises:
            TypeError: When the saved grant is malformed or incomplete.
            ValueError: When the saved grant has expired or the host refuses
                the request.

        """
        document: dict[str, JsonValue] = cast(
            typ="dict[str, JsonValue]",
            val=loads(
                s=self._path(session_id=session_id).read_text(
                    encoding="utf-8",
                ),
            ),
        )
        grant: JsonValue | None = document.get("grant")
        base_url: JsonValue | None = document.get("baseUrl")
        if not isinstance(grant, dict) or not isinstance(base_url, str):
            msg: str = "saved receiver grant is malformed"
            raise TypeError(msg)
        token: JsonValue | None = grant.get("token")
        expires: JsonValue | None = grant.get("expiresAt")
        if not isinstance(token, str) or not isinstance(expires, str):
            msg = "saved receiver grant is incomplete"
            raise TypeError(msg)
        if datetime.fromisoformat(expires) <= datetime.now(tz=UTC):
            msg = "saved receiver grant has expired"
            raise ValueError(msg)
        body: dict[str, JsonValue] = {
            "arguments": [
                cast(typ="JsonValue", val=argument) for argument in arguments
            ],
            "cwd": "",
        }
        response: dict[str, JsonValue] = self._request(
            url=f"{base_url}/api/tunnel/v1/{session_id}/command",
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

    def has(self, *, session_id: str) -> bool:
        """Return whether this receiver already has a saved grant.

        Args:
            session_id: Remote shell identifier.

        Returns:
            Whether a receiver file exists.

        """
        return self._path(session_id=session_id).is_file()

    def shell(self, *, session_id: str) -> int:
        """Run a local prompt backed by policy-checked remote argv calls.

        Args:
            session_id: Remote shell identifier.

        Returns:
            Zero after EOF or ``exit``.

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

    @staticmethod
    def _request(
        *,
        url: str,
        body: dict[str, JsonValue],
        token: str | None,
    ) -> dict[str, JsonValue]:
        """POST JSON to a District host and decode its object response.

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
        factory: type[HTTPConnection] = (
            HTTPSConnection if parts.scheme == "https" else HTTPConnection
        )
        connection: HTTPConnection = factory(
            host=parts.hostname,
            port=parts.port,
            timeout=30,
        )
        try:
            connection.request(
                method="POST",
                url=parts.path or "/",
                body=dumps(obj=body).encode(),
                headers=headers,
            )
            response: HTTPResponse = connection.getresponse()
            if response.status >= Constants.bad_response:
                msg = (
                    f"District tunnel refused request: HTTP {response.status}"
                )
                raise ValueError(msg)
            value: object = loads(s=response.read().decode())
        except (OSError, TimeoutError) as error:
            msg: str = f"District tunnel request failed: {error}"
            raise ValueError(msg) from error
        finally:
            connection.close()
        if not isinstance(value, dict):
            msg = "District tunnel returned malformed JSON"
            raise TypeError(msg)
        return cast(typ="dict[str, JsonValue]", val=value)

    def _path(self, *, session_id: str) -> Path:
        """Return the receiver file path for a shell.

        Args:
            session_id: Remote shell identifier.

        Returns:
            Private JSON file path.

        """
        return self._directory / f"{session_id}.json"
