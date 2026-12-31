# Copyright (c) 2026
"""Owner-mediated relay acceptance; independent offline CLI clients."""

from dataclasses import dataclass
from io import StringIO
from json import dumps
from multiprocessing import get_context
from pathlib import Path
from secrets import token_urlsafe
from typing import TYPE_CHECKING

import pytest

from tools.agentbridge import (
    Enrollment,
    Provider,
    Receipt,
    Session,
    State,
    cli,
)
from tools.agentbridge.relay import Constants, NativeBinding, Relay
from tools.agentbridge.store import PersistentMailbox
from tools.agentbridge.transport import JSON, parse

if TYPE_CHECKING:
    from multiprocessing.process import BaseProcess


@dataclass(frozen=True, slots=True)
class ClientCall:
    """Synthetic child CLI invocation.

    Attributes:
        command: Single fixed local CLI operation.
        data: Synthetic request fields.
        output: Private fixture result location.
        path: Private fixture mailbox directory.

    """

    path: Path
    command: str
    data: dict[str, str]
    output: Path


def _check(*, condition: bool) -> None:
    """Raise an explicit fixture failure.

    Args:
        condition: Required fixture condition.

    Raises:
        AssertionError: If a required synthetic condition fails.

    """
    if not condition:
        msg: str = "Relay fixture assertion failed"
        raise AssertionError(msg)


def _client(*, call: ClientCall) -> None:
    """Run the same CLI interface in a distinct local interpreter.

    Args:
        call: Synthetic local CLI invocation.

    Raises:
        SystemExit: If the independent synthetic client returns a failure.

    """
    with call.output.open(mode="w", encoding="utf-8") as output:
        status: int = cli.run(
            directory=call.path,
            command=call.command,
            source=StringIO(initial_value=dumps(obj=call.data)),
            output=output,
        )
    if status:
        raise SystemExit(status)


def _invoke(*, call: ClientCall) -> str:
    """Run an independent synthetic client and return its scoped result.

    Args:
        call: Synthetic local CLI invocation.

    Returns:
        Scoped CLI result text.

    """
    child: BaseProcess = get_context(method="spawn").Process(
        target=_client,
        kwargs={"call": call},
    )
    child.start()
    child.join(timeout=5)
    if child.is_alive():
        child.terminate()
        child.join(timeout=2)
    _check(condition=child.exitcode == 0)
    return call.output.read_text(encoding="utf-8")


def _wire(*frames: dict[str, JSON]) -> StringIO:
    """Serialize inert protocol fixture frames.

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


def _enroll(
    *,
    store: PersistentMailbox,
    owner: str,
    provider: Provider,
) -> tuple[Enrollment, Session]:
    """Create one exact synthetic session binding.

    Args:
        owner: Synthetic owner capability.
        provider: Synthetic provider namespace.
        store: Private durable fixture mailbox.

    Returns:
        Synthetic enrollment and matching session.

    """
    enrollment: Enrollment = store.enroll(
        owner=owner,
        provider=provider,
        native_id=provider.value + "-fixture",
    )
    session: Session = next(
        item
        for item in store.sessions(owner=owner)
        if item.identifier == enrollment.identifier
    )
    return (enrollment, session)


def _frames(*, provider: Provider) -> StringIO:
    """Provide deterministic sanitized fake native lifecycle.

    Args:
        provider: Synthetic provider namespace.

    Returns:
        Inert provider event stream.

    """
    if provider == Provider.CLAUDE:
        return _wire(
            {"type": "control_request", "request": {"private": "omit"}},
            {
                "type": "result",
                "session_id": "claude-fixture",
                "subtype": "success",
                "is_error": False,
                "result": "Fixture Claude response",
            },
        )
    return _wire(
        {"id": "request-codex", "result": {"turn": {"id": "turn-1"}}},
        {
            "method": "item/agentMessage/delta",
            "params": {
                "threadId": "codex-fixture",
                "turnId": "turn-1",
                "delta": "Fixture Codex response",
            },
        },
        {
            "method": "turn/completed",
            "params": {
                "threadId": "codex-fixture",
                "turn": {"id": "turn-1", "status": "completed"},
            },
        },
    )


@pytest.mark.parametrize("provider", [Provider.CLAUDE, Provider.CODEX])
def test_independent_cli_relay(tmp_path: Path, provider: Provider) -> None:
    """Send and read from independent clients with an owner-attached relay.

    Args:
        provider: Synthetic provider namespace.
        tmp_path: Isolated temporary fixture directory.

    """
    owner: str = token_urlsafe(nbytes=32)
    path: Path = tmp_path / "bridge"
    store: PersistentMailbox = PersistentMailbox.create(
        directory=path,
        owner=owner,
    )
    enrollment, session = _enroll(store=store, owner=owner, provider=provider)
    data: dict[str, str] = {
        "capability": enrollment.sender,
        "session": session.identifier,
        "request": "request-" + provider.value,
    }
    output: str = _invoke(
        call=ClientCall(
            path=path,
            command="send",
            data={**data, "message": "Fixture inquiry"},
            output=tmp_path / "submit.json",
        ),
    )
    _check(condition="awaiting-owner-approval" in output)
    native_output: StringIO = StringIO()
    relay: Relay = Relay(
        store=store,
        owner=owner,
        binding=NativeBinding(
            session=session,
            adapter=enrollment.adapter,
            reader=_frames(provider=provider),
            writer=native_output,
        ),
    )
    _check(condition=relay.advance(owner=owner) is None)
    _ = store.decide(owner=owner, request_id=data["request"], approve=True)
    receipt: Receipt | None = relay.advance(owner=owner)
    if provider == Provider.CLAUDE:
        _check(condition=receipt is not None and receipt.state == State.ASK)
        _check(
            condition=receipt is not None
            and "private" not in receipt.response,
        )
        receipt = relay.advance(owner=owner)
    _check(condition=receipt is not None and receipt.state == State.FINISHED)
    _check(condition=bool(parse(line=native_output.getvalue())))
    result: str = _invoke(
        call=ClientCall(
            path=path,
            command="read",
            data=data,
            output=tmp_path / "read.json",
        ),
    )
    _check(
        condition="Fixture " + provider.value.capitalize() + " response"
        in result,
    )
    _check(condition=enrollment.sender not in result)
    _check(condition=relay.advance(owner=owner) is None)


def test_relay_retirement(tmp_path: Path) -> None:
    """Refuse retired streams, invalid owners and ambiguous repeated I/O.

    Args:
        tmp_path: Isolated temporary fixture directory.

    """
    owner: str = token_urlsafe(nbytes=32)
    store: PersistentMailbox = PersistentMailbox.create(
        directory=tmp_path / "bridge",
        owner=owner,
    )
    enrollment, session = _enroll(
        store=store,
        owner=owner,
        provider=Provider.CLAUDE,
    )
    binding: NativeBinding = NativeBinding(
        session=session,
        adapter=enrollment.adapter,
        reader=StringIO(),
        writer=StringIO(),
    )
    with pytest.raises(expected_exception=PermissionError):
        _ = Relay(store=store, owner=token_urlsafe(nbytes=32), binding=binding)
    relay: Relay = Relay(store=store, owner=owner, binding=binding)
    _ = store.submit(
        session_id=session.identifier,
        sender=enrollment.sender,
        request_id="fixture",
        message="Fixture inquiry",
    )
    _ = store.decide(owner=owner, request_id="fixture", approve=True)
    with pytest.raises(expected_exception=EOFError):
        _ = relay.advance(owner=owner)
    with pytest.raises(expected_exception=ValueError, match="retired"):
        _ = relay.advance(owner=owner)
    store.revoke(owner=owner, session_id=session.identifier)
    with pytest.raises(
        expected_exception=PermissionError,
        match="active owner enrollment",
    ):
        _ = relay.advance(owner=owner)
    _check(condition=store.history(owner=owner)[0].state == State.UNCERTAIN)


def test_finite_event_batch(tmp_path: Path) -> None:
    """Do not process unbounded unrelated events in one invocation.

    Args:
        tmp_path: Isolated temporary fixture directory.

    """
    owner: str = token_urlsafe(nbytes=32)
    store: PersistentMailbox = PersistentMailbox.create(
        directory=tmp_path / "bridge",
        owner=owner,
    )
    enrolled, session = _enroll(
        store=store,
        owner=owner,
        provider=Provider.CLAUDE,
    )
    frame: dict[str, JSON] = {"type": "other"}
    reader: StringIO = _wire(*(frame for _ in range(Constants.max_events)))
    relay: Relay = Relay(
        store=store,
        owner=owner,
        binding=NativeBinding(
            session=session,
            adapter=enrolled.adapter,
            reader=reader,
            writer=StringIO(),
        ),
    )
    _ = store.submit(
        session_id=session.identifier,
        sender=enrolled.sender,
        request_id="fixture",
        message="Fixture inquiry",
    )
    _ = store.decide(owner=owner, request_id="fixture", approve=True)
    _check(condition=relay.advance(owner=owner) is None)
    _check(condition=store.history(owner=owner)[0].state == State.RUNNING)
    with pytest.raises(expected_exception=EOFError):
        _ = relay.advance(owner=owner)


def _codex_completed_fixture(
    *,
    text: JSON,
    item_id: str = "answer",
    phase: JSON = "final_answer",
) -> dict[str, JSON]:
    """Construct an inert completed assistant item.

    Args:
        text: Synthetic final answer or malformed value.
        item_id: Local fixture item identity.
        phase: Synthetic answer phase.

    Returns:
        Synthetic native item object.

    """
    return {
        "type": "agentMessage",
        "id": item_id,
        "text": text,
        "phase": phase,
    }


def _codex_frame(*, method: str, values: dict[str, JSON]) -> dict[str, JSON]:
    """Create one scoped inert Codex notification.

    Args:
        method: Native notification name.
        values: Explicit fixture parameters.

    Returns:
        Fixture event with exact native thread and turn defaults.

    """
    return {
        "method": method,
        "params": {"threadId": "codex-fixture", "turnId": "turn-1", **values},
    }


def _completed_relay(
    *,
    tmp_path: Path,
    frames: tuple[dict[str, JSON], ...],
) -> tuple[Relay, str, PersistentMailbox, Enrollment, StringIO]:
    """Create a fresh owner-approved offline relay and exact captured writer.

    Args:
        tmp_path: Private synthetic fixture root.
        frames: Inert native events, no provider connection.

    Returns:
        Relay, owner capability, store, enrollment and captured wire.

    """
    owner: str = token_urlsafe(nbytes=32)
    store: PersistentMailbox = PersistentMailbox.create(
        directory=tmp_path / "completed",
        owner=owner,
    )
    enrollment, session = _enroll(
        store=store,
        owner=owner,
        provider=Provider.CODEX,
    )
    _ = store.submit(
        session_id=session.identifier,
        sender=enrollment.sender,
        request_id="request-codex",
        message="Reply exactly BRIDGE-B-71.",
    )
    _ = store.decide(owner=owner, request_id="request-codex", approve=True)
    writer: StringIO = StringIO()
    relay: Relay = Relay(
        store=store,
        owner=owner,
        binding=NativeBinding(
            session=session,
            adapter=enrollment.adapter,
            reader=_wire(*frames),
            writer=writer,
        ),
    )
    return (relay, owner, store, enrollment, writer)


def _codex_ack(*, turn_id: str = "turn-1") -> dict[str, JSON]:
    """Create the exact matching turn start acknowledgement.

    Args:
        turn_id: Synthetic native turn identity.

    Returns:
        Inert acknowledgement.

    """
    return {"id": "request-codex", "result": {"turn": {"id": turn_id}}}


@pytest.mark.parametrize("notifications", [True, False])
def test_codex_authoritative_completion_recovers_early_delta(
    tmp_path: Path,
    *,
    notifications: bool,
) -> None:
    """Prefer the complete scoped answer over a pre-acknowledgement fragment.

    Args:
        tmp_path: Private synthetic fixture root.
        notifications: Whether the separate completion notification arrives.

    """
    completed: dict[str, JSON] = _codex_completed_fixture(text="BRIDGE-B-71")
    stale: dict[str, JSON] = _codex_completed_fixture(text="UNRELATED")
    early: dict[str, JSON] = _codex_frame(
        method="item/agentMessage/delta",
        values={"delta": "BRIDGE-"},
    )
    frames: list[dict[str, JSON]] = [
        early,
        _codex_ack(),
        _codex_frame(
            method="item/completed",
            values={"threadId": "other-thread", "item": stale},
        ),
        _codex_frame(
            method="item/completed",
            values={"turnId": "other-turn", "item": stale},
        ),
        _codex_frame(
            method="item/agentMessage/delta",
            values={"delta": "B-71"},
        ),
    ]
    if notifications:
        frames.append(
            _codex_frame(method="item/completed", values={"item": completed}),
        )
        frames.append(
            _codex_frame(method="item/completed", values={"item": completed}),
        )
    frames.append(
        _codex_frame(
            method="turn/completed",
            values={
                "turn": {
                    "id": "turn-1",
                    "status": "completed",
                    "items": [completed],
                },
            },
        ),
    )
    relay, owner, store, enrollment, writer = _completed_relay(
        tmp_path=tmp_path,
        frames=tuple(frames),
    )
    result: Receipt | None = relay.advance(owner=owner)
    _check(condition=result is not None and result.state == State.FINISHED)
    _check(condition=result is not None and result.response == "BRIDGE-B-71")
    stored: Receipt = store.read(
        session_id=enrollment.identifier,
        sender=enrollment.sender,
        request_id="request-codex",
    )
    _check(condition=stored.response == "BRIDGE-B-71")
    _check(condition="Reply exactly BRIDGE-B-71." in writer.getvalue())
    _check(condition=relay.advance(owner=owner) is None)


@pytest.mark.parametrize("complete", [True, False])
def test_codex_truncated_or_streaming_only_is_not_reconstructed(
    tmp_path: Path,
    *,
    complete: bool,
) -> None:
    """A genuine shorter answer stays shorter; streaming-only is qualified.

    Args:
        tmp_path: Private synthetic fixture root.
        complete: Whether native authoritative text is available.

    """
    items: list[JSON] = (
        [_codex_completed_fixture(text="B-71")] if complete else []
    )
    relay, owner, _, _, _ = _completed_relay(
        tmp_path=tmp_path,
        frames=(
            _codex_ack(),
            _codex_frame(
                method="item/agentMessage/delta",
                values={"delta": "B-71"},
            ),
            _codex_frame(
                method="turn/completed",
                values={
                    "turn": {
                        "id": "turn-1",
                        "status": "completed",
                        "items": items,
                    },
                },
            ),
        ),
    )
    result: Receipt | None = relay.advance(owner=owner)
    _check(condition=result is not None)
    expected: str = (
        "B-71"
        if complete
        else """\
Streaming-only; completed assistant text unavailable.
B-71"""
    )
    _check(condition=result is not None and result.response == expected)


@pytest.mark.parametrize(
    "bad_item",
    [
        _codex_completed_fixture(text="different"),
        _codex_completed_fixture(text=14, item_id="other"),
        _codex_completed_fixture(text="x" * 16385, item_id="other"),
        _codex_completed_fixture(
            text="valid",
            phase="invented",
            item_id="other",
        ),
        _codex_completed_fixture(text="valid", item_id="other"),
    ],
)
def test_codex_conflicting_or_malformed_completion_fails_closed(
    tmp_path: Path,
    bad_item: dict[str, JSON],
) -> None:
    """Refuse conflicting completions, malformed text, phase and oversize.

    Args:
        tmp_path: Private synthetic fixture root.
        bad_item: Inert adversarial native item shape.

    """
    first: dict[str, JSON] = _codex_completed_fixture(text="BRIDGE-B-71")
    relay, owner, store, enrollment, _ = _completed_relay(
        tmp_path=tmp_path,
        frames=(
            _codex_ack(),
            _codex_frame(method="item/completed", values={"item": first}),
            _codex_frame(
                method="turn/completed",
                values={
                    "turn": {
                        "id": "turn-1",
                        "status": "completed",
                        "items": [first, bad_item],
                    },
                },
            ),
        ),
    )
    with pytest.raises(expected_exception=(TypeError, ValueError)):
        _ = relay.advance(owner=owner)
    with pytest.raises(expected_exception=ValueError, match="Relay retired"):
        _ = relay.advance(owner=owner)
    current: Receipt = store.read(
        session_id=enrollment.identifier,
        sender=enrollment.sender,
        request_id="request-codex",
    )
    _check(condition=current.state != State.FINISHED)


def test_codex_conflicting_acknowledgement_refuses_turn(
    tmp_path: Path,
) -> None:
    """Do not retarget an active dispatch on a duplicate conflicting ack.

    Args:
        tmp_path: Private synthetic fixture root.

    """
    relay, owner, _, _, _ = _completed_relay(
        tmp_path=tmp_path,
        frames=(_codex_ack(), _codex_ack(turn_id="other")),
    )
    with pytest.raises(
        expected_exception=ValueError,
        match="Conflicting native turn",
    ):
        _ = relay.advance(owner=owner)


@pytest.mark.parametrize(
    ("method", "values"),
    [
        ("item/completed", {"item": None}),
        ("item/completed", {"item": {"id": "missing-type"}}),
        ("item/agentMessage/delta", {"delta": 5}),
        ("item/agentMessage/delta", {"delta": "x" * 16385}),
        (
            "turn/completed",
            {"turn": {"id": "turn-1", "status": "completed", "items": None}},
        ),
        (
            "turn/completed",
            {"turn": {"id": "turn-1", "status": "completed", "items": [0]}},
        ),
        (
            "turn/completed",
            {
                "turn": {
                    "id": "turn-1",
                    "status": "completed",
                    "items": [{"type": "reasoning"}] * 129,
                },
            },
        ),
        (
            "turn/completed",
            {
                "turn": {
                    "id": "turn-1",
                    "status": "completed",
                    "items": [
                        _codex_completed_fixture(text="x" * 9000),
                        _codex_completed_fixture(
                            text="x" * 9000,
                            item_id="other",
                        ),
                    ],
                },
            },
        ),
    ],
)
def test_codex_native_event_bounds(
    tmp_path: Path,
    method: str,
    values: dict[str, JSON],
) -> None:
    """Reject malformed or oversized correlated native observations.

    Args:
        tmp_path: Private synthetic fixture root.
        method: Native notification name.
        values: Malformed or oversized synthetic parameters.

    """
    relay, owner, _, _, _ = _completed_relay(
        tmp_path=tmp_path,
        frames=(_codex_ack(), _codex_frame(method=method, values=values)),
    )
    with pytest.raises(expected_exception=(TypeError, ValueError)):
        _ = relay.advance(owner=owner)


def test_codex_legacy_final_and_ignored_nonassistant(tmp_path: Path) -> None:
    """Prefer the terminal legacy answer over commentary or empty deltas.

    Args:
        tmp_path: Private synthetic fixture root.

    """
    old: dict[str, JSON] = _codex_completed_fixture(
        text="Old",
        phase=None,
        item_id="old",
    )
    final: dict[str, JSON] = _codex_completed_fixture(
        text="Answer",
        phase=None,
    )
    comment: dict[str, JSON] = _codex_completed_fixture(
        text="Progress",
        phase="commentary",
        item_id="comment",
    )
    relay, owner, _, _, _ = _completed_relay(
        tmp_path=tmp_path,
        frames=(
            _codex_ack(),
            _codex_ack(),
            _codex_frame(
                method="item/agentMessage/delta",
                values={"delta": ""},
            ),
            _codex_frame(method="item/completed", values={"item": old}),
            _codex_frame(
                method="turn/completed",
                values={
                    "turn": {
                        "id": "turn-1",
                        "status": "completed",
                        "items": [{"type": "reasoning"}, old, final, comment],
                    },
                },
            ),
        ),
    )
    result: Receipt | None = relay.advance(owner=owner)
    _check(condition=result is not None and result.response == "Answer")


def test_codex_ack_error_conflict(tmp_path: Path) -> None:
    """Reject a turn-start error contradicting an accepted acknowledgement.

    Args:
        tmp_path: Private synthetic fixture root.

    """
    relay, owner, _, _, _ = _completed_relay(
        tmp_path=tmp_path,
        frames=(
            _codex_ack(),
            {"id": "request-codex", "error": {"message": "Rejected"}},
        ),
    )
    with pytest.raises(expected_exception=ValueError, match="Conflicting"):
        _ = relay.advance(owner=owner)


@pytest.mark.parametrize("second_delta", ["", "x" * 16384])
def test_codex_streaming_receipt_budget(
    tmp_path: Path,
    second_delta: str,
) -> None:
    """Keep both accumulated and qualified streaming receipts bounded.

    Args:
        tmp_path: Private synthetic fixture root.
        second_delta: Additional synthetic text within a frame budget.

    """
    relay, owner, _, _, _ = _completed_relay(
        tmp_path=tmp_path,
        frames=(
            _codex_ack(),
            _codex_frame(
                method="item/agentMessage/delta",
                values={"delta": "x" * 16384},
            ),
            _codex_frame(
                method="item/agentMessage/delta",
                values={"delta": second_delta},
            ),
            _codex_frame(
                method="turn/completed",
                values={"turn": {"id": "turn-1", "status": "completed"}},
            ),
        ),
    )
    with pytest.raises(expected_exception=ValueError, match="budget"):
        _ = relay.advance(owner=owner)
