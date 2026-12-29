# Copyright (c) 2026 Project contributors.
"""Minimal-latency MCP stdio server for District Terminal."""

from __future__ import annotations

from dataclasses import dataclass, replace
from hashlib import sha256
from json import JSONDecodeError, dumps, loads
from os import getpid, getppid
from shlex import split
from subprocess import CalledProcessError
from sys import stdin, stdout
from time import perf_counter
from typing import TYPE_CHECKING, BinaryIO, Final, cast, final

from district.core import Constants
from district.monitoring import Monitor
from district.privacy import PrivacyPolicy, Redactor
from district.product import Product
from mcp_shipyard.monitoring.telemetry import (
    CallRecord,
    HistoryQuery,
    McpAuditLog,
    Origin,
    select_history,
)
from mcp_shipyard.monitoring.telemetry import (
    Constants as TelemetryConstants,
)
from mcp_shipyard.monitoring.usage import Usage, UsageMark, UsageMeter
from mcp_shipyard.templates import load_catalog, render_template

from mcp.tools.district.resources import (
    PromptCatalog,
    PromptError,
    ResourceCatalog,
    ResourceError,
)
from mcp.tools.district.telemetry import McpTelemetry

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from district.core import District, ExecResult
    from district.models import SessionEntry
    from mcp_shipyard.monitoring.json_types import JsonObject, JsonValue


@final
class RpcError(Exception):
    """Carry a JSON-RPC error out of a method handler."""

    def __init__(self, *, code: int, message: str) -> None:
        """Remember the error to report.

        Args:
            code: JSON-RPC error code.
            message: Human-readable error message.

        """
        super().__init__(message)
        self.code: int = code
        self.message: str = message


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class RequestFacts:
    """What a transport and the server measured about one request.

    Attributes:
        origin: Where the request came from.
        seconds: Wall time spent serving the request.
        usage: Resources the call used.

    """

    origin: Origin
    seconds: float
    usage: Usage


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Payload:
    """Metadata of a tool call's arguments; never their values.

    Attributes:
        names: Comma-separated argument names.
        size: Encoded size of the arguments.
        target: District session the call named, or empty.
        digest: Short SHA-256 of the command or typed text, or empty.
        command: Redacted, truncated command preview, or empty.

    """

    names: str = ""
    size: int = 0
    target: str = ""
    digest: str = ""
    command: str = ""


class DistrictMcpServer:
    """Serve MCP tool calls against a resident District Terminal service.

    The server stays resident for the client's lifetime, so every call
    avoids interpreter and service startup cost; requests execute
    in-process against the existing session backends.

    Attributes:
        protocol_version: MCP protocol revision.
        server_name: MCP server name.
        send_keys: Key names accepted by the district_send tool.
        mutating_tools: Tools hidden and refused in read-only mode.
        supported_versions: MCP revisions the server negotiates.
        max_request_bytes: Largest accepted request body in bytes.
        stats_window: Audit records replayed for an ``all`` snapshot.
        client_limit: Most remembered client identifiers.
        trace_fields: Field count of a W3C ``traceparent`` header.
        trace_id_length: Length of a valid trace id.
        inspection_tools: Tools kept in read-only mode.
        command_arguments: ``(tool, argument)`` pairs holding commands.
        instructions: Guidance returned at ``initialize``.
        tools: Exposed MCP tool descriptors.
        tool_names: Names of every exposed tool.

    """

    protocol_version: Final[str] = "2025-06-18"
    server_name: Final[str] = "district"
    send_keys: Final[frozenset[str]] = Constants.sendable_keys
    mutating_tools: Final[frozenset[str]] = frozenset(
        {"district_exec", "district_send", "district_new", "district_kill"},
    )
    supported_versions: Final[tuple[str, ...]] = (
        "2025-06-18",
        "2025-03-26",
        "2024-11-05",
    )
    max_request_bytes: Final[int] = 4 * 1024 * 1024
    stats_window: Final[int] = 2000
    client_limit: Final[int] = 256
    trace_fields: Final[int] = 4
    trace_id_length: Final[int] = 32
    inspection_tools: Final[frozenset[str]] = frozenset(
        {
            "district_sessions",
            "district_output",
            "district_events",
            "district_commands",
            "district_health",
            "district_metrics",
            "district_history",
        },
    )
    command_arguments: Final[tuple[tuple[str, str], ...]] = (
        ("district_exec", "command"),
        ("district_new", "command"),
        ("district_send", "text"),
    )
    instructions: Final[str] = render_template(
        package="mcp.tools.district",
        name="instructions.tmd",
    )
    tools: Final[tuple[JsonObject, ...]] = load_catalog(
        package="mcp.tools.district",
        name="tools.tmd",
    )
    tool_names: Final[frozenset[str]] = frozenset(
        str(object=tool["name"]) for tool in tools
    )

    def __init__(
        self,
        *,
        service: District,
        streams: tuple[BinaryIO, BinaryIO] | None = None,
        read_only: bool = False,
        telemetry: McpTelemetry | None = None,
        home: Path | None = None,
    ) -> None:
        """Bind the server to a service and stdio streams.

        Args:
            service: Resident District Terminal service.
            streams: ``(reader, writer)`` byte streams; the standard
                input and output when omitted.
            read_only: Expose only inspection tools, never execution.
            telemetry: Call registry; defaults to one that also appends to
                the District home's shared audit log.
            home: District state home for the audit log; the service
                repository's home when omitted.

        """
        self._read_only: bool = read_only
        self._service: District = service
        self._audit: McpAuditLog = McpAuditLog(
            home=home if home is not None else service.repository.home,
        )
        self._telemetry: McpTelemetry = telemetry or McpTelemetry(
            audit=self._audit,
        )
        self._resources: ResourceCatalog = ResourceCatalog(service=service)
        self._started: float = perf_counter()
        self._clients: dict[str, str] = {}
        self._meter: UsageMeter = UsageMeter()
        self._policy: PrivacyPolicy = PrivacyPolicy.load(
            home=home if home is not None else service.repository.home,
        )
        reader: BinaryIO
        writer: BinaryIO
        reader, writer = streams or (stdin.buffer, stdout.buffer)
        self._reader: BinaryIO = reader
        self._writer: BinaryIO = writer

    @classmethod
    def protocol_versions(cls) -> tuple[str, ...]:
        """Describe protocol revisions for the generic HTTP adapter.

        Returns:
            Supported revisions, preferred first.

        """
        return cls.supported_versions

    @classmethod
    def request_limit(cls) -> int:
        """Describe the input boundary for the generic HTTP adapter.

        Returns:
            Maximum request bytes.

        """
        return cls.max_request_bytes

    @property
    def telemetry(self) -> McpTelemetry:
        """Return the call registry of this server.

        Returns:
            The registry every handled request is counted in.

        """
        return self._telemetry

    @property
    def read_only(self) -> bool:
        """Report whether execution tools are withheld.

        Returns:
            ``True`` when the server runs in read-only mode.

        """
        return self._read_only

    def serve(self) -> int:
        """Handle newline-delimited MCP requests until stream is closed.

        Returns:
            Exit status.

        """
        while (body := self._read()) is not None:
            response: JsonObject | None = self.handle(body=body)
            if response is not None:
                self._send(message=response)
        return 0

    def stats(
        self,
        *,
        scope: str = "process",
        recent: int = TelemetryConstants.snapshot_recent,
    ) -> JsonObject:
        """Summarize served calls.

        Args:
            scope: ``process`` for this server's counters, ``all`` for the
                shared audit log written by every District MCP server.
            recent: Most recent calls to include.

        Returns:
            The telemetry snapshot.

        """
        if scope == "all":
            return McpTelemetry.replay(
                records=self._audit.tail(limit=self.stats_window),
            ).snapshot(recent=recent)
        return self._telemetry.snapshot(recent=recent)

    def history(
        self,
        *,
        query: HistoryQuery,
        scope: str = "all",
    ) -> list[JsonObject]:
        """List stored calls from every District MCP server.

        Args:
            query: Filters and limit.
            scope: ``process`` for this server, otherwise the shared log.

        Returns:
            Matching calls, newest first.

        """
        if scope == "process":
            return self._telemetry.history(query=query)
        return select_history(
            records=self._audit.tail(
                limit=TelemetryConstants.history_window,
            ),
            query=query,
        )

    def handle(
        self,
        *,
        body: bytes,
        origin: Origin | None = None,
    ) -> JsonObject | None:
        """Serve one request body on any transport, counting the call.

        Args:
            body: Raw JSON-RPC request body.
            origin: Where the request came from; standard input when
                omitted.

        Returns:
            The JSON-RPC reply, or ``None`` for notifications.

        """
        source: Origin = origin or Origin()
        if not source.pid:
            source = replace(source, pid=getpid(), ppid=getppid())
        started: float = perf_counter()
        mark: UsageMark = self._meter.begin()
        reply: JsonObject | None = (
            self._error(
                identifier=None,
                code=-32600,
                message="Request too large.",
            )
            if len(body) > self.max_request_bytes
            else self._respond(body=body, session=source.session)
        )
        self._count(
            body=body,
            reply=reply,
            facts=RequestFacts(
                origin=source,
                seconds=perf_counter() - started,
                usage=self._meter.finish(mark=mark),
            ),
        )
        return reply

    @classmethod
    def _annotations(cls, *, name: JsonValue) -> JsonObject:
        """Describe a tool's behavior for clients that gate approvals.

        Args:
            name: Tool name.

        Returns:
            Title and annotation hints for ``tools/list``.

        """
        label: str = str(object=name)
        inspects: bool = label in cls.inspection_tools
        return {
            "title": label.removeprefix("district_").replace("_", " "),
            "annotations": {
                "readOnlyHint": inspects,
                "destructiveHint": label == "district_kill",
                "idempotentHint": inspects,
                "openWorldHint": not inspects,
            },
        }

    @classmethod
    def _trace_of(cls, *, params: JsonObject) -> str:
        """Extract the W3C trace id from a request's ``_meta``.

        Args:
            params: Request parameters.

        Returns:
            The 32-character trace id, or an empty string.

        """
        meta: JsonValue = params.get("_meta")
        if not isinstance(meta, dict):
            return ""
        header: JsonValue = meta.get("traceparent")
        if not isinstance(header, str):
            return ""
        fields: list[str] = header.split(sep="-")
        return (
            fields[1]
            if len(fields) == cls.trace_fields
            and len(fields[1]) == cls.trace_id_length
            else ""
        )

    @staticmethod
    def _tool_result(
        *,
        text: str,
        is_error: bool = False,
        structured: JsonObject | None = None,
    ) -> JsonObject:
        """Build an MCP tool result payload.

        Args:
            text: Text content.
            is_error: Whether the result reports a tool failure.
            structured: Optional machine-readable result payload.

        Returns:
            Tool result payload in MCP content form.

        """
        result: JsonObject = {
            "content": [{"type": "text", "text": text}],
            "isError": is_error,
        }
        if structured is not None:
            result["structuredContent"] = structured
        return result

    @staticmethod
    def _error(
        *,
        identifier: JsonValue,
        code: int,
        message: str,
    ) -> JsonObject:
        """Build a JSON-RPC error response.

        Args:
            identifier: Request identifier.
            code: JSON-RPC error code.
            message: Error message.

        Returns:
            JSON-RPC error response object.

        """
        return {
            "jsonrpc": "2.0",
            "id": identifier,
            "error": {"code": code, "message": message},
        }

    @staticmethod
    def _event_line(*, event: JsonObject) -> str:
        """Format one event record for display.

        Args:
            event: Parsed event record.

        Returns:
            Single-line event summary.

        """
        subject: list[str] = [
            str(object=value)
            for value in (
                event.get("agent"),
                event.get("agent_session"),
                event.get("session_id"),
            )
            if value
        ]
        detail: list[str] = [
            str(object=value)
            for value in (event.get("state"), event.get("command"))
            if value
        ]
        tail: str = " ".join((*subject, *detail))
        return (
            f"{event.get('occurred_at', '-')}  "
            f"{event.get('event_type', '-')}" + (f"  {tail}" if tail else "")
        )

    @staticmethod
    def _prompt(*, parameters: JsonObject) -> JsonObject:
        """Render the prompt a ``prompts/get`` request names.

        Args:
            parameters: ``prompts/get`` parameters.

        Returns:
            The ``prompts/get`` result.

        Raises:
            RpcError: When the prompt is unknown or lacks an argument.

        """
        name: JsonValue = parameters.get("name")
        raw: JsonValue = parameters.get("arguments")
        if not isinstance(name, str):
            raise RpcError(code=-32602, message="Missing 'name'.")
        arguments: dict[str, str] = (
            {
                key: value
                for key, value in raw.items()
                if isinstance(value, str)
            }
            if isinstance(raw, dict)
            else {}
        )
        try:
            return PromptCatalog.get(name=name, arguments=arguments)
        except PromptError as invalid:
            raise RpcError(code=-32602, message=str(object=invalid)) from None

    def _count(
        self,
        *,
        body: bytes,
        reply: JsonObject | None,
        facts: RequestFacts,
    ) -> None:
        """Record one served request in the telemetry registry.

        Only the method, the tool name and sizes are kept; arguments and
        results never reach the registry.

        Args:
            body: Raw request body.
            reply: Reply that was produced.
            facts: Transport-side facts about the request.

        """
        method: str = "invalid"
        tool: str = ""
        trace: str = facts.origin.trace_id
        try:
            parsed: JsonValue = cast(
                typ="JsonValue",
                val=loads(s=body.decode(encoding="utf-8")),
            )
        except (JSONDecodeError, UnicodeDecodeError):
            parsed = None
        if isinstance(parsed, dict):
            method_value: JsonValue = parsed.get("method")
            if isinstance(method_value, str):
                method = method_value
                params: JsonValue = parsed.get("params")
                if isinstance(params, dict):
                    if method == "tools/call":
                        name: JsonValue = params.get("name")
                        tool = (
                            name
                            if isinstance(name, str)
                            and name in self.tool_names
                            else "unknown"
                        )
                    trace = trace or self._trace_of(params=params)
        payload: Payload = self._payload(tool=tool, parsed=parsed)
        detail: str = self._detail(reply=reply)
        request_id: str = (
            str(object=parsed.get("id", ""))[: TelemetryConstants.field_limit]
            if isinstance(parsed, dict) and parsed.get("id") is not None
            else ""
        )
        code: int = 0
        outcome: str = TelemetryConstants.outcome_ok
        if reply is not None and isinstance(reply.get("error"), dict):
            outcome = TelemetryConstants.outcome_rpc_error
            error: JsonObject = cast(typ="JsonObject", val=reply["error"])
            raw_code: JsonValue = error.get("code")
            code = raw_code if isinstance(raw_code, int) else 0
        elif reply is not None:
            result: JsonValue = reply.get("result")
            if isinstance(result, dict) and result.get("isError") is True:
                outcome = TelemetryConstants.outcome_tool_error
        self._telemetry.record(
            record=CallRecord(
                timestamp=self._telemetry.stamp(),
                transport=facts.origin.transport,
                method=method,
                tool=tool,
                outcome=outcome,
                code=code,
                seconds=facts.seconds,
                request_bytes=len(body),
                response_bytes=(
                    0
                    if reply is None
                    else len(dumps(obj=reply, separators=(",", ":")))
                ),
                trace_id=trace,
                client=self._clients.get(facts.origin.session, ""),
                session=facts.origin.session,
                request_id=request_id,
                arguments=payload.names,
                arguments_bytes=payload.size,
                target=payload.target,
                command_digest=payload.digest,
                command=payload.command,
                detail=detail,
                cpu_seconds=round(number=facts.usage.cpu_seconds, ndigits=6),
                children_cpu_seconds=round(
                    number=facts.usage.children_cpu_seconds,
                    ndigits=6,
                ),
                rss_bytes=facts.usage.rss_bytes,
                peer=facts.origin.peer,
                origin_kind=facts.origin.kind,
                user_agent=facts.origin.user_agent,
                forwarded_for=facts.origin.forwarded_for,
                pid=facts.origin.pid,
                ppid=facts.origin.ppid,
            ),
        )

    def _payload(self, *, tool: str, parsed: JsonValue) -> Payload:
        """Describe a tool call's arguments without keeping their values.

        The command preview is kept only when the District privacy policy
        keeps command history at all, and it passes through the same
        redaction as that history.

        Args:
            tool: Tool the request called, or empty.
            parsed: Decoded request.

        Returns:
            The payload metadata; empty for anything but a tool call.

        """
        params: JsonValue = (
            parsed.get("params") if isinstance(parsed, dict) else None
        )
        raw: JsonValue = (
            params.get("arguments") if isinstance(params, dict) else None
        )
        if not tool or not isinstance(raw, dict):
            return Payload()
        session: JsonValue = raw.get("session_id")
        text: str = ""
        for name, key in self.command_arguments:
            value: JsonValue = raw.get(key)
            if tool == name and isinstance(value, str):
                text = value
        return Payload(
            names=",".join(sorted(raw))[: TelemetryConstants.field_limit],
            size=len(dumps(obj=raw, separators=(",", ":"))),
            target=(
                session[: TelemetryConstants.field_limit]
                if isinstance(session, str)
                else ""
            ),
            digest=(
                sha256(data=text.encode(encoding="utf-8")).hexdigest()[:12]
                if text
                else ""
            ),
            command=(
                Redactor.redact(
                    value=text,
                    extra_patterns=self._policy.redact_patterns,
                )[: TelemetryConstants.command_preview]
                if text and self._policy.history_days > 0
                else ""
            ),
        )

    def _detail(self, *, reply: JsonObject | None) -> str:
        """Extract a short, redacted error message from a reply.

        Args:
            reply: Reply that was produced.

        Returns:
            The message of a failed call, or an empty string.

        """
        if reply is None:
            return ""
        message: str = ""
        error: JsonValue = reply.get("error")
        result: JsonValue = reply.get("result")
        if isinstance(error, dict) and isinstance(error.get("message"), str):
            message = cast(typ="dict[str,str]", val=error)["message"]
        elif isinstance(result, dict) and result.get("isError") is True:
            content: JsonValue = result.get("content")
            first: JsonValue = (
                content[0] if isinstance(content, list) and content else None
            )
            if isinstance(first, dict) and isinstance(first.get("text"), str):
                message = cast(typ="dict[str,str]", val=first)["text"]
        return Redactor.redact(
            value=message,
            extra_patterns=self._policy.redact_patterns,
        )[: TelemetryConstants.detail_limit]

    def _read(self) -> bytes | None:
        """Read one newline-delimited request body.

        The MCP stdio transport separates messages with a newline, so blank
        lines carry nothing and are skipped.

        Returns:
            Raw request body, or None at end of stream.

        """
        while line := self._reader.readline():
            if body := line.strip():
                return body
        return None

    def _respond(
        self,
        *,
        body: bytes,
        session: str = "",
    ) -> JsonObject | None:
        """Build the JSON-RPC response for one request body.

        Args:
            body: Raw request body.
            session: MCP session identifier, if the transport has one.

        Returns:
            Response object, or None for notifications.

        """
        try:
            parsed: JsonValue = cast(
                typ="JsonValue",
                val=loads(s=body.decode(encoding="utf-8")),
            )
        except (JSONDecodeError, UnicodeDecodeError):
            return self._error(
                identifier=None,
                code=-32700,
                message="Parse error.",
            )
        if not isinstance(parsed, dict):
            return self._error(
                identifier=None,
                code=-32600,
                message="Invalid request.",
            )
        identifier: JsonValue = parsed.get("id")
        method: JsonValue = parsed.get("method")
        if "id" not in parsed or (
            isinstance(method, str) and method.startswith("notifications/")
        ):
            return None
        try:
            result: JsonObject | None = self._result_for(
                parsed=parsed,
                method=method,
                session=session,
            )
        except RpcError as failure:
            return self._error(
                identifier=identifier,
                code=failure.code,
                message=failure.message,
            )
        if result is None:
            return self._error(
                identifier=identifier,
                code=-32601,
                message=f"Method not found: {method}",
            )
        return {"jsonrpc": "2.0", "id": identifier, "result": result}

    def _result_for(
        self,
        *,
        parsed: JsonObject,
        method: JsonValue,
        session: str = "",
    ) -> JsonObject | None:
        """Resolve the result payload for a known method.

        Args:
            parsed: Parsed request object.
            method: JSON-RPC method name.
            session: MCP session identifier, if the transport has one.

        Returns:
            Result payload, or None when the method is unknown.

        Raises:
            RpcError: When the method's parameters are invalid or name
                nothing that exists.

        """
        params: JsonValue = parsed.get("params")
        parameters: JsonObject = params if isinstance(params, dict) else {}
        if not isinstance(method, str):
            raise RpcError(code=-32600, message="Invalid request.")
        if method == "initialize":
            return self._initialize(parameters=parameters, session=session)
        if method == "ping":
            return {}
        if method == "tools/list":
            return cast(
                typ="JsonObject",
                val={
                    "tools": [
                        {**tool, **self._annotations(name=tool["name"])}
                        for tool in self.tools
                        if not self._read_only
                        or tool["name"] not in self.mutating_tools
                    ],
                },
            )
        if method == "tools/call":
            return self._call(parsed=parsed)
        return self._content_for(method=method, parameters=parameters)

    def _content_for(
        self,
        *,
        method: str,
        parameters: JsonObject,
    ) -> JsonObject | None:
        """Resolve a resource or prompt method's result.

        Args:
            method: JSON-RPC method name.
            parameters: Parsed ``params`` object of the request.

        Returns:
            Result payload, or None when the method is unknown.

        Raises:
            RpcError: When the parameters are invalid or name nothing
                that exists.

        """
        if method == "resources/list":
            return self._resources.listing()
        if method == "resources/templates/list":
            return self._resources.templates()
        if method == "resources/read":
            uri: JsonValue = parameters.get("uri")
            if not isinstance(uri, str):
                raise RpcError(code=-32602, message="Missing 'uri'.")
            try:
                return self._resources.read(uri=uri)
            except ResourceError as missing:
                raise RpcError(
                    code=-32002,
                    message=str(object=missing),
                ) from None
        if method == "prompts/list":
            return PromptCatalog.listing()
        if method == "prompts/get":
            return self._prompt(parameters=parameters)
        return None

    def _initialize(
        self,
        *,
        parameters: JsonObject,
        session: str,
    ) -> JsonObject:
        """Negotiate the protocol revision and describe the server.

        Args:
            parameters: ``initialize`` parameters.
            session: MCP session identifier, if the transport has one.

        Returns:
            The ``initialize`` result.

        """
        requested: JsonValue = parameters.get("protocolVersion")
        version: str = (
            requested
            if isinstance(requested, str)
            and requested in self.supported_versions
            else self.protocol_version
        )
        info: JsonValue = parameters.get("clientInfo")
        name: JsonValue = info.get("name") if isinstance(info, dict) else None
        if isinstance(name, str):
            if len(self._clients) >= self.client_limit:
                _ = self._clients.pop(next(iter(self._clients)))
            self._clients[session] = name
        return {
            "protocolVersion": version,
            "capabilities": {
                "tools": {"listChanged": False},
                "resources": {"subscribe": False, "listChanged": False},
                "prompts": {"listChanged": False},
            },
            "serverInfo": {
                "name": self.server_name,
                "version": Product.version,
            },
            "instructions": self.instructions,
        }

    def _call(self, *, parsed: JsonObject) -> JsonObject:
        """Dispatch one tools/call request to a District Terminal tool.

        Args:
            parsed: Parsed request object.

        Returns:
            Tool result payload in MCP content form.

        """
        params: JsonValue = parsed.get("params")
        parameters: JsonObject = params if isinstance(params, dict) else {}
        name: JsonValue = parameters.get("name")
        raw_arguments: JsonValue = parameters.get("arguments")
        arguments: JsonObject = (
            raw_arguments if isinstance(raw_arguments, dict) else {}
        )
        handlers: dict[str, Callable[[], JsonObject]] = {
            "district_exec": lambda: self._tool_exec(arguments=arguments),
            "district_sessions": self._tool_sessions,
            "district_new": lambda: self._tool_new(arguments=arguments),
            "district_kill": lambda: self._tool_kill(arguments=arguments),
            "district_send": lambda: self._tool_send(arguments=arguments),
            "district_output": lambda: self._tool_output(arguments=arguments),
            "district_events": lambda: self._tool_events(arguments=arguments),
            "district_commands": (
                lambda: self._tool_commands(arguments=arguments)
            ),
            "district_health": self._tool_health,
            "district_metrics": (
                lambda: self._tool_metrics(arguments=arguments)
            ),
            "district_history": (
                lambda: self._tool_history(arguments=arguments)
            ),
        }
        if self._read_only and name in self.mutating_tools:
            return self._tool_result(
                text=f"{name} is unavailable: server runs in read-only mode.",
                is_error=True,
            )
        handler: Callable[[], JsonObject] | None = (
            handlers.get(name) if isinstance(name, str) else None
        )
        if handler is None:
            return self._tool_result(
                text=f"Unknown district tool: {name!r}.",
                is_error=True,
            )
        return handler()

    def _tool_exec(self, *, arguments: JsonObject) -> JsonObject:
        """Run a command inside a persistent District Terminal session.

        Args:
            arguments: Tool arguments.

        Returns:
            Tool result payload in MCP content form.

        """
        command: JsonValue = arguments.get("command")
        if not isinstance(command, str) or not command.strip():
            return self._tool_result(
                text="Missing required 'command' argument.",
                is_error=True,
            )
        resolved: str | JsonObject = self._resolve_session(
            tool="district_exec",
            arguments=arguments,
        )
        if not isinstance(resolved, str):
            return resolved
        session_id: str = resolved
        try:
            result: ExecResult = self._service.execute(
                session_id=session_id,
                command=command,
            )
        except KeyError:
            return self._tool_result(
                text=f"Unknown district session: {session_id}.",
                is_error=True,
            )
        except TimeoutError:
            return self._tool_result(
                text=f"Command in district session {session_id} timed out.",
                is_error=True,
            )
        except (OSError, CalledProcessError, RuntimeError) as failed:
            return self._tool_result(
                text=f"Could not run command in {session_id}: {failed}.",
                is_error=True,
            )
        output: str = result.output
        if not output.endswith("\n"):
            output += "\n"
        return self._tool_result(
            text=f"{output}[exit {result.exit_status}]",
            structured={
                "session_id": session_id,
                "output": result.output,
                "exit_status": result.exit_status,
            },
        )

    def _tool_sessions(self) -> JsonObject:
        """List live District Terminal sessions.

        Returns:
            Tool result payload in MCP content form.

        """
        entries: tuple[SessionEntry, ...] = self._service.list_entries()
        if not entries:
            return self._tool_result(
                text="No live district sessions.",
                structured={"sessions": []},
            )
        rows: list[JsonObject] = [
            {
                "id": entry.id,
                "backend": entry.backend,
                "agent": entry.agent or "",
                "state": entry.agent_state,
                "command": entry.current_command or entry.command,
                "dir": entry.cwd or entry.workspace,
            }
            for entry in entries
        ]
        lines: list[str] = [
            "\t".join(
                (
                    str(object=row["id"]),
                    str(object=row["backend"]),
                    str(object=row["agent"]) or "-",
                    str(object=row["state"]),
                    str(object=row["command"]),
                    str(object=row["dir"]),
                ),
            )
            for row in rows
        ]
        return self._tool_result(
            text="ID\tBACKEND\tAGENT\tSTATE\tCOMMAND\tDIR\n"
            + "\n".join(lines),
            structured=cast(typ="JsonObject", val={"sessions": rows}),
        )

    def _tool_new(self, *, arguments: JsonObject) -> JsonObject:
        """Create one detached persistent session.

        Args:
            arguments: Tool arguments.

        Returns:
            Tool result payload in MCP content form.

        """
        raw_command: JsonValue = arguments.get("command")
        if raw_command is not None and not isinstance(raw_command, str):
            return self._tool_result(
                text="'command' must be a string.",
                is_error=True,
            )
        raw_cwd: JsonValue = arguments.get("cwd")
        if raw_cwd is not None and not isinstance(raw_cwd, str):
            return self._tool_result(
                text="'cwd' must be a string.",
                is_error=True,
            )
        initial: tuple[str, ...] = (
            tuple(split(s=raw_command))
            if isinstance(raw_command, str) and raw_command.strip()
            else ()
        )
        try:
            entry: SessionEntry = self._service.spawn(
                initial_command=initial,
                initiator="agent",
                cwd=raw_cwd if isinstance(raw_cwd, str) else "",
            )
        except (RuntimeError, OSError) as failed:
            return self._tool_result(
                text=f"Could not create district session: {failed}.",
                is_error=True,
            )
        return self._tool_result(
            text=(
                f"Created district session {entry.id} "
                f"(attach with `district {entry.id}`).\n"
            ),
            structured={
                "session_id": entry.id,
                "session": entry.session,
                "cwd": entry.cwd,
            },
        )

    def _tool_kill(self, *, arguments: JsonObject) -> JsonObject:
        """Destroy one session and its backend.

        Args:
            arguments: Tool arguments.

        Returns:
            Tool result payload in MCP content form.

        """
        resolved: str | JsonObject = self._resolve_session(
            tool="district_kill",
            arguments=arguments,
        )
        if not isinstance(resolved, str):
            return resolved
        try:
            self._service.kill(session_id=resolved)
        except KeyError:
            return self._tool_result(
                text=f"Unknown district session: {resolved}.",
                is_error=True,
            )
        except (RuntimeError, OSError) as failed:
            return self._tool_result(
                text=f"Could not kill district session {resolved}: {failed}.",
                is_error=True,
            )
        return self._tool_result(
            text=f"Killed district session {resolved}.\n",
            structured={"session_id": resolved},
        )

    def _tool_send(self, *, arguments: JsonObject) -> JsonObject:
        """Inject input or key presses into a session.

        Args:
            arguments: Tool arguments.

        Returns:
            Tool result payload in MCP content form.

        """
        resolved: str | JsonObject = self._resolve_session(
            tool="district_send",
            arguments=arguments,
        )
        if not isinstance(resolved, str):
            return resolved
        payload: tuple[str, tuple[str, ...]] | JsonObject = self._send_payload(
            arguments=arguments,
        )
        if isinstance(payload, dict):
            return payload
        text: str
        keys: tuple[str, ...]
        text, keys = payload
        try:
            self._service.send(session_id=resolved, text=text, keys=keys)
        except KeyError:
            return self._tool_result(
                text=f"Unknown district session: {resolved}.",
                is_error=True,
            )
        except (
            RuntimeError,
            CalledProcessError,
            OSError,
            ValueError,
        ) as failed:
            return self._tool_result(
                text=f"Could not send input to {resolved}: {failed}.",
                is_error=True,
            )
        return self._tool_result(
            text=f"Sent input to district session {resolved}.\n",
            structured={"session_id": resolved},
        )

    def _send_payload(
        self,
        *,
        arguments: JsonObject,
    ) -> tuple[str, tuple[str, ...]] | JsonObject:
        """Validate district_send arguments into literal text and keys.

        Args:
            arguments: Tool arguments.

        Returns:
            Text and key tuple, or an error result payload.

        """
        raw_text: JsonValue = arguments.get("text")
        if raw_text is not None and not isinstance(raw_text, str):
            return self._tool_result(
                text="'text' must be a string.",
                is_error=True,
            )
        raw_key: JsonValue = arguments.get("key")
        if raw_key is not None and (
            not isinstance(raw_key, str) or raw_key not in self.send_keys
        ):
            return self._tool_result(
                text=f"Unsupported 'key' value: {raw_key!r}.",
                is_error=True,
            )
        raw_enter: JsonValue = arguments.get("enter")
        if raw_enter is not None and not isinstance(raw_enter, bool):
            return self._tool_result(
                text="'enter' must be a boolean.",
                is_error=True,
            )
        keys: list[str] = [raw_key] if isinstance(raw_key, str) else []
        if bool(raw_text) if raw_enter is None else raw_enter:
            keys.append("Enter")
        if (not raw_text) and not keys:
            return self._tool_result(
                text="Nothing to send: provide 'text', 'key' or 'enter'.",
                is_error=True,
            )
        return (raw_text if isinstance(raw_text, str) else "", tuple(keys))

    def _resolve_session(
        self,
        *,
        tool: str,
        arguments: JsonObject,
    ) -> str | JsonObject:
        """Resolve the optional session argument to one identifier.

        Args:
            tool: Tool name used in error text.
            arguments: Tool arguments.

        Returns:
            Session identifier, or an error result payload.

        """
        raw_session: JsonValue = arguments.get("session_id")
        if raw_session is not None and not isinstance(raw_session, str):
            return self._tool_result(
                text=f"'session_id' for {tool} must be a string.",
                is_error=True,
            )
        if raw_session:
            return raw_session
        entries: tuple[SessionEntry, ...] = self._service.list_entries()
        if len(entries) != 1:
            return self._tool_result(
                text=(
                    f"{tool} needs exactly one live District Terminal "
                    f"session; found {len(entries)}."
                ),
                is_error=True,
            )
        return entries[0].id

    def _tool_output(self, *, arguments: JsonObject) -> JsonObject:
        """Read the recent terminal output of one session.

        Args:
            arguments: Tool arguments.

        Returns:
            Tool result payload in MCP content form.

        """
        resolved: str | JsonObject = self._resolve_session(
            tool="district_output",
            arguments=arguments,
        )
        if not isinstance(resolved, str):
            return resolved
        entry: SessionEntry | None = next(
            (
                candidate
                for candidate in self._service.list_entries()
                if candidate.id == resolved
            ),
            None,
        )
        if entry is None:
            return self._tool_result(
                text=f"Unknown district session: {resolved}.",
                is_error=True,
            )
        output: str = Monitor.snapshot(entry=entry).output
        if not output.strip():
            return self._tool_result(
                text=f"No captured output for district session {resolved}.",
                structured={"session_id": resolved, "output": ""},
            )
        return self._tool_result(
            text=f"{output}\n",
            structured={"session_id": resolved, "output": output},
        )

    def _tool_events(self, *, arguments: JsonObject) -> JsonObject:
        """List recent District Terminal activity events.

        Args:
            arguments: Tool arguments.

        Returns:
            Tool result payload in MCP content form.

        """
        limit: JsonObject | int = self._limit(arguments=arguments)
        if isinstance(limit, dict):
            return limit
        raw_filter: JsonValue = arguments.get("filter")
        if raw_filter is not None and not isinstance(raw_filter, str):
            return self._tool_result(
                text="'filter' must be a string.",
                is_error=True,
            )
        filters: tuple[str, ...] = (
            (raw_filter,) if isinstance(raw_filter, str) and raw_filter else ()
        )
        rows: tuple[str, ...] = self._service.repository.database.event_json(
            filters=filters,
        )[-limit:]
        if not rows:
            return self._tool_result(
                text="No recorded district events.",
                structured={"events": []},
            )
        events: list[JsonObject] = []
        for row in rows:
            event: JsonValue = cast(typ="JsonValue", val=loads(s=row))
            if isinstance(event, dict):
                events.append(event)
        return self._tool_result(
            text=(
                "\n".join(self._event_line(event=event) for event in events)
                if events
                else "No recorded district events."
            ),
            structured=cast(typ="JsonObject", val={"events": events}),
        )

    def _tool_commands(self, *, arguments: JsonObject) -> JsonObject:
        """List recent commands recorded inside district sessions.

        Args:
            arguments: Tool arguments.

        Returns:
            Tool result payload in MCP content form.

        """
        limit: JsonObject | int = self._limit(arguments=arguments)
        if isinstance(limit, dict):
            return limit
        raw_session: JsonValue = arguments.get("session_id")
        if raw_session is not None and not isinstance(raw_session, str):
            return self._tool_result(
                text="'session_id' must be a string.",
                is_error=True,
            )
        rows: list[JsonValue] = [
            cast(typ="JsonValue", val=loads(s=row))
            for row in self._service.repository.database.command_json()
        ]
        if isinstance(raw_session, str) and raw_session:
            rows = [
                record
                for record in rows
                if isinstance(record, dict)
                and record.get("session_id") == raw_session
            ]
        records: list[JsonObject] = [
            record for record in rows[-limit:] if isinstance(record, dict)
        ]
        if not records:
            return self._tool_result(
                text="No recorded district commands.",
                structured={"commands": []},
            )
        lines: list[str] = [
            "EXIT\tSECONDS\tSESSION\tCOMMAND",
            *(
                "\t".join(
                    (
                        str(object=record.get("exit_code") or "-"),
                        str(object=record.get("duration_seconds") or "-"),
                        str(object=record.get("session_id") or "-"),
                        str(object=record.get("command") or "-"),
                    ),
                )
                for record in records
            ),
        ]
        return self._tool_result(
            text="\n".join(lines),
            structured=cast(typ="JsonObject", val={"commands": records}),
        )

    def _tool_health(self) -> JsonObject:
        """Report server health.

        Returns:
            Tool result payload in MCP content form.

        """
        live: int = len(self._service.list_entries())
        uptime: float = round(number=perf_counter() - self._started, ndigits=3)
        return self._tool_result(
            text=(
                f"district {Product.version} up {uptime}s, "
                f"{live} live session(s)"
                + (", read-only" if self._read_only else "")
                + "."
            ),
            structured={
                "version": Product.version,
                "uptime_seconds": uptime,
                "live_sessions": live,
                "read_only": self._read_only,
                "protocol_versions": cast(
                    typ="JsonValue",
                    val=list(self.supported_versions),
                ),
            },
        )

    def _tool_metrics(self, *, arguments: JsonObject) -> JsonObject:
        """Report call counts, errors and latency per tool.

        Args:
            arguments: Tool arguments.

        Returns:
            Tool result payload in MCP content form.

        """
        scope: JsonValue = arguments.get("scope", "process")
        if scope not in {"process", "all"}:
            return self._tool_result(
                text="'scope' must be 'process' or 'all'.",
                is_error=True,
            )
        snapshot: JsonObject = self.stats(scope=scope)
        return self._tool_result(
            text=(
                f"{snapshot['calls']} call(s), {snapshot['errors']} "
                f"error(s), scope {scope}."
            ),
            structured=snapshot,
        )

    def _tool_history(self, *, arguments: JsonObject) -> JsonObject:
        """List served calls with usage, payload metadata and origin.

        Args:
            arguments: Tool arguments.

        Returns:
            Tool result payload in MCP content form.

        """
        fields: dict[str, str] = {}
        for key in (
            "tool",
            "outcome",
            "client",
            "origin",
            "peer",
            "session",
            "text",
            "since",
            "until",
        ):
            value: JsonValue = arguments.get(key, "")
            if not isinstance(value, str):
                return self._tool_result(
                    text=f"'{key}' must be a string.",
                    is_error=True,
                )
            fields[key] = value
        limit: JsonObject | int = self._limit(arguments=arguments)
        if isinstance(limit, dict):
            return limit
        calls: list[JsonObject] = self.history(
            query=HistoryQuery(**fields, limit=limit),
        )
        return self._tool_result(
            text=(
                "\n".join(
                    f"{call['timestamp']}  {call['tool'] or call['method']}"
                    f"  {call['outcome']}  {call['origin_kind'] or '-'}"
                    f"  {call['peer'] or '-'}  {call['seconds']}s"
                    for call in calls
                )
                or "No matching MCP calls."
            ),
            structured={
                "calls": cast(typ="JsonValue", val=calls),
                "count": len(calls),
            },
        )

    def _limit(self, *, arguments: JsonObject) -> JsonObject | int:
        """Resolve the optional positive limit argument.

        Args:
            arguments: Tool arguments.

        Returns:
            Positive limit, or an error result payload.

        """
        raw_limit: JsonValue = arguments.get("limit")
        if raw_limit is None:
            return 20
        if (
            not isinstance(raw_limit, int)
            or isinstance(raw_limit, bool)
            or raw_limit <= 0
        ):
            return self._tool_result(
                text="'limit' must be a positive integer.",
                is_error=True,
            )
        return raw_limit

    def _send(self, *, message: JsonObject) -> None:
        """Write one newline-delimited response.

        Args:
            message: Response object.

        """
        _ = self._writer.write(
            dumps(obj=message, separators=(",", ":")).encode(encoding="utf-8")
            + b"\n",
        )
        self._writer.flush()
