"""Portable JSON, application identity, and MCP dispatch results."""

from dataclasses import dataclass

type JsonValue = (
    bool | int | float | str | list[JsonValue] | dict[str, JsonValue] | None
)
type JsonObject = dict[str, JsonValue]


class RpcError(Exception):
    """Represent a protocol failure independently of application errors."""

    def __init__(self, *, code: int, message: str) -> None:
        """Construct a JSON-RPC error.

        Args:
            code: JSON-RPC error code.
            message: Safe explanation returned to the client.

        """
        super().__init__(message)
        self.code: int = code
        self.message: str = message


@dataclass(frozen=True, slots=True, kw_only=True)
class Outcome:
    """Describe one application dispatch result.

    Attributes:
        result: MCP result document.
        status: Application outcome for the observer.

    """

    result: JsonObject
    status: str = "ok"


@dataclass(frozen=True, slots=True, kw_only=True)
class ServerIdentity:
    """Identify an MCP application without prescribing its tools.

    Attributes:
        name: Application name returned during initialization.
        version: Application version.
        protocols: Supported MCP versions, preferred first.
        instructions: Application-provided usage instructions.
        authentication_error: Safe application-specific authentication message.

    """

    name: str
    version: str
    protocols: tuple[str, ...] = ("2025-06-18", "2025-03-26", "2024-11-05")
    instructions: str = ""
    authentication_error: str = "Authentication required"

    def __post_init__(self) -> None:
        """Reject unusable server identities.

        Raises:
            ValueError: When a required identity field is empty.

        """
        if not self.name or not self.version or not self.protocols:
            msg: str = "MCP identity requires name, version and protocols"
            raise ValueError(msg)
