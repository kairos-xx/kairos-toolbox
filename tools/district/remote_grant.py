# Copyright (c) 2026 Project contributors.
"""Persistent bearer grants for invitation-authorized remote receivers."""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from json import dumps, loads
from secrets import token_urlsafe
from sqlite3 import connect
from typing import TYPE_CHECKING, Final, cast, final

from .storage import DistrictDatabase

if TYPE_CHECKING:
    from pathlib import Path

    from .json_config import JsonValue
    from .uri_registry import IssuedUri
type GrantRow = tuple[str, str, str, str, str, str, str, int]


@final
class Constants:
    """Group remote grant storage and execution limits.

    Attributes:
        token_bytes: Entropy used by one bearer token.
        read_commands: Commands allowed when file writes are forbidden.
        maximum_output: Maximum stdout and stderr bytes returned per command.

    """

    token_bytes: Final[int] = 32
    read_commands: Final[frozenset[str]] = frozenset(
        {"cat", "ls", "pwd", "stat"},
    )
    maximum_output: Final[int] = 1_048_576


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class RemoteGrant:
    """One scoped receiver grant.

    Attributes:
        token: Clear bearer token returned only at issuance.
        invitation_id: Capability that authorized this grant.
        session_id: District shell exposed by the grant.
        receiver: Derived receiver instance name.
        expires_at: Invitation expiry inherited by the grant.
        policy: Canonical tunnel authorization object.

    """

    token: str
    invitation_id: str
    session_id: str
    receiver: str
    expires_at: datetime
    policy: dict[str, JsonValue]

    def as_json(self) -> dict[str, JsonValue]:
        """Render the receiver-facing grant.

        Returns:
            JSON-compatible grant without server-side token digest.

        """
        return {
            "token": self.token,
            "invitationId": self.invitation_id,
            "session": self.session_id,
            "receiver": self.receiver,
            "expiresAt": self.expires_at.isoformat(),
            "policy": dict(self.policy),
        }


@final
class RemoteGrantStore:
    """Issue and validate hashed bearer grants in District SQLite."""

    def __init__(self, *, home: Path) -> None:
        """Bind the grant store to the canonical database.

        Args:
            home: District state owner.

        """
        self._path: Path = DistrictDatabase(home=home).path
        with closing(thing=connect(database=self._path)) as database, database:
            _ = database.execute(
                "CREATE TABLE IF NOT EXISTS remote_grants("
                "token_digest TEXT PRIMARY KEY,invitation_id TEXT NOT NULL,"
                "session_id TEXT NOT NULL,receiver TEXT NOT NULL,"
                "expires_at TEXT NOT NULL,policy_json TEXT NOT NULL,"
                "created_at TEXT NOT NULL,revoked INTEGER NOT NULL DEFAULT 0)",
            )

    def issue(self, *, ticket: IssuedUri, receiver: str) -> RemoteGrant:
        """Create a grant inheriting one invitation's scope and expiry.

        Args:
            ticket: Redeemed invitation.
            receiver: Per-redemption receiver instance.

        Returns:
            Clear bearer grant shown once to the receiver.

        Raises:
            ValueError: When the ticket lacks a tunnel policy or session.

        """
        policy_value: JsonValue | None = ticket.policies.get("tunnel")
        session_id: str = ticket.values.get("session", "")
        if not isinstance(policy_value, dict) or not session_id:
            msg: str = "invitation has no remote tunnel policy"
            raise ValueError(msg)
        policy: dict[str, JsonValue] = cast(
            typ="dict[str, JsonValue]",
            val=policy_value,
        )
        token: str = token_urlsafe(nbytes=Constants.token_bytes)
        now: datetime = datetime.now(tz=UTC)
        with closing(thing=connect(database=self._path)) as database, database:
            _ = database.execute(
                "INSERT INTO remote_grants(token_digest,invitation_id,"
                "session_id,receiver,expires_at,policy_json,created_at)"
                " VALUES(?,?,?,?,?,?,?)",
                (
                    self._digest(token=token),
                    ticket.id,
                    session_id,
                    receiver,
                    ticket.expires_at.isoformat(),
                    dumps(obj=policy, separators=(",", ":"), sort_keys=True),
                    now.isoformat(),
                ),
            )
        return RemoteGrant(
            token=token,
            invitation_id=ticket.id,
            session_id=session_id,
            receiver=receiver,
            expires_at=ticket.expires_at,
            policy=policy,
        )

    def get(self, *, token: str, session_id: str) -> RemoteGrant | None:
        """Validate and return one active unexpired grant.

        Args:
            token: Clear bearer token supplied by the receiver.
            session_id: Session the receiver wants to access.

        Returns:
            Grant with an empty token when valid, otherwise ``None``.

        """
        with closing(thing=connect(database=self._path)) as database:
            row: GrantRow | None = cast(
                typ="GrantRow | None",
                val=database.execute(
                    "SELECT token_digest,invitation_id,session_id,receiver,"
                    "expires_at,policy_json,created_at,revoked "
                    "FROM remote_grants"
                    " WHERE token_digest=? AND session_id=?",
                    (self._digest(token=token), session_id),
                ).fetchone(),
            )
        if row is None or bool(row[7]):
            return None
        expires_at: datetime = datetime.fromisoformat(row[4])
        if expires_at <= datetime.now(tz=UTC):
            return None
        return RemoteGrant(
            token="",
            invitation_id=row[1],
            session_id=row[2],
            receiver=row[3],
            expires_at=expires_at,
            policy=cast(typ="dict[str, JsonValue]", val=loads(s=row[5])),
        )

    @staticmethod
    def _digest(*, token: str) -> str:
        """Return the stored representation of a bearer token.

        Args:
            token: Clear bearer token.

        Returns:
            SHA-256 digest.

        """
        return sha256(data=token.encode(encoding="utf-8")).hexdigest()
