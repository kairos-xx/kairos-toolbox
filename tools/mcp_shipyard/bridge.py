"""Bridge native stdio clients to authenticated HTTP MCP endpoints."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from http import HTTPStatus
from http.client import HTTPConnection, HTTPSConnection
from json import dumps, loads
from math import isfinite
from os import environ
from re import fullmatch
from sys import stdin, stdout
from typing import TYPE_CHECKING, Final, cast, final
from urllib.parse import SplitResult, urlsplit

from .installer import validate_endpoint, validate_environment

if TYPE_CHECKING:
    from http.client import HTTPResponse

    from .models import JsonObject, JsonValue


@final
class Constants:
    """Bound stdio and remote protocol frames.

    Attributes:
        bytes_limit: Largest accepted protocol request or response.
        session_limit: Maximum remote session identifier length.
        maximum_timeout: Longest permitted network operation deadline.

    """

    bytes_limit: Final[int] = 1024 * 1024
    session_limit: Final[int] = 256
    maximum_timeout: Final[int] = 3600


class HttpBridge:
    """Keep remote sessions and secrets outside native client configuration."""

    def __init__(
        self,
        *,
        url: str,
        token_env: str | None = None,
        timeout: float = 300,
    ) -> None:
        """Validate the endpoint and retain only its secret variable name.

        Args:
            url: Credential-free HTTPS or explicit loopback HTTP endpoint.
            token_env: Optional bearer-token variable read at request time.
            timeout: Bounded network operation deadline.

        Raises:
            ValueError: When the operation deadline is invalid.

        """
        if (
            not isfinite(timeout)
            or not 0 < timeout <= Constants.maximum_timeout
        ):
            msg: str = "MCP bridge timeout must be finite and bounded"
            raise ValueError(msg)
        validate_endpoint(url=url)
        if token_env is not None:
            validate_environment(name=token_env)
        self._url: str = url
        self._token_env: str | None = token_env
        self._timeout: float = timeout
        self._session: str = ""
        self._version: str = ""

    def call(self, *, body: bytes) -> JsonObject | None:
        """Forward one bounded MCP frame without logging headers or arguments.

        Args:
            body: One native JSON-RPC input frame.

        Returns:
            Remote response, or None for a notification.

        Raises:
            OSError: When the endpoint refuses the request.
            TypeError: When the request is not a JSON object.
            ValueError: When request or response data exceeds protocol bounds.

        """
        if len(body) > Constants.bytes_limit:
            msg: str = "MCP bridge request exceeds its byte limit"
            raise ValueError(msg)
        payload: JsonValue = cast(typ="JsonValue", val=loads(s=body))
        if not isinstance(payload, dict):
            msg = "MCP bridge request must be an object"
            raise TypeError(msg)
        headers: dict[str, str] = self._headers()
        endpoint: SplitResult = urlsplit(url=self._url)
        connection: HTTPConnection = (
            HTTPSConnection(
                host=endpoint.hostname or "",
                port=endpoint.port,
                timeout=self._timeout,
            )
            if endpoint.scheme == "https"
            else HTTPConnection(
                host=endpoint.hostname or "",
                port=endpoint.port,
                timeout=self._timeout,
            )
        )
        try:
            connection.request(
                method="POST",
                url=endpoint.path or "/",
                body=body,
                headers=headers,
            )
            with connection.getresponse() as response:
                if (
                    not HTTPStatus.OK
                    <= response.status
                    < HTTPStatus.MULTIPLE_CHOICES
                ):
                    msg = "Remote MCP endpoint rejected the request"
                    raise OSError(msg)
                self._remember_session(response=response)
                result: JsonObject | None = _response(
                    response=response,
                    identifier=payload.get("id"),
                )
        finally:
            connection.close()
        if result is not None and payload.get("method") == "initialize":
            details: JsonValue = result.get("result")
            if isinstance(details, dict) and isinstance(
                details.get("protocolVersion"),
                str,
            ):
                version: str = str(object=details["protocolVersion"])
                if (
                    fullmatch(pattern=r"\d{4}-\d{2}-\d{2}", string=version)
                    is None
                ):
                    msg = "Remote MCP protocol version is invalid"
                    raise ValueError(msg)
                self._version = version
        if result is None and "id" in payload:
            msg = "Remote MCP endpoint returned no request response"
            raise ValueError(msg)
        return result

    def _headers(self) -> dict[str, str]:
        """Build transient headers without retaining bearer-token values.

        Returns:
            Headers scoped to the fixed validated endpoint.

        Raises:
            ValueError: When the bearer environment variable is unavailable.

        """
        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self._token_env is not None:
            token: str = environ.get(self._token_env, "")
            if not token or any(
                character in token for character in "\r\n\x00"
            ):
                msg: str = (
                    "Bearer-token environment variable is missing or invalid"
                )
                raise ValueError(msg)
            headers["Authorization"] = "Bearer " + token
        if self._session:
            headers["Mcp-Session-Id"] = self._session
        if self._version:
            headers["MCP-Protocol-Version"] = self._version
        return headers

    def _remember_session(self, *, response: HTTPResponse) -> None:
        """Validate session response data before using it as a request header.

        Args:
            response: Remote response associated with the fixed endpoint.

        Raises:
            ValueError: When the session identifier contains invalid bytes.

        """
        session: str = response.getheader(name="Mcp-Session-Id", default="")
        if session:
            if len(session) > Constants.session_limit or any(
                not "!" <= character <= "~" for character in session
            ):
                msg: str = "Remote MCP session identifier is invalid"
                raise ValueError(msg)
            self._session = session


def _response(
    *,
    response: HTTPResponse,
    identifier: JsonValue,
) -> JsonObject | None:
    """Decode bounded JSON or single-response MCP SSE frames.

    Args:
        response: Owned remote response stream.
        identifier: Expected request identifier.

    Returns:
        Matching protocol result or no body for a notification.

    Raises:
        ValueError: When the remote frame is oversized or malformed.

    """
    if response.status in {202, 204}:
        return None
    if "text/event-stream" not in response.getheader(
        name="Content-Type",
        default="",
    ):
        raw: bytes = response.read(Constants.bytes_limit + 1)
        if not raw:
            return None
        if len(raw) > Constants.bytes_limit:
            msg: str = "Remote MCP response exceeds its byte limit"
            raise ValueError(msg)
        decoded: JsonValue = cast(typ="JsonValue", val=loads(s=raw))
        if not isinstance(decoded, dict):
            msg = "Remote MCP response must be an object"
            raise ValueError(msg)
        if decoded.get("id") != identifier:
            msg = "Remote MCP response identifier does not match"
            raise ValueError(msg)
        return decoded
    return _sse(response=response, identifier=identifier)


def _sse(
    *,
    response: HTTPResponse,
    identifier: JsonValue,
) -> JsonObject:
    """Read one matching SSE response within the shared byte budget.

    Args:
        response: Owned remote response stream.
        identifier: Expected JSON-RPC request identifier.

    Returns:
        Matching protocol response.

    Raises:
        ValueError: When the stream is oversized or has no matching reply.

    """
    size: int = 0
    fields: list[bytes] = []
    while line := response.readline(Constants.bytes_limit + 1):
        size += len(line)
        if size > Constants.bytes_limit:
            msg: str = "Remote MCP SSE response exceeds its byte limit"
            raise ValueError(msg)
        if line.startswith(b"data:"):
            fields.append(line[5:].strip())
        elif not line.strip() and fields:
            decoded: JsonValue = cast(
                typ="JsonValue",
                val=loads(s=b"\n".join(fields)),
            )
            fields.clear()
            if isinstance(decoded, dict) and decoded.get("id") == identifier:
                return decoded
    msg = "Remote MCP stream ended without a matching response"
    raise ValueError(msg)


def _failure(*, body: bytes) -> JsonObject | None:
    """Return a redacted transport failure with the original request id.

    Args:
        body: Bounded native input frame.

    Returns:
        Correlated failure, or no response for a notification.

    """
    identifier: JsonValue = None
    try:
        payload: JsonValue = cast(typ="JsonValue", val=loads(s=body))
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        if "id" not in payload:
            return None
        identifier = payload["id"]
    return {
        "jsonrpc": "2.0",
        "id": identifier,
        "error": {"code": -32000, "message": "Remote MCP transport failed"},
    }


def main() -> int:
    """Bridge native protocol streams without exposing authentication failures.

    Returns:
        Zero after native stdin closes.

    """
    parser: ArgumentParser = ArgumentParser(description=__doc__)
    _ = parser.add_argument("--url", required=True)
    _ = parser.add_argument("--token-env")
    args: Namespace = parser.parse_args()
    bridge: HttpBridge = HttpBridge(url=args.url, token_env=args.token_env)
    while body := stdin.buffer.readline(Constants.bytes_limit + 1):
        try:
            result: JsonObject | None = bridge.call(body=body)
        except (OSError, ValueError, TypeError):
            result = _failure(body=body)
        if result is not None:
            _ = stdout.write(dumps(obj=result) + "\n")
            stdout.flush()
        if len(body) > Constants.bytes_limit:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
