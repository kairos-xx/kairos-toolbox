# Copyright (c) 2026
"""Owner-mediated, finite relay over already initialized dedicated streams."""

from dataclasses import dataclass, field
from typing import Final, TextIO, final

from tools.agentbridge.mailbox import (
    Dispatch,
    Limits,
    Provider,
    Receipt,
    Session,
    State,
)
from tools.agentbridge.store import PersistentMailbox
from tools.agentbridge.transport import AttachedStream, Event, EventKind


@final
class Constants:
    """Group module-level constants.

    Attributes:
        max_events: Grouped module constant.

    """

    max_events: Final[int] = 128


@dataclass(frozen=True, slots=True)
class NativeBinding:
    """Explicit session and dedicated owner-managed native stream pair.

    Attributes:
        adapter: Exact scoped adapter capability.
        reader: Dedicated owner-managed event stream.
        session: Explicit owner-enrolled session.
        writer: Dedicated owner-managed input stream.

    """

    session: Session
    adapter: str = field(repr=False)
    reader: TextIO = field(repr=False)
    writer: TextIO = field(repr=False)


@final
class Relay:
    """Pump one approved turn at a time; no model launch or native approval."""

    def __init__(
        self,
        *,
        store: PersistentMailbox,
        owner: str,
        binding: NativeBinding,
    ) -> None:
        """Validate an explicit owner-provided binding before attachment.

        Args:
            store: Private durable mailbox.
            owner: Exact owner capability.
            binding: Existing dedicated owner-approved provider streams.

        Raises:
            PermissionError: If enrollment is not active and exact.

        """
        self._store: PersistentMailbox = store
        self._binding: NativeBinding = binding
        self._authorize(owner=owner)
        self._stream: AttachedStream = AttachedStream(
            session=binding.session,
            reader=binding.reader,
            writer=binding.writer,
        )
        self._dispatch: Dispatch | None = None
        self._text: str = ""
        self._retired: bool = False

    def advance(self, *, owner: str) -> Receipt | None:
        """Admit one turn or continue its native response for a finite batch.

        Call again only after the owner has handled a native ASK separately.
        The host must provide I/O with its own blocking read/write deadline.
        No retry after an ambiguous error; reconcile the native state first.

        Args:
            owner: Exact owner capability for this invocation.

        Returns:
            Terminal or ASK receipt; None if idle or event batch exhausted.

        Raises:
            ValueError: If the relay has already retired or framing fails.
            OSError: If native stream I/O fails.

        """
        self._authorize(owner=owner)
        if self._retired:
            msg: str = "Relay retired; reconcile native session before reuse"
            raise ValueError(msg)
        try:
            return self._advance()
        except (OSError, EOFError, TypeError, ValueError):
            self._retired = True
            raise

    def _authorize(self, *, owner: str) -> None:
        """Check exact owner-known active session.

        Args:
            owner: Exact owner capability.

        Raises:
            PermissionError: If enrollment no longer active.

        """
        session: Session = self._binding.session
        if not session.active or session not in self._store.sessions(
            owner=owner,
        ):
            msg: str = "Exact active owner enrollment required"
            raise PermissionError(msg)

    def _report(self, *, event: Event, dispatch: Dispatch) -> Receipt:
        """Persist a sanitized terminal or owner-action observation.

        Args:
            event: Exact scoped native event.
            dispatch: Matching active mailbox dispatch.

        Returns:
            Durable updated receipt.

        Raises:
            ValueError: If a qualified streaming-only receipt exceeds budget.

        """
        state: State = {
            EventKind.ASK: State.ASK,
            EventKind.FINISHED: State.FINISHED,
            EventKind.FAILED: State.FAILED,
        }[event.kind]
        text: str = (
            event.text
            or self._text.strip()
            or (
                "Native provider completed"
                if state == State.FINISHED
                else "Native provider did not succeed"
            )
        )
        if (
            state == State.FINISHED
            and self._binding.session.provider == Provider.CODEX
            and (not event.authoritative)
        ):
            text = (
                """\
Streaming-only; completed assistant text unavailable.
"""
                + text
            )
            if len(text.encode(encoding="utf-8")) > Limits.payload_bytes:
                msg: str = "Qualified streaming response exceeds budget"
                raise ValueError(msg)
        receipt: Receipt = self._store.report(
            session_id=self._binding.session.identifier,
            adapter=self._binding.adapter,
            request_id=dispatch.receipt.request_id,
            state=state,
            text=text,
        )
        if state != State.ASK:
            self._dispatch = None
            self._text = ""
        return receipt

    def _accumulate(self, *, text: str) -> None:
        """Append response text only within the durable receipt byte budget.

        Args:
            text: Scoped response fragment.

        Raises:
            ValueError: If accumulated text exceeds the receipt budget.

        """
        combined: str = self._text + text
        if len(combined.encode(encoding="utf-8")) > Limits.payload_bytes:
            msg: str = "Native response exceeds local receipt budget"
            raise ValueError(msg)
        self._text = combined

    def _advance(self) -> Receipt | None:
        """Claim at most one approved message and process finite observations.

        Returns:
            Terminal or owner-action receipt, otherwise None.

        """
        if self._dispatch is None:
            self._dispatch = self._store.claim(
                session_id=self._binding.session.identifier,
                adapter=self._binding.adapter,
            )
            if self._dispatch is None:
                return None
            self._stream.send(
                dispatch=self._dispatch,
                mailbox=self._store,
                adapter=self._binding.adapter,
            )
        for _ in range(Constants.max_events):
            event: Event = self._stream.read(
                mailbox=self._store,
                adapter=self._binding.adapter,
            )
            if event.kind == EventKind.TEXT:
                self._accumulate(text=event.text)
            elif event.kind in {
                EventKind.ASK,
                EventKind.FINISHED,
                EventKind.FAILED,
            }:
                return self._report(event=event, dispatch=self._dispatch)
        return None
