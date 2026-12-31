# Copyright (c) 2026
"""Bounded JSON-lines adapters for owner-attached provider streams."""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from json import dumps, loads
from typing import Final, Protocol, TextIO, cast, final

from tools.agentbridge.mailbox import (
    Dispatch,
    Limits,
    Provider,
    Session,
    State,
    checked_id,
    checked_text,
)

type JSON = bool | int | float | str | list[JSON] | dict[str, JSON] | None


class WireLimits:
    """Frame budget independent of provider transport.

    Attributes:
        bytes: Maximum encoded provider frame size.
        completed_items: Maximum completed items retained per scoped turn.

    """

    bytes: Final[int] = 65_536
    completed_items: Final[int] = 128


class EventKind(StrEnum):
    """Observable provider information, excluding raw tool input.

    Attributes:
        ACK: Provider acknowledged an exact message.
        ASK: Native owner action is required.
        FAILED: Provider reported terminal failure.
        FINISHED: Provider reported terminal success.
        IGNORED: Unrelated event omitted.
        TEXT: Scoped text observation.

    """

    ACK = "ack"
    TEXT = "text"
    ASK = "native-owner-action"
    FINISHED = "finished"
    FAILED = "failed"
    IGNORED = "ignored"


@dataclass(frozen=True, slots=True)
class Event:
    """Sanitized provider observation.

    Attributes:
        kind: Sanitized event classification.
        text: Bounded associated text, when applicable.
        authoritative: Whether terminal text is a complete native message.

    """

    kind: EventKind
    text: str = ""
    authoritative: bool = False


def _mapping(*, value: JSON) -> dict[str, JSON]:
    """Return a JSON object or a safe empty projection.

    Args:
        value: Parsed JSON value.

    Returns:
        A dictionary, or an empty one.

    """
    return value if isinstance(value, dict) else {}


def _string(*, value: JSON) -> str:
    """Project a bounded text field only.

    Args:
        value: JSON value.

    Returns:
        Original text or an empty value.

    """
    return value if isinstance(value, str) else ""


def parse(*, line: str) -> dict[str, JSON]:
    """Parse one complete bounded JSON object, never accept trailing frames.

    Args:
        line: Complete UTF-8 JSON line.

    Returns:
        Parsed top-level dictionary.

    Raises:
        ValueError: If framing or object shape is invalid.
        TypeError: If the input has an invalid type.

    """
    if (
        not line.endswith("""\

""")
        or len(line.encode(encoding="utf-8")) > WireLimits.bytes
    ):
        msg: str = "Incomplete or oversized frame"
        raise ValueError(msg)
    value: JSON = cast(typ="JSON", val=loads(s=line))
    if not isinstance(value, dict):
        msg = "Expected one JSON object"
        raise TypeError(msg)
    return value


def _read_frame(*, line: str) -> dict[str, JSON]:
    """Reject EOF instead of mistaking it for a successful result.

    Args:
        line: A single read from the owner-attached stream.

    Returns:
        Parsed frame.

    Raises:
        EOFError: If the provider ended without a terminal result.

    """
    if not line:
        msg: str = "Provider ended before completion"
        raise EOFError(msg)
    return parse(line=line)


def claude_arguments(*, native_id: str) -> tuple[str, ...]:
    """Describe the documented resume transport; never execute this command.

    Args:
        native_id: Explicitly enrolled existing session identifier.

    Returns:
        Fixed argv for a separately authorized local provider host.

    """
    return (
        "claude",
        "--print",
        "--resume",
        checked_id(identifier=native_id),
        "--input-format",
        "stream-json",
        "--output-format",
        "stream-json",
        "--verbose",
        "--replay-user-messages",
        "--permission-mode",
        "default",
    )


def codex_resume_frame(*, native_id: str, request_id: str) -> str:
    """Describe a resume request for an already initialized Codex app-server.

    This is only a specification for the separately authorized host. It does
    not attach, discover sockets, resume threads, or override permissions.

    Args:
        native_id: Explicitly enrolled existing thread identity.
        request_id: Host-selected unique request identity.

    Returns:
        One JSON-RPC line with no permission or worktree override.

    """
    return (
        dumps(
            obj={
                "id": checked_id(identifier=request_id),
                "method": "thread/resume",
                "params": {"threadId": checked_id(identifier=native_id)},
            },
            separators=(",", ":"),
        )
        + """\

"""
    )


def _encode(*, dispatch: Dispatch) -> str:
    """Encode only a claimed text message for its declared provider.

    Args:
        dispatch: Claimed message with enrollment identity.

    Returns:
        One JSON line.

    Raises:
        ValueError: If dispatch is inactive or provider unsupported.

    """
    if (
        not dispatch.session.active
        or dispatch.receipt.state != State.RUNNING
        or dispatch.receipt.session_id != dispatch.session.identifier
    ):
        msg: str = "Dispatch is not bound to a claimed enrollment"
        raise ValueError(msg)
    native: str = checked_id(identifier=dispatch.session.native_id)
    message: str = checked_text(text=dispatch.receipt.message)
    frame: dict[str, JSON]
    if dispatch.session.provider == Provider.CLAUDE:
        frame = {
            "type": "user",
            "message": {"role": "user", "content": message},
            "parent_tool_use_id": None,
            "session_id": native,
        }
    elif dispatch.session.provider == Provider.CODEX:
        frame = {
            "id": checked_id(identifier=dispatch.receipt.request_id),
            "method": "turn/start",
            "params": {
                "threadId": native,
                "input": [
                    {"type": "text", "text": message, "text_elements": []},
                ],
            },
        }
    else:
        msg = "Provider has no wire transport"
        raise ValueError(msg)
    line: str = (
        dumps(obj=frame, ensure_ascii=False, separators=(",", ":"))
        + """\

"""
    )
    if len(line.encode(encoding="utf-8")) > WireLimits.bytes:
        msg = "Encoded frame exceeds limit"
        raise ValueError(msg)
    return line


class Authority(Protocol):
    """Scoped in-memory or durable authority trusted by the local host."""

    def emit(
        self,
        *,
        dispatch: Dispatch,
        adapter: str,
        write: Callable[[], None],
    ) -> None:
        """Authorize one exact native write.

        Args:
            adapter: Exact scoped adapter capability.
            dispatch: Exact claimed request.
            write: Trusted local stream write callback.

        """
        ...

    def verify_active(self, *, dispatch: Dispatch, adapter: str) -> None:
        """Revalidate active receipt scope before reading native output.

        Args:
            adapter: Exact scoped adapter capability.
            dispatch: Exact claimed request.

        """
        ...


@final
class AttachedStream:
    """One pre-attached, single-turn stream pair owned by the native host.

    Requires provider CLI/SDK initialization and resume by its owner. No
    process launch, provider authentication, secret forwarding, approval
    response, entitlement change or network socket is provided here.
    """

    def __init__(
        self,
        *,
        session: Session,
        reader: TextIO,
        writer: TextIO,
    ) -> None:
        """Bind an existing initialized, dedicated provider stream.

        Args:
            session: Owner-enrolled native session.
            reader: Provider event stream owned by caller.
            writer: Provider input stream owned by caller.

        Raises:
            ValueError: If the enrollment is inactive or unsupported.

        """
        if not session.active or session.provider not in {
            Provider.CLAUDE,
            Provider.CODEX,
        }:
            msg: str = "Invalid transport enrollment"
            raise ValueError(msg)
        self._session: Session = session
        self._reader: TextIO = reader
        self._writer: TextIO = writer
        self._active: Dispatch | None = None
        self._native_turn: str = ""
        self._completed: dict[str, tuple[str, str]] = {}
        self._broken: bool = False

    def send(
        self,
        *,
        dispatch: Dispatch,
        mailbox: Authority,
        adapter: str,
    ) -> None:
        """Write one approved dispatch, without automatic retries.

        Args:
            dispatch: Matching mailbox claim.
            mailbox: Authority that minted the claim.
            adapter: Exact scoped adapter capability.

        Raises:
            ValueError: If another turn is active or session differs.
            OSError: If the native writer fails; stream is retired.

        """
        if (
            self._broken
            or self._active is not None
            or dispatch.session != self._session
        ):
            msg: str = "Stream is unavailable or bound to another turn"
            raise ValueError(msg)
        line: str = _encode(dispatch=dispatch)

        def write() -> None:
            """Transmit the already validated frame exactly once.

            Raises:
                OSError: If the synthetic or native stream write fails.

            """
            if self._writer.write(line) != len(line):
                msg: str = "Short provider write"
                raise OSError(msg)
            self._writer.flush()

        try:
            mailbox.emit(dispatch=dispatch, adapter=adapter, write=write)
        except OSError:
            self._broken = True
            raise
        self._active = dispatch

    def read(self, *, mailbox: Authority, adapter: str) -> Event:
        """Read one bounded native event for the active turn.

        Args:
            mailbox: Authority that minted the claim.
            adapter: Exact scoped adapter capability.

        Returns:
            Sanitized, exact-scope observation.

        Raises:
            PermissionError: If owner revoked or claim invalidated.
            ValueError: If the stream is retired or frame is mismatched.
            EOFError: If the provider stream ended; no automatic replay.

        """
        if self._broken or self._active is None:
            msg: str = "No active provider turn"
            raise ValueError(msg)
        try:
            mailbox.verify_active(dispatch=self._active, adapter=adapter)
            line: str = self._reader.readline(WireLimits.bytes + 1)
            mailbox.verify_active(dispatch=self._active, adapter=adapter)
            event: Event = self._observe(
                frame=_read_frame(line=line),
                dispatch=self._active,
            )
        except (TypeError, ValueError, EOFError, OSError):
            self._broken = True
            raise
        if event.kind in {EventKind.FINISHED, EventKind.FAILED}:
            self._active = None
            self._native_turn = ""
            self._completed.clear()
        return event

    def _observe(self, *, frame: dict[str, JSON], dispatch: Dispatch) -> Event:
        """Decode only matching provider events; never execute tool requests.

        Args:
            frame: Parsed native event.
            dispatch: Active exact claim.

        Returns:
            Sanitized observation or ignored unrelated event.

        """
        return (
            self._claude(frame=frame, dispatch=dispatch)
            if self._session.provider == Provider.CLAUDE
            else self._codex(frame=frame, dispatch=dispatch)
        )

    def _claude(self, *, frame: dict[str, JSON], dispatch: Dispatch) -> Event:
        """Recognize documented Claude stream message kinds.

        Args:
            frame: Parsed native message.
            dispatch: Active request.

        Returns:
            Scoped text, acknowledgement, owner action, or terminal status.

        """
        kind: JSON = frame.get("type")
        if kind == "control_request":
            return Event(
                kind=EventKind.ASK,
                text="Native provider action requires its owner",
            )
        if frame.get("session_id") != self._session.native_id:
            return Event(kind=EventKind.IGNORED)
        if kind == "result":
            text: str = _string(value=frame.get("result"))
            return (
                Event(
                    kind=EventKind.FINISHED,
                    text=checked_text(text=text),
                    authoritative=True,
                )
                if frame.get("subtype") == "success"
                and frame.get("is_error") is False
                else Event(
                    kind=EventKind.FAILED,
                    text="Native provider did not report success",
                )
            )
        message: dict[str, JSON] = _mapping(value=frame.get("message"))
        if (
            kind == "user"
            and message.get("role") == "user"
            and message.get("content") == dispatch.receipt.message
        ):
            return Event(kind=EventKind.ACK)
        content: JSON = message.get("content")
        if (
            kind == "assistant"
            and message.get("role") == "assistant"
            and isinstance(content, list)
        ):
            text = """\

""".join(
                _string(value=block.get("text"))
                for block in content
                if isinstance(block, dict) and block.get("type") == "text"
            )
            if text.strip():
                return Event(kind=EventKind.TEXT, text=checked_text(text=text))
        return Event(kind=EventKind.IGNORED)

    def _remember_completed(self, *, item: JSON) -> None:
        """Retain an exact, bounded assistant completion for the scoped turn.

        Args:
            item: One native item after exact thread/turn correlation.

        Raises:
            ValueError: If item identity, phase, size or duplicate conflicts.
            TypeError: If completed assistant text is not a string.

        """
        row: dict[str, JSON] = _mapping(value=item)
        kind: JSON = row.get("type")
        if not isinstance(kind, str):
            msg: str = "Completed native item type missing"
            raise TypeError(msg)
        if kind != "agentMessage":
            return
        identifier: str = checked_id(identifier=_string(value=row.get("id")))
        raw_phase: JSON = row.get("phase")
        if raw_phase is not None and raw_phase not in (
            "commentary",
            "partial_answer",
            "final_answer",
        ):
            msg = "Invalid completed assistant phase"
            raise ValueError(msg)
        phase: str = _string(value=raw_phase)
        raw_text: JSON = row.get("text")
        if not isinstance(raw_text, str):
            msg = "Completed native assistant text missing"
            raise TypeError(msg)
        text: str = checked_text(text=raw_text)
        previous: tuple[str, str] | None = self._completed.get(identifier)
        if previous is not None:
            if previous != (phase, text):
                msg = "Conflicting completed assistant item"
                raise ValueError(msg)
            return
        if len(self._completed) >= WireLimits.completed_items or (
            sum(
                len(value[1].encode(encoding="utf-8"))
                for value in self._completed.values()
            )
            + len(text.encode(encoding="utf-8"))
            > Limits.payload_bytes
        ):
            msg = "Completed assistant items exceed budget"
            raise ValueError(msg)
        self._completed[identifier] = (phase, text)

    def _terminal_codex(self, *, turn: dict[str, JSON]) -> Event:
        """Prefer the complete native assistant answer over streamed fragments.

        Args:
            turn: Matching native terminal turn notification.

        Returns:
            Authoritative text or explicit streaming-only completion.

        Raises:
            TypeError: If terminal item data has an invalid type.
            ValueError: If terminal items exceed bounds or conflict.

        """
        if turn.get("status") != "completed":
            return Event(kind=EventKind.FAILED)
        items: JSON = turn.get("items")
        ordered: list[str] = []
        if "items" in turn:
            if not isinstance(items, list):
                msg: str = "Invalid terminal item collection"
                raise TypeError(msg)
            if len(items) > WireLimits.completed_items:
                msg = "Terminal item collection exceeds budget"
                raise ValueError(msg)
            for item in items:
                if not isinstance(item, dict):
                    msg = "Malformed terminal item"
                    raise TypeError(msg)
                self._remember_completed(item=item)
                if item.get("type") == "agentMessage":
                    ordered.append(_string(value=item.get("id")))
        explicit: list[str] = [
            text
            for phase, text in self._completed.values()
            if phase == "final_answer"
        ]
        if len(explicit) > 1:
            msg = "Conflicting terminal assistant items"
            raise ValueError(msg)
        # A terminal item list is ordered native evidence. Fall back only to
        # completed-item notification order if it contains no legacy answer.
        legacy: list[str] = [
            self._completed[identifier][1]
            for identifier in ordered
            if not self._completed[identifier][0]
        ] or [text for phase, text in self._completed.values() if not phase]
        final_text: str = (
            explicit[0] if explicit else legacy[-1] if legacy else ""
        )
        return Event(
            kind=EventKind.FINISHED,
            text=final_text,
            authoritative=bool(final_text),
        )

    def _codex_ack(self, *, frame: dict[str, JSON]) -> Event:
        """Accept only the expected native turn-start response.

        Args:
            frame: Matched request response.

        Returns:
            Scoped acknowledgement or rejection.

        Raises:
            ValueError: If a duplicate acknowledgement conflicts.

        """
        if frame.get("error") is not None:
            if self._native_turn:
                msg: str = "Conflicting native turn acknowledgement"
                raise ValueError(msg)
            return Event(
                kind=EventKind.FAILED,
                text="Native turn start was rejected",
            )
        turn: dict[str, JSON] = _mapping(
            value=_mapping(value=frame.get("result")).get("turn"),
        )
        native_turn: str = checked_id(
            identifier=_string(value=turn.get("id")),
        )
        if self._native_turn and self._native_turn != native_turn:
            msg = "Conflicting native turn acknowledgement"
            raise ValueError(msg)
        self._native_turn = native_turn
        return Event(kind=EventKind.ACK)

    def _codex_item(
        self,
        *,
        method: JSON,
        params: dict[str, JSON],
        request: bool,
    ) -> Event:
        """Interpret only already-correlated native item notifications.

        Args:
            method: Native notification name.
            params: Matched turn parameters.
            request: Whether this frame carries a native request identifier.

        Returns:
            Scoped item observation.

        Raises:
            TypeError: If native item data has an invalid type.
            ValueError: If native item data exceeds bounds or conflicts.

        """
        if method == "item/completed":
            item: JSON = params.get("item")
            if not isinstance(item, dict):
                msg: str = "Malformed completed native item"
                raise TypeError(msg)
            self._remember_completed(item=item)
        elif method == "item/agentMessage/delta":
            delta: JSON = params.get("delta")
            if not isinstance(delta, str):
                msg = "Invalid native text delta"
                raise TypeError(msg)
            if len(delta.encode(encoding="utf-8")) > Limits.payload_bytes:
                msg = "Native text delta exceeds budget"
                raise ValueError(msg)
            if delta:
                return Event(kind=EventKind.TEXT, text=delta)
        elif (
            isinstance(method, str)
            and method.endswith("/requestApproval")
            and request
        ):
            return Event(
                kind=EventKind.ASK,
                text="Native provider action requires its owner",
            )
        return Event(kind=EventKind.IGNORED)

    def _codex(self, *, frame: dict[str, JSON], dispatch: Dispatch) -> Event:
        """Recognize Codex app-server result and turn-bound notifications.

        Args:
            frame: JSON-RPC response or notification.
            dispatch: Active claim.

        Returns:
            Exact turn observation or ignored unrelated event.

        """
        method: JSON = frame.get("method")
        params: dict[str, JSON] = _mapping(value=frame.get("params"))
        if method is None and frame.get("id") == dispatch.receipt.request_id:
            return self._codex_ack(frame=frame)
        if (
            not self._native_turn
            or params.get("threadId") != self._session.native_id
        ):
            return Event(kind=EventKind.IGNORED)
        if method == "turn/completed":
            turn: dict[str, JSON] = _mapping(value=params.get("turn"))
            if turn.get("id") == self._native_turn:
                return self._terminal_codex(turn=turn)
        return (
            self._codex_item(
                method=method,
                params=params,
                request="id" in frame,
            )
            if params.get("turnId") == self._native_turn
            else Event(kind=EventKind.IGNORED)
        )
