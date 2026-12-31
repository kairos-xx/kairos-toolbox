# Copyright (c) 2026
"""Private local state; lock and commit attempts before native emission."""

from collections.abc import Callable, Generator
from contextlib import contextmanager, suppress
from datetime import datetime
from fcntl import LOCK_EX, LOCK_NB, flock
from json import dumps, loads
from os import (
    O_CLOEXEC,
    O_CREAT,
    O_DIRECTORY,
    O_EXCL,
    O_NOFOLLOW,
    O_NONBLOCK,
    O_RDONLY,
    O_RDWR,
    O_WRONLY,
    close,
    fdopen,
    fstat,
    fsync,
    getuid,
    replace,
    stat_result,
    unlink,
)
from os import (
    open as open_descriptor,
)
from pathlib import Path
from stat import S_IMODE, S_ISDIR, S_ISREG
from time import monotonic, sleep
from typing import Final, cast, final
from uuid import uuid4

from tools.agentbridge.mailbox import (
    Dispatch,
    Enrollment,
    HostState,
    Limits,
    Mailbox,
    Provider,
    Receipt,
    RoutineAction,
    RoutineGrant,
    RoutinePolicy,
    Session,
    State,
    checked_id,
    checked_text,
)

type JSON = bool | int | float | str | list[JSON] | dict[str, JSON] | None


class StoreLimits:
    """Storage envelope constraints independent of provider operations.

    Attributes:
        bytes: Maximum serialized state size.
        digest_size: Required SHA-256 digest width.
        directory_mode: Required private directory permissions.
        file_mode: Required private file permissions.
        lock_name: Private process lock filename.
        lock_seconds: Maximum time to acquire the lock.
        safe_flags: Descriptor flags restricting filesystem access.
        schema: Exact persisted state schema version.
        state_name: Private state filename.
        tick_seconds: Wait interval during lock acquisition.

    """

    schema: Final[int] = 2
    bytes: Final[int] = 128 * 1024 * 1024
    lock_seconds: Final[float] = 2.0
    tick_seconds: Final[float] = 0.02
    directory_mode: Final[int] = 0o700
    file_mode: Final[int] = 0o600
    digest_size: Final[int] = 32
    state_name: Final[str] = "mailbox.json"
    lock_name: Final[str] = "mailbox.lock"
    safe_flags: Final[int] = O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK


def _mapping(*, value: JSON) -> dict[str, JSON]:
    """Require a parsed JSON object.

    Args:
        value: Parsed value.

    Returns:
        Mapping.

    Raises:
        TypeError: If stored shape is not an object.

    """
    if not isinstance(value, dict):
        msg: str = "Invalid stored object"
        raise TypeError(msg)
    return value


def _array(*, value: JSON) -> list[JSON]:
    """Require a parsed array.

    Args:
        value: Parsed value.

    Returns:
        Array.

    Raises:
        TypeError: If stored shape is not an array.

    """
    if not isinstance(value, list):
        msg: str = "Invalid stored array"
        raise TypeError(msg)
    return value


def _text(*, value: JSON) -> str:
    """Require exact stored text.

    Args:
        value: Parsed value.

    Returns:
        Original string.

    Raises:
        TypeError: If value is not a string.

    """
    if not isinstance(value, str):
        msg: str = "Invalid stored string"
        raise TypeError(msg)
    return value


def _hash(*, value: JSON) -> bytes:
    """Require one exact SHA-256 digest.

    Args:
        value: Stored hexadecimal digest.

    Returns:
        Digest bytes.

    Raises:
        ValueError: If digest is malformed.

    """
    result: bytes = bytes.fromhex(_text(value=value))
    if len(result) != StoreLimits.digest_size:
        msg: str = "Invalid capability digest"
        raise ValueError(msg)
    return result


def _session(*, row: dict[str, JSON]) -> Session:
    """Decode one stable enrollment without granting new authority.

    Args:
        row: Session record.

    Returns:
        Validated session metadata.

    Raises:
        TypeError: If active flag is not boolean.

    """
    active: JSON = row.get("active")
    if not isinstance(active, bool):
        msg: str = "Invalid active flag"
        raise TypeError(msg)
    return Session(
        identifier=checked_id(identifier=_text(value=row.get("id"))),
        provider=Provider(_text(value=row.get("provider"))),
        native_id=checked_id(identifier=_text(value=row.get("native_id"))),
        active=active,
    )


def _receipt(*, row: dict[str, JSON]) -> Receipt:
    """Decode one exact historical receipt.

    Args:
        row: Persisted receipt record.

    Returns:
        Validated receipt.

    Raises:
        ValueError: If timestamp is naive or text invalid.

    """
    stamp: datetime = datetime.fromisoformat(_text(value=row.get("at")))
    if stamp.utcoffset() is None:
        msg: str = "Naive receipt timestamp"
        raise ValueError(msg)
    response: str = _text(value=row.get("response"))
    if response:
        _ = checked_text(text=response)
    return Receipt(
        request_id=checked_id(identifier=_text(value=row.get("id"))),
        session_id=checked_id(identifier=_text(value=row.get("session"))),
        message=checked_text(text=_text(value=row.get("message"))),
        state=State(_text(value=row.get("state"))),
        updated_at=stamp,
        response=response,
    )


def _routine(*, row: dict[str, JSON]) -> RoutineGrant:
    """Restore one finite owner-authorized fixed routine grant.

    Args:
        row: Private stored grant record.

    Returns:
        Validated grant snapshot.

    Raises:
        ValueError: If stored scope, count or date is invalid.

    """
    stamp: datetime = datetime.fromisoformat(_text(value=row.get("expires")))
    count: JSON = row.get("remaining")
    active: JSON = row.get("active")
    if (
        stamp.utcoffset() is None
        or not isinstance(count, int)
        or isinstance(count, bool)
        or not 0 <= count <= Limits.routine_count
        or not isinstance(active, bool)
    ):
        msg: str = "Invalid stored routine grant"
        raise ValueError(msg)
    return RoutineGrant(
        identifier=checked_id(identifier=_text(value=row.get("id"))),
        session_id=checked_id(identifier=_text(value=row.get("session"))),
        source_principal=checked_id(
            identifier=_text(value=row.get("principal")),
        ),
        action=RoutineAction(_text(value=row.get("action"))),
        expires_at=stamp,
        remaining=count,
        active=active,
    )


def _routine_state(
    *,
    root: dict[str, JSON],
    sessions: dict[str, tuple[bytes, bytes]],
    receipts: tuple[Receipt, ...],
) -> tuple[tuple[RoutineGrant, ...], dict[str, str]]:
    """Validate durable grant identities and exact routine receipt bindings.

    Args:
        root: Parsed private state.
        sessions: Known enrollment grants.
        receipts: Known message receipts.

    Returns:
        Validated routine grants and receipt associations.

    Raises:
        ValueError: If references, scope or fixed text do not match.

    """
    routines: tuple[RoutineGrant, ...] = tuple(
        _routine(row=_mapping(value=row))
        for row in _array(value=root.get("routines"))
    )
    by_id: dict[str, RoutineGrant] = {
        grant.identifier: grant for grant in routines
    }
    associations: dict[str, str] = {
        checked_id(identifier=key): checked_id(identifier=_text(value=value))
        for key, value in _mapping(value=root.get("routine_requests")).items()
    }
    known: dict[str, Receipt] = {
        receipt.request_id: receipt for receipt in receipts
    }
    if (
        len(routines) != len(by_id)
        or len(routines) > Limits.routine_grants
        or any(grant.session_id not in sessions for grant in routines)
    ):
        msg: str = "Invalid stored routine scope"
        raise ValueError(msg)
    for key, grant_id in associations.items():
        grant: RoutineGrant | None = by_id.get(grant_id)
        receipt: Receipt | None = known.get(key)
        if (
            grant is None
            or receipt is None
            or grant.session_id != receipt.session_id
            or grant.action.value != receipt.message
            or receipt.state == State.APPROVAL
        ):
            msg = "Stored routine receipt mismatch"
            raise ValueError(msg)
    return routines, associations


def _serialize(*, state: HostState) -> bytes:
    """Serialize host-only immutable state with no capability plaintext.

    Args:
        state: Trusted host snapshot.

    Returns:
        Exact UTF-8 snapshot bytes.

    Raises:
        ValueError: If storage budget exceeded.

    """
    content: bytes = dumps(
        obj={
            "schema": StoreLimits.schema,
            "owner": state.owner_hash.hex(),
            "sessions": [
                {
                    "id": session.identifier,
                    "provider": session.provider,
                    "native_id": session.native_id,
                    "active": session.active,
                    "sender": state.grants[session.identifier][0].hex(),
                    "adapter": state.grants[session.identifier][1].hex(),
                }
                for session in state.sessions
            ],
            "receipts": [
                {
                    "id": receipt.request_id,
                    "session": receipt.session_id,
                    "message": receipt.message,
                    "state": receipt.state,
                    "at": receipt.updated_at.isoformat(),
                    "response": receipt.response,
                }
                for receipt in state.receipts
            ],
            "emitted": sorted(state.emitted),
            "routines": [
                {
                    "id": grant.identifier,
                    "session": grant.session_id,
                    "principal": grant.source_principal,
                    "action": grant.action,
                    "expires": grant.expires_at.isoformat(),
                    "remaining": grant.remaining,
                    "active": grant.active,
                }
                for grant in state.routines
            ],
            "routine_requests": state.routine_requests,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode(encoding="utf-8")
    if len(content) > StoreLimits.bytes:
        msg: str = "Mailbox storage budget exceeded"
        raise ValueError(msg)
    return content


def _deserialize(*, raw: bytes) -> HostState:
    """Validate complete stored state and immutable receipt relationships.

    Args:
        raw: Private snapshot bytes.

    Returns:
        Validated host state.

    Raises:
        ValueError: If schema, identity, scope or status has drifted.

    """
    root: dict[str, JSON] = _mapping(value=cast(typ="JSON", val=loads(s=raw)))
    if root.get("schema") != StoreLimits.schema or set(root) != {
        "schema",
        "owner",
        "sessions",
        "receipts",
        "emitted",
        "routines",
        "routine_requests",
    }:
        msg: str = "Unsupported mailbox schema"
        raise ValueError(msg)
    session_rows: list[dict[str, JSON]] = [
        _mapping(value=row) for row in _array(value=root.get("sessions"))
    ]
    sessions: tuple[Session, ...] = tuple(
        _session(row=row) for row in session_rows
    )
    grants: dict[str, tuple[bytes, bytes]] = {
        session.identifier: (
            _hash(value=row.get("sender")),
            _hash(value=row.get("adapter")),
        )
        for session, row in zip(sessions, session_rows, strict=True)
    }
    receipts: tuple[Receipt, ...] = tuple(
        _receipt(row=_mapping(value=row))
        for row in _array(value=root.get("receipts"))
    )
    emitted_rows: list[JSON] = _array(value=root.get("emitted"))
    emitted: frozenset[str] = frozenset(
        checked_id(identifier=_text(value=item)) for item in emitted_rows
    )
    if (
        len(sessions) != len(grants)
        or len(sessions) > Limits.sessions
        or len(receipts) > Limits.requests
        or len(receipts) != len({receipt.request_id for receipt in receipts})
        or len(emitted) != len(emitted_rows)
    ):
        msg = "Duplicate or excessive stored identities"
        raise ValueError(msg)
    if len([session for session in sessions if session.active]) != len(
        {
            (session.provider, session.native_id)
            for session in sessions
            if session.active
        },
    ):
        msg = "Duplicate active native session"
        raise ValueError(msg)
    if (
        any(receipt.session_id not in grants for receipt in receipts)
        or not emitted.issubset(
            {
                receipt.request_id
                for receipt in receipts
                if receipt.state
                in {
                    State.RUNNING,
                    State.ASK,
                    State.FINISHED,
                    State.FAILED,
                    State.UNCERTAIN,
                }
            },
        )
        or any(
            receipt.state in {State.ASK, State.FINISHED, State.FAILED}
            and receipt.request_id not in emitted
            for receipt in receipts
        )
    ):
        msg = "Inconsistent stored delivery state"
        raise ValueError(msg)
    routines, associations = _routine_state(
        root=root,
        sessions=grants,
        receipts=receipts,
    )
    return HostState(
        owner_hash=_hash(value=root.get("owner")),
        sessions=sessions,
        grants=grants,
        receipts=receipts,
        emitted=emitted,
        routines=routines,
        routine_requests=associations,
    )


def _check_descriptor(*, descriptor: int, directory: bool) -> None:
    """Refuse non-private or non-user-owned directories and regular files.

    Args:
        descriptor: Already opened descriptor with no-follow semantics.
        directory: Whether directory metadata is expected.

    Raises:
        PermissionError: If ownership, kind, permissions or links mismatch.

    """
    info: stat_result = fstat(fd=descriptor)
    expected: int = (
        StoreLimits.directory_mode if directory else StoreLimits.file_mode
    )
    good_kind: bool = (
        S_ISDIR(info.st_mode)
        if directory
        else S_ISREG(info.st_mode) and info.st_nlink == 1
    )
    if (
        info.st_uid != getuid()
        or S_IMODE(info.st_mode) != expected
        or not good_kind
    ):
        msg: str = "Mailbox storage must be private and owner-controlled"
        raise PermissionError(msg)


@final
class PersistentMailbox:
    """Cross-process private mailbox for trusted POSIX hosts.

    No remote endpoint or provider execution. Each operation restores the
    exact stored state under an exclusive bounded lock; state is atomically
    committed before native transmission and remains consumed after failure.
    Same-UID filesystem ownership is the trust boundary, not a sandbox.
    """

    def __init__(self, *, directory: Path) -> None:
        """Attach to an explicit private directory, not a discovery path.

        Args:
            directory: Owner-selected dedicated existing path.

        """
        self._directory: Path = directory

    @classmethod
    def create(cls, *, directory: Path, owner: str) -> "PersistentMailbox":
        """Create a private mailbox; never overwrite existing state.

        Args:
            directory: Owner-selected dedicated location; new or private.
            owner: High-entropy owner capability retained outside the store.

        Returns:
            Created durable mailbox.

        Raises:
            FileExistsError: If a mailbox already exists.

        """
        directory.mkdir(mode=StoreLimits.directory_mode, exist_ok=True)
        store: PersistentMailbox = cls(directory=directory)
        with store._locked() as descriptor:
            try:
                existing: int = open_descriptor(
                    path=StoreLimits.state_name,
                    flags=O_RDONLY | StoreLimits.safe_flags,
                    dir_fd=descriptor,
                )
            except FileNotFoundError:
                store._save(
                    descriptor=descriptor,
                    mailbox=Mailbox(owner=owner),
                )
            else:
                close(fd=existing)
                msg: str = "Mailbox already initialized"
                raise FileExistsError(msg)
        return store

    def enroll(
        self,
        *,
        owner: str,
        provider: Provider,
        native_id: str,
    ) -> Enrollment:
        """Enroll a single existing native session with owner authority.

        Args:
            owner: Owner capability.
            provider: Native provider namespace.
            native_id: Exact logical native session identifier.

        Returns:
            Enrollment and newly generated role capabilities.

        """
        return self._apply(
            operation=lambda box: box.enroll(
                owner=owner,
                provider=provider,
                native_id=native_id,
            ),
            persist=True,
        )

    def sessions(self, *, owner: str) -> tuple[Session, ...]:
        """Return only explicitly enrolled owner-visible session metadata.

        Args:
            owner: Owner capability.

        Returns:
            Existing session snapshots.

        """
        return self._apply(
            operation=lambda box: box.sessions(owner=owner),
            persist=False,
        )

    def grant_routine(
        self,
        *,
        owner: str,
        session_id: str,
        policy: RoutinePolicy,
    ) -> RoutineGrant:
        """Persist one explicit finite fixed-message grant.

        Args:
            owner: Owner capability.
            session_id: Exact single recipient enrollment.
            policy: Owner-declared role, category, count and expiry.

        Returns:
            Immutable routine grant.

        """
        return self._apply(
            operation=lambda box: box.grant_routine(
                owner=owner,
                session_id=session_id,
                policy=policy,
            ),
            persist=True,
        )

    def routines(self, *, owner: str) -> tuple[RoutineGrant, ...]:
        """Read exact owner-visible routine grant snapshots.

        Args:
            owner: Owner capability.

        Returns:
            Retained finite grants.

        """
        return self._apply(
            operation=lambda box: box.routines(owner=owner),
            persist=False,
        )

    def submit_routine(
        self,
        *,
        session_id: str,
        sender: str,
        grant_id: str,
        request_id: str,
    ) -> Receipt:
        """Consume one finite fixed-message grant admission atomically.

        Args:
            session_id: Exact recipient enrollment.
            sender: Bound sender capability.
            grant_id: Exact finite routine grant.
            request_id: Stable idempotency key.

        Returns:
            Queued receipt or identical existing receipt.

        """
        return self._apply(
            operation=lambda box: box.submit_routine(
                session_id=session_id,
                sender=sender,
                grant_id=grant_id,
                request_id=request_id,
            ),
            persist=True,
        )

    def revoke_routine(self, *, owner: str, grant_id: str) -> None:
        """Retire a finite routine grant before any later native delivery.

        Args:
            owner: Owner capability.
            grant_id: Exact finite grant.

        """
        self._apply(
            operation=lambda box: box.revoke_routine(
                owner=owner,
                grant_id=grant_id,
            ),
            persist=True,
        )

    def submit(
        self,
        *,
        session_id: str,
        sender: str,
        request_id: str,
        message: str,
    ) -> Receipt:
        """Persist a text proposal, pending exact owner review.

        Args:
            session_id: Enrollment identity.
            sender: Scoped sender capability.
            request_id: Stable idempotency key.
            message: Exact bounded text.

        Returns:
            Existing or new receipt.

        """
        return self._apply(
            operation=lambda box: box.submit(
                session_id=session_id,
                sender=sender,
                request_id=request_id,
                message=message,
            ),
            persist=True,
        )

    def review(self, *, owner: str) -> tuple[Receipt, ...]:
        """Present exact pending requests for local owner approval.

        Args:
            owner: Owner capability.

        Returns:
            Pending immutable receipts.

        """
        return self._apply(
            operation=lambda box: box.review(owner=owner),
            persist=False,
        )

    def decide(self, *, owner: str, request_id: str, approve: bool) -> Receipt:
        """Persist a human decision about exactly one reviewed request.

        Args:
            owner: Owner capability.
            request_id: Exact reviewed receipt.
            approve: True to queue, False to reject.

        Returns:
            Updated receipt.

        """
        return self._apply(
            operation=lambda box: box.decide(
                owner=owner,
                request_id=request_id,
                approve=approve,
            ),
            persist=True,
        )

    def claim(self, *, session_id: str, adapter: str) -> Dispatch | None:
        """Exclusively claim a queued request in a durable transaction.

        Args:
            session_id: Exact enrollment.
            adapter: Scoped adapter capability.

        Returns:
            Claimed dispatch or None.

        """
        return self._apply(
            operation=lambda box: box.claim(
                session_id=session_id,
                adapter=adapter,
            ),
            persist=True,
        )

    def emit(
        self,
        *,
        dispatch: Dispatch,
        adapter: str,
        write: Callable[[], None],
    ) -> None:
        """Commit one attempt before calling trusted owner-attached I/O.

        Args:
            dispatch: Exact claim and session binding.
            adapter: Scoped adapter capability.
            write: Trusted local stream callback, not a wire command.

        """
        with self._locked() as descriptor:
            mailbox: Mailbox = self._load(descriptor=descriptor)

            def persist_and_write() -> None:
                """Commit the attempted delivery before the actual write."""
                self._save(descriptor=descriptor, mailbox=mailbox)
                write()

            mailbox.emit(
                dispatch=dispatch,
                adapter=adapter,
                write=persist_and_write,
            )

    def verify_active(self, *, dispatch: Dispatch, adapter: str) -> None:
        """Revalidate scope and attempted delivery before provider disclosure.

        Args:
            dispatch: Exact active claim.
            adapter: Scoped adapter capability.

        """
        self._apply(
            operation=lambda box: box.verify_active(
                dispatch=dispatch,
                adapter=adapter,
            ),
            persist=False,
        )

    def report(
        self,
        *,
        session_id: str,
        adapter: str,
        request_id: str,
        state: State,
        text: str,
    ) -> Receipt:
        """Persist a bounded native observation, never approve native tools.

        Args:
            session_id: Exact enrollment.
            adapter: Scoped adapter capability.
            request_id: Active receipt.
            state: Allowed observation state.
            text: Bounded response or high-level status.

        Returns:
            Updated receipt.

        """
        return self._apply(
            operation=lambda box: box.report(
                session_id=session_id,
                adapter=adapter,
                request_id=request_id,
                state=state,
                text=text,
            ),
            persist=True,
        )

    def history(self, *, owner: str) -> tuple[Receipt, ...]:
        """Read retained history after explicit owner authentication.

        Args:
            owner: Local owner capability.

        Returns:
            Exact retained receipt snapshots.

        """
        return self._apply(
            operation=lambda box: box.history(owner=owner),
            persist=False,
        )

    def read(
        self,
        *,
        session_id: str,
        sender: str,
        request_id: str,
    ) -> Receipt:
        """Read exact receipt from the caller's enrolled session only.

        Args:
            session_id: Exact enrollment.
            sender: Scoped sender capability.
            request_id: Receipt identity.

        Returns:
            Current immutable receipt.

        """
        return self._apply(
            operation=lambda box: box.read(
                session_id=session_id,
                sender=sender,
                request_id=request_id,
            ),
            persist=False,
        )

    def revoke(self, *, owner: str, session_id: str) -> None:
        """Persist revocation without interrupting or controlling native tools.

        Args:
            owner: Owner capability.
            session_id: Exact enrolled session.

        """
        self._apply(
            operation=lambda box: box.revoke(
                owner=owner,
                session_id=session_id,
            ),
            persist=True,
        )

    @staticmethod
    def _load(*, descriptor: int) -> Mailbox:
        """Restore an exact bounded private snapshot.

        Args:
            descriptor: Locked directory descriptor.

        Returns:
            Trusted in-process mailbox reconstructed from durable state.

        Raises:
            ValueError: If snapshot exceeds the storage budget.

        """
        opened: int = open_descriptor(
            path=StoreLimits.state_name,
            flags=O_RDONLY | StoreLimits.safe_flags,
            dir_fd=descriptor,
        )
        try:
            _check_descriptor(descriptor=opened, directory=False)
            size: int = fstat(fd=opened).st_size
            if size > StoreLimits.bytes:
                msg: str = "Mailbox storage budget exceeded"
                raise ValueError(msg)
            with fdopen(fd=opened, mode="rb", closefd=False) as reader:
                raw: bytes = reader.read(size + 1)
            if len(raw) != size:
                msg = "Mailbox state changed while reading"
                raise ValueError(msg)
            return Mailbox.restore_for_host(state=_deserialize(raw=raw))
        finally:
            close(fd=opened)

    @staticmethod
    def _save(*, descriptor: int, mailbox: Mailbox) -> None:
        """Write a new private state file and atomically replace the old one.

        Args:
            descriptor: Locked directory descriptor.
            mailbox: Current trusted in-process state.

        """
        raw: bytes = _serialize(state=mailbox.state_for_host())
        temporary: str = ".state-" + uuid4().hex
        opened: int = open_descriptor(
            path=temporary,
            flags=O_WRONLY | O_CREAT | O_EXCL | StoreLimits.safe_flags,
            mode=StoreLimits.file_mode,
            dir_fd=descriptor,
        )
        try:
            with fdopen(fd=opened, mode="wb", closefd=False) as writer:
                _ = writer.write(raw)
                writer.flush()
                fsync(fd=opened)
            replace(
                src=temporary,
                dst=StoreLimits.state_name,
                src_dir_fd=descriptor,
                dst_dir_fd=descriptor,
            )
            fsync(fd=descriptor)
        finally:
            close(fd=opened)
            with suppress(FileNotFoundError):
                unlink(path=temporary, dir_fd=descriptor)

    @contextmanager
    def _locked(self) -> Generator[int]:
        """Acquire a bounded exclusive lock on a verified private directory.

        Yields:
            Open directory descriptor, owned by this transaction.

        Raises:
            TimeoutError: If another operation holds the lock too long.

        """
        descriptor: int = open_descriptor(
            path=self._directory,
            flags=O_RDONLY | O_DIRECTORY | StoreLimits.safe_flags,
        )
        try:
            _check_descriptor(descriptor=descriptor, directory=True)
            lock: int = open_descriptor(
                path=StoreLimits.lock_name,
                flags=O_RDWR | O_CREAT | StoreLimits.safe_flags,
                mode=StoreLimits.file_mode,
                dir_fd=descriptor,
            )
            try:
                _check_descriptor(descriptor=lock, directory=False)
                deadline: float = monotonic() + StoreLimits.lock_seconds
                while True:
                    try:
                        flock(lock, LOCK_EX | LOCK_NB)
                        break
                    except BlockingIOError:
                        if monotonic() >= deadline:
                            msg: str = "Mailbox lock is busy"
                            raise TimeoutError(msg) from None
                        sleep(StoreLimits.tick_seconds)
                yield descriptor
            finally:
                close(fd=lock)
        finally:
            close(fd=descriptor)

    def _apply[T](
        self,
        *,
        operation: Callable[[Mailbox], T],
        persist: bool,
    ) -> T:
        """Execute a fixed operation under a fresh durable transaction.

        Args:
            operation: Trusted implementation callback, never wire input.
            persist: Whether operation modifies state.

        Returns:
            Exact operation result.

        """
        with self._locked() as descriptor:
            mailbox: Mailbox = self._load(descriptor=descriptor)
            result: T = operation(mailbox)
            if persist:
                self._save(descriptor=descriptor, mailbox=mailbox)
            return result
