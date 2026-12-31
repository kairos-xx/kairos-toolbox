# Copyright (c) 2026
"""Deterministic owner-scope and native-wire protocol acceptance tests."""

from concurrent.futures import Future, ThreadPoolExecutor
from io import StringIO
from json import dumps
from secrets import token_urlsafe

import pytest

from tools.agentbridge import (
    Dispatch,
    Enrollment,
    Mailbox,
    Provider,
    Receipt,
    State,
)
from tools.agentbridge.transport import (
    JSON,
    AttachedStream,
    Event,
    EventKind,
    claude_arguments,
    codex_resume_frame,
    parse,
)


def _expect(*, condition: bool) -> None:
    """Use explicit test assertion rather than removable Python assert.

    Args:
        condition: Required fixture condition.

    Raises:
        AssertionError: If a required synthetic condition fails.

    """
    if not condition:
        msg: str = "Synthetic protocol assertion failed"
        raise AssertionError(msg)


def _setup(
    provider: Provider = Provider.CLAUDE,
) -> tuple[Mailbox, str, Enrollment]:
    """Create a synthetic owner and session.

    Args:
        provider: Synthetic provider namespace.

    Returns:
        Synthetic mailbox, owner capability and scoped enrollment.

    """
    owner: str = token_urlsafe(nbytes=32)
    mailbox: Mailbox = Mailbox(owner=owner)
    enrollment: Enrollment = mailbox.enroll(
        owner=owner,
        provider=provider,
        native_id="fixture-session",
    )
    return mailbox, owner, enrollment


def _claim(
    mailbox: Mailbox,
    owner: str,
    enrollment: Enrollment,
    request_id: str = "request-1",
) -> Dispatch:
    """Review then claim exactly one synthetic request.

    Args:
        enrollment: Synthetic recipient enrollment.
        mailbox: Synthetic mailbox instance.
        owner: Synthetic owner capability.
        request_id: Stable synthetic request identity.

    Returns:
        Exact approved synthetic dispatch.

    Raises:
        AssertionError: If a required synthetic condition fails.

    """
    receipt: Receipt = mailbox.submit(
        session_id=enrollment.identifier,
        sender=enrollment.sender,
        request_id=request_id,
        message="Synthetic status inquiry",
    )
    _expect(condition=receipt.state == State.APPROVAL)
    _expect(
        condition=mailbox.claim(
            session_id=enrollment.identifier,
            adapter=enrollment.adapter,
        )
        is None,
    )
    _expect(condition=mailbox.review(owner=owner) == (receipt,))
    _ = mailbox.decide(owner=owner, request_id=request_id, approve=True)
    dispatch: Dispatch | None = mailbox.claim(
        session_id=enrollment.identifier,
        adapter=enrollment.adapter,
    )
    if dispatch is None:
        msg: str = "Expected a queued claim"
        raise AssertionError(msg)
    return dispatch


def _wire(*frames: dict[str, JSON]) -> StringIO:
    """Serialize synthetic event frames.

    Args:
        frames: Synthetic provider event frames.

    Returns:
        Inert encoded provider event stream.

    """
    return StringIO(
        initial_value="".join(
            dumps(obj=frame)
            + """\

"""
            for frame in frames
        ),
    )


def test_claude_bidirectional() -> None:
    """Verify exact Claude message and reply framing."""
    mailbox, owner, enrollment = _setup()
    dispatch: Dispatch = _claim(
        mailbox=mailbox,
        owner=owner,
        enrollment=enrollment,
    )
    wire: StringIO = _wire(
        {
            "type": "user",
            "session_id": "fixture-session",
            "message": {"role": "user", "content": "Synthetic status inquiry"},
        },
        {
            "type": "assistant",
            "session_id": "elsewhere",
            "message": {
                "role": "assistant",
                "content": [{"type": "text", "text": "not ours"}],
            },
        },
        {
            "type": "assistant",
            "session_id": "fixture-session",
            "message": {
                "role": "assistant",
                "content": [
                    {"type": "text", "text": "Working"},
                    {"type": "tool_use", "input": {"private": "not exposed"}},
                ],
            },
        },
        {"type": "control_request", "request": {"command": "never forward"}},
        {
            "type": "result",
            "session_id": "fixture-session",
            "subtype": "success",
            "is_error": False,
            "result": "Finished fixture",
        },
    )
    output: StringIO = StringIO()
    stream: AttachedStream = AttachedStream(
        session=dispatch.session,
        reader=wire,
        writer=output,
    )
    stream.send(dispatch=dispatch, mailbox=mailbox, adapter=enrollment.adapter)
    _expect(
        condition=parse(line=output.getvalue())
        == {
            "type": "user",
            "message": {"role": "user", "content": "Synthetic status inquiry"},
            "parent_tool_use_id": None,
            "session_id": "fixture-session",
        },
    )
    _expect(
        condition=stream.read(mailbox=mailbox, adapter=enrollment.adapter).kind
        == EventKind.ACK,
    )
    _expect(
        condition=stream.read(mailbox=mailbox, adapter=enrollment.adapter).kind
        == EventKind.IGNORED,
    )
    _expect(
        condition=stream.read(mailbox=mailbox, adapter=enrollment.adapter).text
        == "Working",
    )
    ask: Event = stream.read(mailbox=mailbox, adapter=enrollment.adapter)
    _expect(condition=ask.kind == EventKind.ASK and "forward" not in ask.text)
    _ = mailbox.report(
        session_id=enrollment.identifier,
        adapter=enrollment.adapter,
        request_id=dispatch.receipt.request_id,
        state=State.ASK,
        text=ask.text,
    )
    _expect(
        condition=mailbox.claim(
            session_id=enrollment.identifier,
            adapter=enrollment.adapter,
        )
        is None,
    )
    done: Event = stream.read(mailbox=mailbox, adapter=enrollment.adapter)
    _expect(condition=done.kind == EventKind.FINISHED)
    receipt: Receipt = mailbox.report(
        session_id=enrollment.identifier,
        adapter=enrollment.adapter,
        request_id=dispatch.receipt.request_id,
        state=State.FINISHED,
        text=done.text,
    )
    _expect(
        condition=mailbox.read(
            session_id=enrollment.identifier,
            sender=enrollment.sender,
            request_id=receipt.request_id,
        )
        == receipt,
    )
    _expect(condition=receipt.response == "Finished fixture")
    _expect(
        condition=mailbox.report(
            session_id=enrollment.identifier,
            adapter=enrollment.adapter,
            request_id=receipt.request_id,
            state=State.FINISHED,
            text=done.text,
        )
        == receipt,
    )


def test_codex_bidirectional() -> None:
    """Verify exact Codex thread and turn framing."""
    mailbox, owner, enrollment = _setup(provider=Provider.CODEX)
    dispatch: Dispatch = _claim(
        mailbox=mailbox,
        owner=owner,
        enrollment=enrollment,
    )
    wire: StringIO = _wire(
        {"id": "other", "result": {"turn": {"id": "bad"}}},
        {"id": "request-1", "result": {"turn": {"id": "turn-1"}}},
        {
            "method": "item/agentMessage/delta",
            "params": {
                "threadId": "fixture-session",
                "turnId": "other",
                "delta": "wrong",
            },
        },
        {
            "method": "item/agentMessage/delta",
            "params": {
                "threadId": "fixture-session",
                "turnId": "turn-1",
                "delta": "Done.",
            },
        },
        {
            "id": "approval",
            "method": "item/commandExecution/requestApproval",
            "params": {
                "threadId": "fixture-session",
                "turnId": "turn-1",
                "command": "not forwarded",
            },
        },
        {
            "method": "turn/completed",
            "params": {
                "threadId": "fixture-session",
                "turn": {"id": "turn-1", "status": "completed"},
            },
        },
    )
    output: StringIO = StringIO()
    stream: AttachedStream = AttachedStream(
        session=dispatch.session,
        reader=wire,
        writer=output,
    )
    stream.send(dispatch=dispatch, mailbox=mailbox, adapter=enrollment.adapter)
    frame: dict[str, JSON] = parse(line=output.getvalue())
    _expect(
        condition=frame
        == {
            "id": "request-1",
            "method": "turn/start",
            "params": {
                "threadId": "fixture-session",
                "input": [
                    {
                        "type": "text",
                        "text": dispatch.receipt.message,
                        "text_elements": [],
                    },
                ],
            },
        },
    )
    _expect(
        condition=stream.read(mailbox=mailbox, adapter=enrollment.adapter).kind
        == EventKind.IGNORED,
    )
    _expect(
        condition=stream.read(mailbox=mailbox, adapter=enrollment.adapter).kind
        == EventKind.ACK,
    )
    _expect(
        condition=stream.read(mailbox=mailbox, adapter=enrollment.adapter).kind
        == EventKind.IGNORED,
    )
    text: Event = stream.read(mailbox=mailbox, adapter=enrollment.adapter)
    _expect(condition=text.kind == EventKind.TEXT and text.text == "Done.")
    _expect(
        condition=stream.read(mailbox=mailbox, adapter=enrollment.adapter).kind
        == EventKind.ASK,
    )
    _expect(
        condition=stream.read(mailbox=mailbox, adapter=enrollment.adapter).kind
        == EventKind.FINISHED,
    )
    receipt: Receipt = mailbox.report(
        session_id=enrollment.identifier,
        adapter=enrollment.adapter,
        request_id="request-1",
        state=State.FINISHED,
        text=text.text,
    )
    _expect(condition=receipt.state == State.FINISHED)


def test_no_cross_scope_or_approval_bypass() -> None:
    """Reject unauthorized messages and approval spoofing."""
    mailbox, owner, enrollment = _setup()
    other: Enrollment = mailbox.enroll(
        owner=owner,
        provider=Provider.CODEX,
        native_id="second",
    )
    with pytest.raises(expected_exception=PermissionError):
        _ = mailbox.submit(
            session_id=enrollment.identifier,
            sender=other.sender,
            request_id="request-1",
            message="Denied",
        )
    receipt: Receipt = mailbox.submit(
        session_id=enrollment.identifier,
        sender=enrollment.sender,
        request_id="request-1",
        message="Exact",
    )
    with pytest.raises(expected_exception=PermissionError):
        _ = mailbox.decide(
            owner=enrollment.adapter,
            request_id=receipt.request_id,
            approve=True,
        )
    _expect(
        condition=mailbox.claim(
            session_id=enrollment.identifier,
            adapter=enrollment.adapter,
        )
        is None,
    )
    with pytest.raises(expected_exception=PermissionError):
        _ = mailbox.read(
            session_id=other.identifier,
            sender=other.sender,
            request_id=receipt.request_id,
        )
    with pytest.raises(
        expected_exception=ValueError,
        match="Conflicting idempotency key",
    ):
        _ = mailbox.submit(
            session_id=enrollment.identifier,
            sender=enrollment.sender,
            request_id="request-1",
            message="Changed",
        )
    _expect(
        condition=mailbox.submit(
            session_id=enrollment.identifier,
            sender=enrollment.sender,
            request_id="request-1",
            message="Exact",
        )
        == receipt,
    )
    _expect(
        condition=mailbox.decide(
            owner=owner,
            request_id="request-1",
            approve=False,
        ).state
        == State.REJECTED,
    )
    _expect(
        condition=mailbox.claim(
            session_id=enrollment.identifier,
            adapter=enrollment.adapter,
        )
        is None,
    )


def test_revoked_claim_cannot_emit() -> None:
    """Retire an already claimed message before emission."""
    mailbox, owner, enrollment = _setup()
    dispatch: Dispatch = _claim(
        mailbox=mailbox,
        owner=owner,
        enrollment=enrollment,
    )
    mailbox.revoke(owner=owner, session_id=enrollment.identifier)
    output: StringIO = StringIO()
    stream: AttachedStream = AttachedStream(
        session=dispatch.session,
        reader=StringIO(),
        writer=output,
    )
    with pytest.raises(expected_exception=PermissionError):
        stream.send(
            dispatch=dispatch,
            mailbox=mailbox,
            adapter=enrollment.adapter,
        )
    _expect(condition=output.getvalue() == "")


def test_claim_atomic_and_no_duplicate_emit() -> None:
    """Confirm exclusive claim and no ambiguous replay."""
    mailbox, owner, enrollment = _setup()
    _ = mailbox.submit(
        session_id=enrollment.identifier,
        sender=enrollment.sender,
        request_id="req",
        message="Only once",
    )
    _ = mailbox.decide(owner=owner, request_id="req", approve=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        one: Future[Dispatch | None] = pool.submit(
            mailbox.claim,
            session_id=enrollment.identifier,
            adapter=enrollment.adapter,
        )
        two: Future[Dispatch | None] = pool.submit(
            mailbox.claim,
            session_id=enrollment.identifier,
            adapter=enrollment.adapter,
        )
        dispatches: list[Dispatch] = [
            value
            for value in (one.result(), two.result())
            if value is not None
        ]
    _expect(condition=len(dispatches) == 1)
    dispatch: Dispatch = dispatches[0]
    output: StringIO = StringIO()
    stream: AttachedStream = AttachedStream(
        session=dispatch.session,
        reader=StringIO(),
        writer=output,
    )
    stream.send(dispatch=dispatch, mailbox=mailbox, adapter=enrollment.adapter)
    with pytest.raises(expected_exception=EOFError):
        _ = stream.read(mailbox=mailbox, adapter=enrollment.adapter)
    new_stream: AttachedStream = AttachedStream(
        session=dispatch.session,
        reader=StringIO(),
        writer=StringIO(),
    )
    with pytest.raises(
        expected_exception=ValueError,
        match="Delivery already attempted",
    ):
        new_stream.send(
            dispatch=dispatch,
            mailbox=mailbox,
            adapter=enrollment.adapter,
        )


def test_bounded_and_resume_spec() -> None:
    """Reject invalid frames and verify fixed resume specification."""
    mailbox, _, enrollment = _setup()
    with pytest.raises(
        expected_exception=ValueError,
        match="Invalid bounded text",
    ):
        _ = mailbox.submit(
            session_id=enrollment.identifier,
            sender=enrollment.sender,
            request_id="req",
            message="é" * 9000,
        )
    with pytest.raises(
        expected_exception=ValueError,
        match="Incomplete or oversized frame",
    ):
        _ = parse(line="{}")
    with pytest.raises(expected_exception=TypeError):
        _ = parse(
            line="""\
[]
""",
        )
    with pytest.raises(
        expected_exception=ValueError,
        match="Incomplete or oversized frame",
    ):
        _ = parse(
            line="{}"
            + " " * 65536
            + """\

""",
        )
    with pytest.raises(
        expected_exception=ValueError,
        match="Invalid opaque identifier",
    ):
        _ = claude_arguments(native_id="../../other")
    argv: tuple[str, ...] = claude_arguments(native_id="fixture-session")
    _expect(
        condition=argv[:4]
        == ("claude", "--print", "--resume", "fixture-session"),
    )
    _expect(condition=argv[-2:] == ("--permission-mode", "default"))
    _expect(condition=enrollment.sender not in repr(enrollment))


def test_codex_resume_spec() -> None:
    """Resume frame refers only to the enrolled thread and request ID."""
    _expect(
        condition=parse(
            line=codex_resume_frame(
                native_id="fixture-session",
                request_id="resume-1",
            ),
        )
        == {
            "id": "resume-1",
            "method": "thread/resume",
            "params": {"threadId": "fixture-session"},
        },
    )
    with pytest.raises(
        expected_exception=ValueError,
        match="Invalid opaque identifier",
    ):
        _ = codex_resume_frame(native_id="../../other", request_id="resume-1")


def test_failed_transport_never_replayed() -> None:
    """Record a failed native provider start without replay."""
    mailbox, owner, enrollment = _setup(provider=Provider.CODEX)
    dispatch: Dispatch = _claim(
        mailbox=mailbox,
        owner=owner,
        enrollment=enrollment,
    )
    stream: AttachedStream = AttachedStream(
        session=dispatch.session,
        reader=_wire({"id": "request-1", "error": {"message": "private"}}),
        writer=StringIO(),
    )
    stream.send(dispatch=dispatch, mailbox=mailbox, adapter=enrollment.adapter)
    event: Event = stream.read(mailbox=mailbox, adapter=enrollment.adapter)
    _expect(
        condition=event.kind == EventKind.FAILED
        and "private" not in event.text,
    )
    _expect(
        condition=mailbox.report(
            session_id=enrollment.identifier,
            adapter=enrollment.adapter,
            request_id="request-1",
            state=State.FAILED,
            text=event.text,
        ).state
        == State.FAILED,
    )


def test_revoke_after_dispatch_denies_native_response() -> None:
    """Block native result retrieval after revocation."""
    mailbox, owner, enrollment = _setup()
    dispatch: Dispatch = _claim(
        mailbox=mailbox,
        owner=owner,
        enrollment=enrollment,
    )
    wire: StringIO = _wire(
        {
            "type": "assistant",
            "session_id": "fixture-session",
            "message": {
                "role": "assistant",
                "content": [{"type": "text", "text": "not revealed"}],
            },
        },
    )
    stream: AttachedStream = AttachedStream(
        session=dispatch.session,
        reader=wire,
        writer=StringIO(),
    )
    stream.send(dispatch=dispatch, mailbox=mailbox, adapter=enrollment.adapter)
    mailbox.revoke(owner=owner, session_id=enrollment.identifier)
    with pytest.raises(expected_exception=PermissionError):
        _ = stream.read(mailbox=mailbox, adapter=enrollment.adapter)
    _expect(condition=wire.tell() == 0)


def test_all_invalid_state_controls() -> None:
    """Verify explicit decisions and state transition controls."""
    with pytest.raises(
        expected_exception=ValueError,
        match="Owner capability must be high entropy",
    ):
        _ = Mailbox(owner="short")
    mailbox, owner, enrollment = _setup()
    with pytest.raises(expected_exception=TypeError):
        _ = mailbox.enroll(owner=owner, provider="claude", native_id="other")
    with pytest.raises(
        expected_exception=ValueError,
        match="Enrollment exists or capacity exhausted",
    ):
        _ = mailbox.enroll(
            owner=owner,
            provider=Provider.CLAUDE,
            native_id="fixture-session",
        )
    _expect(
        condition=mailbox.sessions(owner=owner)[0].identifier
        == enrollment.identifier,
    )
    receipt: Receipt = mailbox.submit(
        session_id=enrollment.identifier,
        sender=enrollment.sender,
        request_id="req",
        message="Only local",
    )
    with pytest.raises(expected_exception=TypeError):
        _ = mailbox.decide(owner=owner, request_id="req", approve="true")
    _expect(
        condition=mailbox.decide(owner=owner, request_id="req", approve=True)
        == mailbox.decide(owner=owner, request_id="req", approve=True),
    )
    with pytest.raises(
        expected_exception=ValueError,
        match="Decision already consumed or made",
    ):
        _ = mailbox.decide(owner=owner, request_id="req", approve=False)
    with pytest.raises(
        expected_exception=ValueError,
        match="Receipt is not active",
    ):
        _ = mailbox.report(
            session_id=enrollment.identifier,
            adapter=enrollment.adapter,
            request_id="req",
            state=State.FINISHED,
            text="forged",
        )
    with pytest.raises(
        expected_exception=ValueError,
        match="Invalid report state",
    ):
        _ = mailbox.report(
            session_id=enrollment.identifier,
            adapter=enrollment.adapter,
            request_id="req",
            state=State.QUEUED,
            text="invalid",
        )
    mailbox.revoke(owner=owner, session_id=enrollment.identifier)
    with pytest.raises(expected_exception=PermissionError):
        _ = mailbox.decide(owner=owner, request_id="req", approve=True)
    _expect(condition=mailbox.review(owner=owner) == ())
    _expect(condition=receipt.state == State.APPROVAL)


def test_malformed_stream_fail_closed() -> None:
    """Retire malformed native provider input."""
    mailbox, owner, enrollment = _setup()
    dispatch: Dispatch = _claim(
        mailbox=mailbox,
        owner=owner,
        enrollment=enrollment,
    )
    stream: AttachedStream = AttachedStream(
        session=dispatch.session,
        reader=StringIO(
            initial_value="""\
[]
""",
        ),
        writer=StringIO(),
    )
    stream.send(dispatch=dispatch, mailbox=mailbox, adapter=enrollment.adapter)
    with pytest.raises(expected_exception=TypeError):
        _ = stream.read(mailbox=mailbox, adapter=enrollment.adapter)
    with pytest.raises(
        expected_exception=ValueError,
        match="No active provider turn",
    ):
        _ = stream.read(mailbox=mailbox, adapter=enrollment.adapter)
