# Copyright (c) 2026 Project contributors.
"""MCP resources and prompts exposed by the District server.

Resources let a client read District state without spending a tool call:
the live session table, recent events and commands, and the terminal
output of one session under its canonical ``district://session/v1/<id>``
URI. Prompts package two vetted workflows over the tools.
"""

from __future__ import annotations

from json import JSONDecodeError, dumps, loads
from typing import TYPE_CHECKING, Final, cast, final

from district.monitoring import Monitor
from mcp_shipyard.templates import load_catalog, render_template

if TYPE_CHECKING:
    from district.core import District
    from district.models import SessionEntry
    from mcp_shipyard.monitoring.json_types import JsonObject, JsonValue


@final
class Constants:
    """Group resource URIs and limits.

    Attributes:
        sessions_uri: Resource listing live sessions.
        events_uri: Resource listing recent events.
        commands_uri: Resource listing recent commands.
        session_prefix: Canonical prefix of one session's URI.
        output_limit: Largest terminal output returned, in characters.
        record_limit: Newest events or commands a list resource returns.
        json_type: MIME type of the structured resources.
        text_type: MIME type of terminal output.

    """

    sessions_uri: Final[str] = "district://sessions"
    events_uri: Final[str] = "district://events"
    commands_uri: Final[str] = "district://commands"
    session_prefix: Final[str] = "district://session/v1/"
    output_limit: Final[int] = 65_536
    record_limit: Final[int] = 50
    json_type: Final[str] = "application/json"
    text_type: Final[str] = "text/plain"


class ResourceError(LookupError):
    """Report a resource URI that names nothing readable."""


class PromptError(ValueError):
    """Report an unknown prompt or invalid prompt arguments."""


@final
class ResourceCatalog:
    """List and read District resources."""

    def __init__(self, *, service: District) -> None:
        """Bind the catalog to a session service.

        Args:
            service: Resident District Terminal service.

        """
        self._service: District = service

    @staticmethod
    def listing() -> JsonObject:
        """Describe the fixed resources.

        Returns:
            The ``resources/list`` result.

        """
        return {
            "resources": [
                {
                    "uri": Constants.sessions_uri,
                    "name": "District sessions",
                    "description": "Live District Terminal sessions.",
                    "mimeType": Constants.json_type,
                },
                {
                    "uri": Constants.events_uri,
                    "name": "District events",
                    "description": "Recent session lifecycle events.",
                    "mimeType": Constants.json_type,
                },
                {
                    "uri": Constants.commands_uri,
                    "name": "District commands",
                    "description": "Recent commands with exit status.",
                    "mimeType": Constants.json_type,
                },
            ],
        }

    @staticmethod
    def templates() -> JsonObject:
        """Describe the parameterized resources.

        Returns:
            The ``resources/templates/list`` result.

        """
        return {
            "resourceTemplates": [
                {
                    "uriTemplate": Constants.session_prefix + "{id}",
                    "name": "District session output",
                    "description": (
                        "Recent terminal output of one session, under the "
                        "URI that also opens it in the web console."
                    ),
                    "mimeType": Constants.text_type,
                },
            ],
        }

    def read(self, *, uri: str) -> JsonObject:
        """Read one resource.

        Args:
            uri: Resource URI.

        Returns:
            The ``resources/read`` result.

        Raises:
            ResourceError: When the URI names no readable resource.

        """
        if uri == Constants.sessions_uri:
            return self._contents(
                uri=uri,
                mime=Constants.json_type,
                text=dumps(obj=self._sessions()),
            )
        if uri == Constants.events_uri:
            return self._contents(
                uri=uri,
                mime=Constants.json_type,
                text=dumps(
                    obj=self._records(
                        rows=self._service.repository.database.event_json(),
                    ),
                ),
            )
        if uri == Constants.commands_uri:
            return self._contents(
                uri=uri,
                mime=Constants.json_type,
                text=dumps(
                    obj=self._records(
                        rows=self._service.repository.database.command_json(),
                    ),
                ),
            )
        if uri.startswith(Constants.session_prefix):
            session_id: str = uri.removeprefix(Constants.session_prefix)
            entry: SessionEntry | None = next(
                (
                    candidate
                    for candidate in self._service.list_entries()
                    if candidate.id == session_id
                ),
                None,
            )
            if entry is not None:
                output: str = Monitor.snapshot(entry=entry).output
                return self._contents(
                    uri=uri,
                    mime=Constants.text_type,
                    text=output[-Constants.output_limit :],
                )
        msg: str = f"Resource not found: {uri}"
        raise ResourceError(msg)

    @staticmethod
    def _contents(*, uri: str, mime: str, text: str) -> JsonObject:
        """Wrap text as a ``resources/read`` result.

        Args:
            uri: Resource URI.
            mime: MIME type of the text.
            text: Resource body.

        Returns:
            The result object.

        """
        return {"contents": [{"uri": uri, "mimeType": mime, "text": text}]}

    @staticmethod
    def _records(*, rows: tuple[str, ...]) -> list[JsonValue]:
        """Decode the newest serialized records.

        Args:
            rows: Serialized records, oldest first.

        Returns:
            Newest records as objects; damaged rows are skipped.

        """
        decoded: list[JsonValue] = []
        for row in rows[-Constants.record_limit :]:
            try:
                item: JsonValue = cast(typ="JsonValue", val=loads(s=row))
            except JSONDecodeError:
                continue
            if isinstance(item, dict):
                decoded.append(item)
        return decoded

    def _sessions(self) -> list[JsonValue]:
        """Describe the live sessions.

        Returns:
            One object per session.

        """
        return [
            {
                "id": entry.id,
                "uri": Constants.session_prefix + entry.id,
                "backend": entry.backend,
                "agent": entry.agent or "",
                "state": entry.agent_state,
                "command": entry.current_command or entry.command,
                "dir": entry.cwd or entry.workspace,
            }
            for entry in self._service.list_entries()
        ]


@final
class PromptCatalog:
    """List and render the District prompts."""

    @staticmethod
    def listing() -> JsonObject:
        """Describe the available prompts.

        Returns:
            The ``prompts/list`` result.

        """
        return {
            "prompts": cast(
                typ="list[JsonValue]",
                val=list(
                    load_catalog(
                        package="mcp.tools.district",
                        name="prompts.tmd",
                    ),
                ),
            ),
        }

    @staticmethod
    def get(*, name: str, arguments: dict[str, str]) -> JsonObject:
        """Render one prompt.

        Args:
            name: Prompt name.
            arguments: Prompt arguments by name.

        Returns:
            The ``prompts/get`` result.

        Raises:
            PromptError: When the prompt is unknown or lacks an argument.

        """
        if name == "district_triage":
            session_id: str = _required(arguments=arguments, key="session_id")
            text: str = render_template(
                package="mcp.tools.district",
                name="triage.tmd",
                values={"session_id": session_id},
            )
        elif name == "district_run_checked":
            command: str = _required(arguments=arguments, key="command")
            target: str = arguments.get("session_id", "")
            where: str = render_template(
                package="mcp.tools.district",
                name="session-target.tmd" if target else "live-target.tmd",
                values={"target": target},
            )
            text = render_template(
                package="mcp.tools.district",
                name="run-checked.tmd",
                values={"command": command, "where": where},
            )
        else:
            msg: str = f"Unknown prompt: {name}"
            raise PromptError(msg)
        return {
            "messages": [
                {"role": "user", "content": {"type": "text", "text": text}},
            ],
        }


def _required(*, arguments: dict[str, str], key: str) -> str:
    """Return a mandatory prompt argument.

    Args:
        arguments: Prompt arguments by name.
        key: Argument name.

    Returns:
        The non-empty argument value.

    Raises:
        PromptError: When the argument is missing or blank.

    """
    value: str = arguments.get(key, "").strip()
    if not value:
        msg: str = f"Missing required prompt argument: {key}"
        raise PromptError(msg)
    return value
