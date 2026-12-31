# Copyright (c) 2026
"""Owner-scoped, bounded in-process message and receipt registry."""

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from hashlib import sha256
from hmac import compare_digest
from re import fullmatch
from secrets import token_urlsafe
from threading import RLock
from typing import Final, final
from uuid import uuid4


class Limits:
    """Fixed initial resource limits.

    Attributes:
        owner_token_min: Minimum owner capability length.
        payload_bytes: Maximum UTF-8 bytes per message.
        requests: Maximum retained requests.
        routine_count: Maximum unique prompts per grant.
        routine_grants: Maximum retained routine grants.
        routine_seconds: Maximum lifetime of a routine grant.
        sessions: Maximum enrolled sessions.

    """

    payload_bytes: Final[int] = 16_384
    sessions: Final[int] = 64
    requests: Final[int] = 1024
    owner_token_min: Final[int] = 32
    routine_count: Final[int] = 16
    routine_grants: Final[int] = 64
    routine_seconds: Final[int] = 3600


class Provider(StrEnum):
    """Supported provider namespaces.

    Attributes:
        CLAUDE: Claude Code session namespace.
        CODEX: Codex app-server thread namespace.
        FIXTURE: Synthetic fixture namespace.

    """

    CLAUDE = "claude"
    CODEX = "codex"
    FIXTURE = "fixture"


class State(StrEnum):
    """Observable message lifecycle, not provider process lifecycle.

    Attributes:
        APPROVAL: Exact owner review pending.
        ASK: Native provider owner action pending.
        FAILED: Provider reported terminal failure.
        FINISHED: Provider reported terminal success.
        QUEUED: Owner-admitted message awaiting claim.
        REJECTED: Request rejected before delivery.
        RUNNING: Claimed request in progress.
        UNCERTAIN: Attempted delivery requires reconciliation.

    """

    APPROVAL = "awaiting-owner-approval"
    QUEUED = "queued"
    RUNNING = "running"
    ASK = "awaiting-provider-owner-action"
    FINISHED = "finished"
    REJECTED = "rejected"
    FAILED = "failed"
    UNCERTAIN = "delivery-uncertain"


class RoutineAction(StrEnum):
    """Fixed nonpersonal routine prompts; free text is never auto-approved.

    Attributes:
        BLOCKERS: Fixed nonpersonal blocker request.
        HANDOFF: Fixed nonpersonal handoff request.
        STATUS: Fixed nonpersonal status request.

    """

    STATUS = "Report work status. Omit private data and credentials."
    BLOCKERS = "Report blockers only; no private data or new work."
    HANDOFF = "Summarize acceptance and owner input; omit private data."


@dataclass(frozen=True, slots=True)
class RoutinePolicy:
    """Owner-declared, bounded status-message policy.

    Attributes:
        action: Allowed fixed routine category.
        count: Maximum unique requests.
        expires_at: Timezone-aware expiration.
        source_principal: Owner-declared sender role label.

    """

    source_principal: str
    action: RoutineAction | str
    count: int
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class RoutineGrant:
    """Finite owner-issued grant for an exact sender role and recipient.

    Attributes:
        action: Fixed routine category.
        active: Whether the owner has retained the grant.
        expires_at: Timezone-aware expiration.
        identifier: Opaque grant identity.
        remaining: Remaining unique requests.
        session_id: Exact recipient enrollment.
        source_principal: Owner-declared sender role label.

    """

    identifier: str
    session_id: str
    source_principal: str
    action: RoutineAction
    expires_at: datetime
    remaining: int
    active: bool = True


@dataclass(frozen=True, slots=True)
class Enrollment:
    """Session binding with scoped local capabilities (never logged).

    Attributes:
        adapter: Private adapter role capability.
        identifier: Opaque local enrollment ID.
        native_id: Exact provider session identifier.
        provider: Provider namespace.
        sender: Private scoped sender capability.

    """

    identifier: str
    provider: Provider
    native_id: str
    sender: str = field(repr=False)
    adapter: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class Session:
    """Public enrollment metadata without capabilities.

    Attributes:
        active: Whether enrollment remains active.
        identifier: Opaque local enrollment ID.
        native_id: Exact native provider session identifier.
        provider: Provider namespace.

    """

    identifier: str
    provider: Provider
    native_id: str
    active: bool = True


@dataclass(frozen=True, slots=True)
class Receipt:
    """Immutable snapshot of the message's observable state.

    Attributes:
        message: Exact submitted text.
        request_id: Stable idempotency key.
        response: Bounded scoped provider observation.
        session_id: Exact recipient enrollment.
        state: Current delivery lifecycle state.
        updated_at: Timezone-aware last state transition.

    """

    request_id: str
    session_id: str
    message: str
    state: State
    updated_at: datetime
    response: str = ""


@dataclass(frozen=True, slots=True)
class Dispatch:
    """One claimed message with an exact owner-enrolled session binding.

    Attributes:
        receipt: Exact claimed queued receipt.
        session: Matched active recipient enrollment.

    """

    session: Session
    receipt: Receipt


@dataclass(frozen=True, slots=True)
class HostState:
    """Private trusted-host snapshot, never an agent-facing API response.

    Attributes:
        emitted: IDs with durable delivery attempts.
        grants: Hashes of scoped role capabilities.
        owner_hash: Hash of owner capability.
        receipts: Retained immutable receipt snapshots.
        routine_requests: Request-to-routine grant associations.
        routines: Retained finite grants.
        sessions: Owner-visible enrollment metadata.

    """

    owner_hash: bytes = field(repr=False)
    sessions: tuple[Session, ...]
    grants: dict[str, tuple[bytes, bytes]] = field(repr=False)
    receipts: tuple[Receipt, ...] = field(repr=False)
    emitted: frozenset[str]
    routines: tuple[RoutineGrant, ...]
    routine_requests: dict[str, str]


def checked_text(*, text: str | bytes | int | None) -> str:
    """Reject non-text, blank, or unbounded payloads.

    Args:
        text: Local message text.

    Returns:
        Original text, unchanged.

    Raises:
        TypeError: If text is not a string.
        ValueError: If text is blank, malformed Unicode, or too large.

    """
    if not isinstance(text, str):
        msg: str = "Expected text"
        raise TypeError(msg)
    if (
        not text.strip()
        or len(text.encode(encoding="utf-8")) > Limits.payload_bytes
    ):
        msg = "Invalid bounded text"
        raise ValueError(msg)
    return text


def checked_id(*, identifier: str | bytes | int | None) -> str:
    """Validate an opaque identifier, never treat it as a path or command.

    Args:
        identifier: Request or provider session identifier.

    Returns:
        Original identifier.

    Raises:
        TypeError: If identifier is not text.
        ValueError: If identifier is malformed.

    """
    if not isinstance(identifier, str):
        msg: str = "Expected identifier text"
        raise TypeError(msg)
    if (
        fullmatch(
            pattern=r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}",
            string=identifier,
        )
        is None
    ):
        msg = "Invalid opaque identifier"
        raise ValueError(msg)
    return identifier


def _digest(*, token: str) -> bytes:
    """Hash the presented capability; no plaintext is retained in the registry.

    Args:
        token: Local capability.

    Returns:
        SHA-256 digest.

    """
    return sha256(data=token.encode(encoding="utf-8")).digest()


@final
class Mailbox:
    """Bounded local registry; same-process owner remains the trust boundary.

    No methods create processes, invoke providers, approve provider tools,
    read files or transmit outside the process. Restart durability is not
    provided by this first phase; never replay an uncertain in-flight request.
    """

    def __init__(self, *, owner: str) -> None:
        """Create an owner-bound mailbox.

        Args:
            owner: Caller-supplied high-entropy local capability.

        Raises:
            ValueError: If owner capability is too short.

        """
        if len(owner) < Limits.owner_token_min:
            msg: str = "Owner capability must be high entropy"
            raise ValueError(msg)
        self._owner: bytes = _digest(token=owner)
        self._lock: RLock = RLock()
        self._sessions: dict[str, Session] = {}
        self._grants: dict[str, tuple[bytes, bytes]] = {}
        self._receipts: dict[str, Receipt] = {}
        self._emitted: set[str] = set()
        self._routines: dict[str, RoutineGrant] = {}
        self._routine_requests: dict[str, str] = {}

    @classmethod
    def restore_for_host(cls, *, state: HostState) -> "Mailbox":
        """Restore validated private state within the trusted local host.

        Args:
            state: Private snapshot already validated by storage owner.

        Returns:
            Reconstructed mailbox, with original capability digests.

        """
        mailbox: Mailbox = cls(owner=token_urlsafe(nbytes=32))
        mailbox._owner = state.owner_hash
        mailbox._sessions = {
            session.identifier: session for session in state.sessions
        }
        mailbox._grants = dict(state.grants)
        mailbox._receipts = {
            receipt.request_id: receipt for receipt in state.receipts
        }
        mailbox._emitted = set(state.emitted)
        mailbox._routines = {
            grant.identifier: grant for grant in state.routines
        }
        mailbox._routine_requests = dict(state.routine_requests)
        return mailbox

    def state_for_host(self) -> HostState:
        """Capture private state for the trusted host only, never transmit it.

        Returns:
            Independent in-memory snapshot for tightly scoped storage.

        """
        with self._lock:
            return HostState(
                owner_hash=self._owner,
                sessions=tuple(self._sessions.values()),
                grants=dict(self._grants),
                receipts=tuple(self._receipts.values()),
                emitted=frozenset(self._emitted),
                routines=tuple(self._routines.values()),
                routine_requests=dict(self._routine_requests),
            )

    def enroll(
        self,
        *,
        owner: str,
        provider: Provider | str,
        native_id: str,
    ) -> Enrollment:
        """Enroll exactly one existing provider session with separate roles.

        Args:
            owner: Owner capability.
            provider: Provider namespace.
            native_id: Existing native session identity.

        Returns:
            Binding and newly minted two role capabilities.

        Raises:
            PermissionError: If owner authority is missing.
            ValueError: If duplicate, invalid or over capacity.
            TypeError: If provider is not a declared provider.

        """
        self._authorize_owner(owner=owner)
        _ = checked_id(identifier=native_id)
        if not isinstance(provider, Provider):
            msg: str = "Provider must be declared"
            raise TypeError(msg)
        with self._lock:
            if len(self._sessions) >= Limits.sessions or any(
                s.provider == provider
                and s.native_id == native_id
                and s.active
                for s in self._sessions.values()
            ):
                msg = "Enrollment exists or capacity exhausted"
                raise ValueError(msg)
            enrollment: Enrollment = Enrollment(
                identifier=uuid4().hex,
                provider=provider,
                native_id=native_id,
                sender=token_urlsafe(nbytes=32),
                adapter=token_urlsafe(nbytes=32),
            )
            self._sessions[enrollment.identifier] = Session(
                identifier=enrollment.identifier,
                provider=provider,
                native_id=native_id,
            )
            self._grants[enrollment.identifier] = (
                _digest(token=enrollment.sender),
                _digest(token=enrollment.adapter),
            )
            return enrollment

    def sessions(self, *, owner: str) -> tuple[Session, ...]:
        """List enrolled metadata without capabilities.

        Args:
            owner: Owner capability.

        Returns:
            Existing session snapshots.

        """
        self._authorize_owner(owner=owner)
        with self._lock:
            return tuple(self._sessions.values())

    def grant_routine(
        self,
        *,
        owner: str,
        session_id: str,
        policy: RoutinePolicy,
    ) -> RoutineGrant:
        """Opt into one fixed category for a finite sender/recipient scope.

        Source principal is the owner's label for the sender capability,
        not an externally asserted identity. No free text can use this grant.

        Args:
            owner: Exact owner capability.
            session_id: Exact single recipient enrollment.
            policy: Owner-declared role, category, count and expiry.

        Returns:
            Immutable scoped grant.

        Raises:
            ValueError: If grant scope, count or duration is invalid.
            PermissionError: If recipient is missing or revoked.
            TypeError: If policy.action is not a fixed category.

        """
        self._authorize_owner(owner=owner)
        _ = checked_id(identifier=policy.source_principal)
        now: datetime = datetime.now(tz=UTC)
        if (
            policy.expires_at.utcoffset() is None
            or not now
            < policy.expires_at
            <= now + timedelta(seconds=Limits.routine_seconds)
            or isinstance(policy.count, bool)
            or not 1 <= policy.count <= Limits.routine_count
        ):
            msg: str = "Invalid finite routine grant"
            raise ValueError(msg)
        if not isinstance(policy.action, RoutineAction):
            msg = "Expected a fixed routine action"
            raise TypeError(msg)
        with self._lock:
            session: Session | None = self._sessions.get(session_id)
            if session is None or not session.active:
                msg = "Recipient enrollment is not active"
                raise PermissionError(msg)
            if len(self._routines) >= Limits.routine_grants:
                msg = "Routine grant capacity exhausted"
                raise ValueError(msg)
            grant: RoutineGrant = RoutineGrant(
                identifier=uuid4().hex,
                session_id=session_id,
                source_principal=policy.source_principal,
                action=policy.action,
                expires_at=policy.expires_at,
                remaining=policy.count,
            )
            self._routines[grant.identifier] = grant
            return grant

    def routines(self, *, owner: str) -> tuple[RoutineGrant, ...]:
        """Return owner-visible finite routine grants without capabilities.

        Args:
            owner: Exact owner capability.

        Returns:
            Retained grant snapshots.

        """
        self._authorize_owner(owner=owner)
        with self._lock:
            return tuple(self._routines.values())

    def submit_routine(
        self,
        *,
        session_id: str,
        sender: str,
        grant_id: str,
        request_id: str,
    ) -> Receipt:
        """Queue one owner-preapproved fixed prompt, without any text input.

        Args:
            session_id: Exact grant recipient.
            sender: Exact sender capability bound at enrollment.
            grant_id: Finite routine grant.
            request_id: Stable idempotency key.

        Returns:
            Queued receipt, or original exact matching receipt on replay.

        Raises:
            PermissionError: If grant, sender, expiry or quota is invalid.
            ValueError: If request identity was used by another authority.

        """
        with self._lock:
            _ = self._authorized(
                session_id=session_id,
                token=sender,
                adapter=False,
            )
            grant: RoutineGrant | None = self._routines.get(grant_id)
            if grant is None or grant.session_id != session_id:
                msg: str = "Routine grant outside enrollment"
                raise PermissionError(msg)
            prior: Receipt | None = self._receipts.get(request_id)
            if prior is not None:
                if self._routine_requests.get(request_id) != grant_id:
                    msg = "Conflicting routine receipt identity"
                    raise ValueError(msg)
                return prior
            if (
                not grant.active
                or grant.expires_at <= datetime.now(tz=UTC)
                or grant.remaining <= 0
            ):
                msg = "Routine grant expired, retired or exhausted"
                raise PermissionError(msg)
            receipt: Receipt = self.submit(
                session_id=session_id,
                sender=sender,
                request_id=request_id,
                message=grant.action.value,
            )
            self._routines[grant_id] = replace(
                grant,
                remaining=grant.remaining - 1,
            )
            self._routine_requests[request_id] = grant_id
            return self._transition(receipt=receipt, state=State.QUEUED)

    def revoke_routine(self, *, owner: str, grant_id: str) -> None:
        """Retire a finite grant, preventing later queued/claimed transmission.

        Args:
            owner: Exact owner capability.
            grant_id: Specific retired grant.

        """
        self._authorize_owner(owner=owner)
        with self._lock:
            self._routines[grant_id] = replace(
                self._routines[grant_id],
                active=False,
            )
            for receipt in tuple(self._receipts.values()):
                if self._routine_requests.get(receipt.request_id) == grant_id:
                    self._retire(receipt=receipt)

    def submit(
        self,
        *,
        session_id: str,
        sender: str,
        request_id: str,
        message: str,
    ) -> Receipt:
        """Reserve text for explicit owner approval, never dispatch directly.

        Args:
            session_id: Existing enrollment.
            sender: Sender capability for that enrollment.
            request_id: Stable caller-generated idempotency key.
            message: Exact text presented to owner.

        Returns:
            Current receipt, or original matching receipt on replay.

        Raises:
            PermissionError: If sender is not authorized.
            ValueError: If collision or capacity exhausted.

        """
        _ = checked_id(identifier=request_id)
        _ = checked_text(text=message)
        with self._lock:
            _ = self._authorized(
                session_id=session_id,
                token=sender,
                adapter=False,
            )
            prior: Receipt | None = self._receipts.get(request_id)
            if prior is not None:
                if prior.session_id != session_id or prior.message != message:
                    msg: str = "Conflicting idempotency key"
                    raise ValueError(msg)
                return prior
            if len(self._receipts) >= Limits.requests:
                msg = "Request capacity exhausted"
                raise ValueError(msg)
            receipt: Receipt = Receipt(
                request_id=request_id,
                session_id=session_id,
                message=message,
                state=State.APPROVAL,
                updated_at=datetime.now(tz=UTC),
            )
            self._receipts[request_id] = receipt
            return receipt

    def review(self, *, owner: str) -> tuple[Receipt, ...]:
        """List exact pending messages presented for owner's review.

        Args:
            owner: Local owner capability.

        Returns:
            Immutable active pending receipts, with exact text.

        """
        self._authorize_owner(owner=owner)
        with self._lock:
            return tuple(
                receipt
                for receipt in self._receipts.values()
                if receipt.state == State.APPROVAL
                and self._sessions[receipt.session_id].active
            )

    def decide(
        self,
        *,
        owner: str,
        request_id: str,
        approve: bool | str | int,
    ) -> Receipt:
        """Record an explicit decision about the exact submitted text.

        Args:
            owner: Owner authority.
            request_id: Exact review receipt identity.
            approve: True to queue, False to reject.

        Returns:
            Updated receipt.

        Raises:
            PermissionError: If owner authority is missing or session revoked.
            ValueError: If the existing decision is incompatible.
            TypeError: If the input has an invalid type.

        """
        self._authorize_owner(owner=owner)
        if not isinstance(approve, bool):
            msg: str = "Explicit boolean decision required"
            raise TypeError(msg)
        with self._lock:
            receipt: Receipt = self._receipts[request_id]
            if not self._sessions[receipt.session_id].active:
                msg = "Session revoked"
                raise PermissionError(msg)
            target: State = State.QUEUED if approve else State.REJECTED
            if receipt.state == target:
                return receipt
            if receipt.state != State.APPROVAL:
                msg = "Decision already consumed or made"
                raise ValueError(msg)
            return self._transition(receipt=receipt, state=target)

    def claim(self, *, session_id: str, adapter: str) -> Dispatch | None:
        """Atomically claim one approved message for the exact adapter.

        Args:
            session_id: Enrolled session.
            adapter: Adapter role capability.

        Returns:
            Claimed dispatch or None; active/uncertain turns block new claims.

        """
        with self._lock:
            session: Session = self._authorized(
                session_id=session_id,
                token=adapter,
                adapter=True,
            )
            rows: tuple[Receipt, ...] = tuple(
                r
                for r in self._receipts.values()
                if r.session_id == session_id
            )
            if any(r.state in {State.RUNNING, State.ASK} for r in rows):
                return None
            for receipt in rows:
                if receipt.state == State.QUEUED and not self._routine_allowed(
                    request_id=receipt.request_id,
                ):
                    _ = self._transition(receipt=receipt, state=State.REJECTED)
            pending: Receipt | None = next(
                (
                    self._receipts[r.request_id]
                    for r in rows
                    if self._receipts[r.request_id].state == State.QUEUED
                ),
                None,
            )
            return (
                None
                if pending is None
                else Dispatch(
                    session=session,
                    receipt=self._transition(
                        receipt=pending,
                        state=State.RUNNING,
                    ),
                )
            )

    def emit(
        self,
        *,
        dispatch: Dispatch,
        adapter: str,
        write: Callable[[], None],
    ) -> None:
        """Authorize a once-only native write under the enrollment lock.

        Args:
            dispatch: Exact claim and original message.
            adapter: Scoped adapter capability.
            write: Trusted local stream writer, not a received command.

        Raises:
            PermissionError: If the enrollment or current claim is stale.
            ValueError: If this claim has already attempted delivery.

        """
        with self._lock:
            session: Session = self._authorized(
                session_id=dispatch.session.identifier,
                token=adapter,
                adapter=True,
            )
            request_id: str = dispatch.receipt.request_id
            if (
                session != dispatch.session
                or self._receipts.get(request_id) != dispatch.receipt
                or dispatch.receipt.state != State.RUNNING
            ):
                msg: str = "Stale or mismatched claim"
                raise PermissionError(msg)
            if not self._routine_allowed(request_id=request_id):
                msg = "Routine expired or retired before native delivery"
                raise PermissionError(msg)
            if request_id in self._emitted:
                msg = "Delivery already attempted; no automatic replay"
                raise ValueError(
                    msg,
                )
            self._emitted.add(request_id)
            write()

    def verify_active(self, *, dispatch: Dispatch, adapter: str) -> None:
        """Revalidate the adapter scope before publishing a provider event.

        Args:
            dispatch: Matching active native claim.
            adapter: Exact scoped adapter capability.

        Raises:
            PermissionError: If grant or active claim has been retired.

        """
        with self._lock:
            session: Session = self._authorized(
                session_id=dispatch.session.identifier,
                token=adapter,
                adapter=True,
            )
            receipt: Receipt | None = self._receipts.get(
                dispatch.receipt.request_id,
            )
            if (
                session != dispatch.session
                or receipt is None
                or receipt.session_id != session.identifier
                or receipt.request_id not in self._emitted
                or receipt.state not in {State.RUNNING, State.ASK}
            ):
                msg: str = "Native claim is no longer active"
                raise PermissionError(msg)

    def report(
        self,
        *,
        session_id: str,
        adapter: str,
        request_id: str,
        state: State | str,
        text: str,
    ) -> Receipt:
        """Record adapter response or native owner-action notice, not approval.

        Args:
            session_id: Exact enrollment.
            adapter: Adapter role capability.
            request_id: Claimed receipt identity.
            state: ASK, FINISHED, or FAILED.
            text: Bounded response or high-level status.

        Returns:
            Current receipt, idempotent on identical terminal reports.

        Raises:
            PermissionError: If scoped authority or receipt does not match.
            ValueError: If state is not an allowed report or incompatible.

        """
        _ = checked_text(text=text)
        if not isinstance(state, State) or state not in {
            State.ASK,
            State.FINISHED,
            State.FAILED,
        }:
            msg: str = "Invalid report state"
            raise ValueError(msg)
        with self._lock:
            _ = self._authorized(
                session_id=session_id,
                token=adapter,
                adapter=True,
            )
            receipt: Receipt = self._receipts[request_id]
            if receipt.session_id != session_id:
                msg = "Receipt outside enrollment"
                raise PermissionError(msg)
            if receipt.state == state and receipt.response == text:
                return receipt
            if (
                receipt.request_id not in self._emitted
                or receipt.state not in {State.RUNNING, State.ASK}
            ):
                msg = "Receipt is not active"
                raise ValueError(msg)
            return self._transition(
                receipt=receipt,
                state=state,
                response=text,
            )

    def history(self, *, owner: str) -> tuple[Receipt, ...]:
        """Return owner-only history for explicit native reconciliation.

        Args:
            owner: Local owner capability.

        Returns:
            Exact retained receipts, including retired enrollments.

        """
        self._authorize_owner(owner=owner)
        with self._lock:
            return tuple(self._receipts.values())

    def read(
        self,
        *,
        session_id: str,
        sender: str,
        request_id: str,
    ) -> Receipt:
        """Read only the caller's own scoped message and response.

        Args:
            session_id: Enrollment identity.
            sender: Sender capability.
            request_id: Receipt identity.

        Returns:
            Exact current receipt.

        Raises:
            PermissionError: If the scope does not match.

        """
        with self._lock:
            _ = self._authorized(
                session_id=session_id,
                token=sender,
                adapter=False,
            )
            receipt: Receipt = self._receipts[request_id]
            if receipt.session_id != session_id:
                msg: str = "Receipt outside enrollment"
                raise PermissionError(msg)
            return receipt

    def revoke(self, *, owner: str, session_id: str) -> None:
        """Retire enrollment and refuse all later delivery or response.

        Args:
            owner: Owner capability.
            session_id: Exact enrollment.

        """
        self._authorize_owner(owner=owner)
        with self._lock:
            self._sessions[session_id] = replace(
                self._sessions[session_id],
                active=False,
            )
            for grant in tuple(self._routines.values()):
                if grant.session_id == session_id:
                    self._routines[grant.identifier] = replace(
                        grant,
                        active=False,
                    )
            for receipt in tuple(self._receipts.values()):
                if receipt.session_id == session_id:
                    self._retire(receipt=receipt)

    def _authorize_owner(self, *, owner: str) -> None:
        """Require exact owner capability.

        Args:
            owner: Presented local capability.

        Raises:
            PermissionError: If authority does not match.

        """
        if not compare_digest(self._owner, _digest(token=owner)):
            msg: str = "Owner authority required"
            raise PermissionError(msg)

    def _authorized(
        self,
        *,
        session_id: str,
        token: str,
        adapter: bool,
    ) -> Session:
        """Find one active session with the appropriate capability.

        Args:
            session_id: Enrollment identity.
            token: Scoped capability.
            adapter: Whether adapter authority is required.

        Returns:
            Matching active session.

        Raises:
            PermissionError: If the enrollment or capability does not match.

        """
        session: Session | None = self._sessions.get(session_id)
        grant: tuple[bytes, bytes] | None = self._grants.get(session_id)
        if (
            session is None
            or not session.active
            or grant is None
            or not compare_digest(grant[int(adapter)], _digest(token=token))
        ):
            msg: str = "Scoped enrollment required"
            raise PermissionError(msg)
        return session

    def _routine_allowed(self, *, request_id: str) -> bool:
        """Check routine deadline and revocation immediately before delivery.

        Args:
            request_id: Candidate receipt identity.

        Returns:
            Whether the routine is valid or the request was reviewed.

        """
        identifier: str | None = self._routine_requests.get(request_id)
        if identifier is None:
            return True
        grant: RoutineGrant = self._routines[identifier]
        return grant.active and grant.expires_at > datetime.now(tz=UTC)

    def _retire(self, *, receipt: Receipt) -> None:
        """Retire uncompleted receipt while owner holds the lock.

        Args:
            receipt: Exact retained receipt.

        """
        if receipt.state not in {
            State.APPROVAL,
            State.QUEUED,
            State.RUNNING,
            State.ASK,
        }:
            return
        if receipt.request_id in self._emitted:
            _ = self._transition(
                receipt=receipt,
                state=State.UNCERTAIN,
                response="Owner retired attempt; outcome unresolved",
            )
        else:
            _ = self._transition(receipt=receipt, state=State.REJECTED)

    def _transition(
        self,
        *,
        receipt: Receipt,
        state: State,
        response: str = "",
    ) -> Receipt:
        """Update one immutable receipt while its caller holds the lock.

        Args:
            receipt: Existing immutable receipt.
            state: Authorized state.
            response: Optional bounded response.

        Returns:
            Replacement receipt.

        """
        updated: Receipt = replace(
            receipt,
            state=state,
            updated_at=datetime.now(tz=UTC),
            response=response,
        )
        self._receipts[receipt.request_id] = updated
        return updated
