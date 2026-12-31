# Copyright (c) 2026
"""Private durable mailbox tests with synthetic local state and streams."""

from datetime import UTC, datetime, timedelta
from io import StringIO
from json import dumps
from multiprocessing import get_context
from pathlib import Path
from secrets import token_urlsafe
from stat import S_IMODE
from typing import TYPE_CHECKING

import pytest

from tools.agentbridge import (
    Dispatch,
    Enrollment,
    Provider,
    Receipt,
    RoutineAction,
    RoutineGrant,
    RoutinePolicy,
    State,
)
from tools.agentbridge.store import PersistentMailbox, StoreLimits
from tools.agentbridge.transport import AttachedStream, Event, EventKind

if TYPE_CHECKING:
    from multiprocessing.process import BaseProcess


def _expect(*, condition: bool) -> None:
    """Keep test failure explicit even in optimized Python.

    Args:
        condition: Required fixture condition.

    Raises:
        AssertionError: If a required synthetic condition fails.

    """
    if not condition:
        msg: str = "Durable mailbox assertion failed"
        raise AssertionError(msg)


def _setup(*, tmp_path: Path) -> tuple[PersistentMailbox, str, Enrollment]:
    """Create a fresh private mailbox and synthetic enrollment.

    Args:
        tmp_path: Pytest's private temporary fixture location.

    Returns:
        Mailbox, owner capability and scoped enrollment.

    """
    owner: str = token_urlsafe(nbytes=32)
    store: PersistentMailbox = PersistentMailbox.create(
        directory=tmp_path / "mailbox",
        owner=owner,
    )
    enrollment: Enrollment = store.enroll(
        owner=owner,
        provider=Provider.CLAUDE,
        native_id="fixture-session",
    )
    return store, owner, enrollment


def _claim(
    *,
    store: PersistentMailbox,
    owner: str,
    enrollment: Enrollment,
) -> Dispatch:
    """Persist an approved synthetic claim across independent operations.

    Args:
        store: Durable synthetic mailbox.
        owner: Synthetic owner capability.
        enrollment: Synthetic native enrollment.

    Returns:
        Claimed dispatch.

    Raises:
        AssertionError: If no claim was returned.

    """
    _ = store.submit(
        session_id=enrollment.identifier,
        sender=enrollment.sender,
        request_id="request-1",
        message="Fixture only",
    )
    _ = store.decide(owner=owner, request_id="request-1", approve=True)
    dispatch: Dispatch | None = store.claim(
        session_id=enrollment.identifier,
        adapter=enrollment.adapter,
    )
    if dispatch is None:
        msg: str = "Expected durable claim"
        raise AssertionError(msg)
    return dispatch


def test_durable_exchange_and_reopen(tmp_path: Path) -> None:
    """Persist recipient and receipt, then complete from a distinct instance.

    Args:
        tmp_path: Pytest's isolated private temporary location.

    """
    store, owner, enrollment = _setup(tmp_path=tmp_path)
    dispatch: Dispatch = _claim(
        store=store,
        owner=owner,
        enrollment=enrollment,
    )
    reopened: PersistentMailbox = PersistentMailbox(
        directory=tmp_path / "mailbox",
    )
    _expect(
        condition=reopened.sessions(owner=owner)
        == store.sessions(owner=owner),
    )
    _expect(
        condition=reopened.claim(
            session_id=enrollment.identifier,
            adapter=enrollment.adapter,
        )
        is None,
    )
    output: StringIO = StringIO()
    stream: AttachedStream = AttachedStream(
        session=dispatch.session,
        reader=StringIO(
            initial_value=dumps(
                obj={
                    "type": "result",
                    "session_id": "fixture-session",
                    "subtype": "success",
                    "is_error": False,
                    "result": "Fixture complete",
                },
            )
            + """\

""",
        ),
        writer=output,
    )
    stream.send(
        dispatch=dispatch,
        mailbox=reopened,
        adapter=enrollment.adapter,
    )
    event: Event = stream.read(mailbox=reopened, adapter=enrollment.adapter)
    _expect(condition=event.kind == EventKind.FINISHED)
    receipt: Receipt = reopened.report(
        session_id=enrollment.identifier,
        adapter=enrollment.adapter,
        request_id="request-1",
        state=State.FINISHED,
        text=event.text,
    )
    _expect(
        condition=store.read(
            session_id=enrollment.identifier,
            sender=enrollment.sender,
            request_id="request-1",
        )
        == receipt,
    )
    _expect(condition=reopened.history(owner=owner) == (receipt,))
    raw: str = (tmp_path / "mailbox" / "mailbox.json").read_text(
        encoding="utf-8",
    )
    _expect(
        condition=all(
            secret not in raw
            for secret in (owner, enrollment.sender, enrollment.adapter)
        ),
    )
    _expect(
        condition=S_IMODE((tmp_path / "mailbox").stat().st_mode)
        == StoreLimits.directory_mode,
    )
    _expect(
        condition=S_IMODE(
            (tmp_path / "mailbox" / "mailbox.json").stat().st_mode,
        )
        == StoreLimits.file_mode,
    )
    with pytest.raises(
        expected_exception=FileExistsError,
        match="Mailbox already initialized",
    ):
        _ = PersistentMailbox.create(
            directory=tmp_path / "mailbox",
            owner=owner,
        )


def test_attempt_survives_write_failure(tmp_path: Path) -> None:
    """Reject automatic resend after an ambiguous native write or host restart.

    Args:
        tmp_path: Pytest's isolated private temporary location.

    """
    store, owner, enrollment = _setup(tmp_path=tmp_path)
    dispatch: Dispatch = _claim(
        store=store,
        owner=owner,
        enrollment=enrollment,
    )

    def fail() -> None:
        """Simulate a transport that may already have written bytes.

        Raises:
            OSError: If the synthetic or native stream write fails.

        """
        msg: str = "Synthetic native failure"
        raise OSError(msg)

    with pytest.raises(
        expected_exception=OSError,
        match="Synthetic native failure",
    ):
        store.emit(dispatch=dispatch, adapter=enrollment.adapter, write=fail)
    reopened: PersistentMailbox = PersistentMailbox(
        directory=tmp_path / "mailbox",
    )
    with pytest.raises(
        expected_exception=ValueError,
        match="Delivery already attempted",
    ):
        reopened.emit(
            dispatch=dispatch,
            adapter=enrollment.adapter,
            write=fail,
        )
    _expect(
        condition=reopened.claim(
            session_id=enrollment.identifier,
            adapter=enrollment.adapter,
        )
        is None,
    )
    reopened.revoke(owner=owner, session_id=enrollment.identifier)
    _expect(condition=store.history(owner=owner)[0].state == State.UNCERTAIN)
    with pytest.raises(
        expected_exception=PermissionError,
        match="Scoped enrollment required",
    ):
        reopened.verify_active(dispatch=dispatch, adapter=enrollment.adapter)


def test_refuse_permissions_and_corruption(tmp_path: Path) -> None:
    """Refuse broad permissions, symlinks and malformed state.

    Args:
        tmp_path: Pytest's isolated private temporary location.

    """
    store, owner, _ = _setup(tmp_path=tmp_path)
    state: Path = tmp_path / "mailbox" / "mailbox.json"
    state.chmod(mode=0o644)
    with pytest.raises(
        expected_exception=PermissionError,
        match="Mailbox storage must be private",
    ):
        _ = store.sessions(owner=owner)
    state.chmod(mode=0o600)
    _ = state.write_text(data='{"schema":999}', encoding="utf-8")
    with pytest.raises(
        expected_exception=ValueError,
        match="Unsupported mailbox schema",
    ):
        _ = store.sessions(owner=owner)
    alias: Path = tmp_path / "alias"
    alias.symlink_to(target=tmp_path / "mailbox", target_is_directory=True)
    with pytest.raises(
        expected_exception=OSError,
        match=r"Not a directory|Too many levels of symbolic links",
    ):
        _ = PersistentMailbox(directory=alias).sessions(owner=owner)


def _child_submit(*, directory: str, identifier: str, sender: str) -> None:
    """Submit an inert fixture from another local process.

    Args:
        directory: Synthetic private directory.
        identifier: Synthetic enrollment identity.
        sender: Synthetic sender capability.

    """
    _ = PersistentMailbox(directory=Path(directory)).submit(
        session_id=identifier,
        sender=sender,
        request_id="child-1",
        message="Fixture process",
    )


def test_independent_process_submission(tmp_path: Path) -> None:
    """Prove true separate-process mailbox submission without provider access.

    Args:
        tmp_path: Pytest's isolated private temporary location.

    """
    store, owner, enrollment = _setup(tmp_path=tmp_path)
    child: BaseProcess = get_context(method="spawn").Process(
        target=_child_submit,
        kwargs={
            "directory": str(object=tmp_path / "mailbox"),
            "identifier": enrollment.identifier,
            "sender": enrollment.sender,
        },
    )
    child.start()
    try:
        child.join(timeout=5)
        _expect(condition=child.exitcode == 0)
        _expect(
            condition=store.review(owner=owner)[0].message
            == "Fixture process",
        )
    finally:
        if child.is_alive():
            child.terminate()
            child.join(timeout=5)
        child.close()


def test_finite_routine(*, tmp_path: Path) -> None:
    """Persist a single fixed message without allowing arbitrary text.

    Args:
        tmp_path: Isolated temporary fixture directory.

    """
    store, owner, session = _setup(tmp_path=tmp_path)
    policy: RoutinePolicy = RoutinePolicy(
        source_principal="fixture-source",
        action=RoutineAction.STATUS,
        count=1,
        expires_at=datetime.now(tz=UTC) + timedelta(seconds=30),
    )
    grant: RoutineGrant = store.grant_routine(
        owner=owner,
        session_id=session.identifier,
        policy=policy,
    )
    other: PersistentMailbox = PersistentMailbox(
        directory=tmp_path / "mailbox",
    )
    receipt: Receipt = other.submit_routine(
        session_id=session.identifier,
        sender=session.sender,
        grant_id=grant.identifier,
        request_id="routine-1",
    )
    _expect(condition=receipt.state == State.QUEUED)
    _expect(condition=receipt.message == RoutineAction.STATUS.value)
    _expect(
        condition=other.submit_routine(
            session_id=session.identifier,
            sender=session.sender,
            grant_id=grant.identifier,
            request_id="routine-1",
        )
        == receipt,
    )
    _expect(condition=other.routines(owner=owner)[0].remaining == 0)
    with pytest.raises(expected_exception=PermissionError, match="exhausted"):
        _ = other.submit_routine(
            session_id=session.identifier,
            sender=session.sender,
            grant_id=grant.identifier,
            request_id="routine-2",
        )
    manual: Receipt = other.submit(
        session_id=session.identifier,
        sender=session.sender,
        request_id="manual",
        message="Not a fixed routine",
    )
    _expect(condition=manual.state == State.APPROVAL)
    other.revoke_routine(owner=owner, grant_id=grant.identifier)
    _expect(condition=store.history(owner=owner)[0].state == State.REJECTED)


def test_invalid_routine(*, tmp_path: Path) -> None:
    """Refuse invalid deadlines and action categories.

    Args:
        tmp_path: Isolated temporary fixture directory.

    """
    store, owner, session = _setup(tmp_path=tmp_path)
    for count, expiry in (
        (0, datetime.now(tz=UTC) + timedelta(seconds=30)),
        (17, datetime.now(tz=UTC) + timedelta(seconds=30)),
        (1, datetime.now(tz=UTC) - timedelta(seconds=1)),
    ):
        with pytest.raises(
            expected_exception=ValueError,
            match="Invalid finite",
        ):
            _ = store.grant_routine(
                owner=owner,
                session_id=session.identifier,
                policy=RoutinePolicy(
                    source_principal="fixture-source",
                    action=RoutineAction.STATUS,
                    count=count,
                    expires_at=expiry,
                ),
            )
    with pytest.raises(
        expected_exception=TypeError,
        match="fixed routine action",
    ):
        _ = store.grant_routine(
            owner=owner,
            session_id=session.identifier,
            policy=RoutinePolicy(
                source_principal="fixture-source",
                action="custom text",
                count=1,
                expires_at=datetime.now(tz=UTC) + timedelta(seconds=30),
            ),
        )


@pytest.mark.parametrize(
    ("replacement", "error", "match"),
    [
        ("[]", TypeError, "Invalid stored object"),
        ('{"schema":999}', ValueError, "Unsupported mailbox schema"),
    ],
)
def test_invalid_root(
    tmp_path: Path,
    replacement: str,
    error: type[Exception],
    match: str,
) -> None:
    """Fail closed on malformed envelope shapes.

    Args:
        error: Expected exception class.
        match: Expected error message pattern.
        replacement: Synthetic malformed replacement value.
        tmp_path: Isolated temporary fixture directory.

    """
    store, owner, _ = _setup(tmp_path=tmp_path)
    state: Path = tmp_path / "mailbox" / "mailbox.json"
    _ = state.write_text(data=replacement, encoding="utf-8")
    with pytest.raises(expected_exception=error, match=match):
        _ = store.sessions(owner=owner)


def test_wrong_routine_scope(tmp_path: Path) -> None:
    """Keep routine grants bound to one exact sender and recipient.

    Args:
        tmp_path: Isolated temporary fixture directory.

    """
    store, owner, session = _setup(tmp_path=tmp_path)
    other: Enrollment = store.enroll(
        owner=owner,
        provider=Provider.CODEX,
        native_id="fixture-other",
    )
    policy: RoutinePolicy = RoutinePolicy(
        source_principal="fixture-source",
        action=RoutineAction.BLOCKERS,
        count=2,
        expires_at=datetime.now(tz=UTC) + timedelta(seconds=30),
    )
    grant: RoutineGrant = store.grant_routine(
        owner=owner,
        session_id=session.identifier,
        policy=policy,
    )
    with pytest.raises(
        expected_exception=PermissionError,
        match="outside enrollment",
    ):
        _ = store.submit_routine(
            session_id=other.identifier,
            sender=other.sender,
            grant_id=grant.identifier,
            request_id="other",
        )
    _ = store.submit_routine(
        session_id=session.identifier,
        sender=session.sender,
        grant_id=grant.identifier,
        request_id="routine",
    )
    grant2: RoutineGrant = store.grant_routine(
        owner=owner,
        session_id=session.identifier,
        policy=policy,
    )
    with pytest.raises(
        expected_exception=ValueError,
        match="Conflicting routine",
    ):
        _ = store.submit_routine(
            session_id=session.identifier,
            sender=session.sender,
            grant_id=grant2.identifier,
            request_id="routine",
        )
    store.revoke(owner=owner, session_id=session.identifier)
    _expect(condition=not store.routines(owner=owner)[0].active)
    with pytest.raises(expected_exception=PermissionError, match="not active"):
        _ = store.grant_routine(
            owner=owner,
            session_id=session.identifier,
            policy=policy,
        )


@pytest.mark.parametrize(
    ("original", "replacement", "error", "match"),
    [
        ('"active":true', '"active":0', TypeError, "Invalid active flag"),
        (
            '"sessions":[',
            '"sessions":null,"ignored":[',
            ValueError,
            "Unsupported mailbox schema",
        ),
        ('"emitted":[]', '"emitted":{}', TypeError, "Invalid stored array"),
        (
            '"emitted":[]',
            '"emitted":["missing"]',
            ValueError,
            "Inconsistent stored delivery state",
        ),
    ],
)
def test_corrupt_storage_fields(
    tmp_path: Path,
    original: str,
    replacement: str,
    error: type[Exception],
    match: str,
) -> None:
    """Reject invalid or inconsistent private storage records.

    Args:
        error: Expected exception class.
        match: Expected error message pattern.
        original: Original fixture field text.
        replacement: Synthetic malformed replacement value.
        tmp_path: Isolated temporary fixture directory.

    """
    store, owner, _ = _setup(tmp_path=tmp_path)
    path: Path = tmp_path / "mailbox" / "mailbox.json"
    raw: str = path.read_text(encoding="utf-8")
    _expect(condition=original in raw)
    _ = path.write_text(
        data=raw.replace(original, replacement, count=1),
        encoding="utf-8",
    )
    with pytest.raises(expected_exception=error, match=match):
        _ = store.sessions(owner=owner)
