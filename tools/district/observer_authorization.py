# Copyright (c) 2026 Project contributors.
"""Persist manageable authorizations for every remote web observer."""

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
    from sqlite3 import Cursor

    from .json_config import JsonValue
type AuthorizationRow = tuple[str, str, str, str, str, str, str, str, str, int]


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class ObserverAuthorization:
    """One auditable, revocable observer authorization.

    Attributes:
        id: Owner-visible authorization identity.
        token: Clear bearer credential; only set at issue time.
        session_id: District session the observer may view.
        observer: Free-form observer label.
        kind: Authorization channel, such as ``web``.
        invitation_id: Invitation that produced the grant, if any.
        expires_at: Moment the authorization stops working.
        scopes: Granted surface permissions.
        fingerprint: Receiver fingerprint captured at issue time.

    """

    id: str
    token: str
    session_id: str
    observer: str
    kind: str
    invitation_id: str
    expires_at: datetime
    scopes: dict[str, JsonValue]
    fingerprint: dict[str, JsonValue]

    def as_json(self) -> dict[str, JsonValue]:
        """Return public management metadata without the credential.

        Returns:
            Serializable authorization fields safe for owner display.

        """
        return {
            "id": self.id,
            "session": self.session_id,
            "observer": self.observer,
            "kind": self.kind,
            "invitationId": self.invitation_id,
            "expiresAt": self.expires_at.isoformat(),
            "scopes": dict(self.scopes),
            "fingerprint": dict(self.fingerprint),
        }


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class ObserverAuthorizationRequest:
    """Inputs required to issue one observer authorization.

    Attributes:
        session_id: District session the observer may view.
        observer: Free-form observer label.
        kind: Authorization channel, such as ``web``.
        invitation_id: Invitation that produced the grant, if any.
        expires_at: Moment the authorization stops working.
        scopes: Granted surface permissions.
        fingerprint: Receiver fingerprint captured at issue time.

    """

    session_id: str
    observer: str
    kind: str
    invitation_id: str
    expires_at: datetime
    scopes: dict[str, JsonValue]
    fingerprint: dict[str, JsonValue]


@final
class ObserverAuthorizationStore:
    """Issue, validate, list, and revoke hashed browser credentials.

    Attributes:
        token_bytes: Entropy of each minted bearer credential.

    """

    token_bytes: Final[int] = 32

    def __init__(self, *, home: Path) -> None:
        """Bind authorizations to District's canonical SQLite database.

        Args:
            home: User home directory holding the District database.

        """
        self._path: Path = DistrictDatabase(home=home).path
        with closing(thing=connect(database=self._path)) as database, database:
            _ = database.execute(
                "CREATE TABLE IF NOT EXISTS observer_authorizations("
                "id TEXT PRIMARY KEY,token_digest TEXT UNIQUE NOT NULL,"
                "session_id TEXT NOT NULL,observer TEXT NOT NULL,"
                "kind TEXT NOT NULL,invitation_id TEXT NOT NULL,"
                "expires_at TEXT NOT NULL,scopes_json TEXT NOT NULL,"
                "fingerprint_json TEXT NOT NULL,revoked INTEGER NOT NULL "
                "DEFAULT 0)",
            )

    def issue(
        self,
        *,
        request: ObserverAuthorizationRequest,
    ) -> ObserverAuthorization:
        """Issue one clear credential while persisting only its digest.

        Args:
            request: Inputs describing the authorization to issue.

        Returns:
            The new authorization carrying its clear credential.

        """
        token: str = token_urlsafe(nbytes=self.token_bytes)
        authorization_id: str = token_urlsafe(nbytes=18)
        with closing(thing=connect(database=self._path)) as database, database:
            _ = database.execute(
                "INSERT INTO observer_authorizations(id,token_digest,"
                "session_id,observer,kind,invitation_id,expires_at,"
                "scopes_json,fingerprint_json) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    authorization_id,
                    self._digest(token=token),
                    request.session_id,
                    request.observer,
                    request.kind,
                    request.invitation_id,
                    request.expires_at.isoformat(),
                    dumps(
                        obj=request.scopes,
                        separators=(",", ":"),
                        sort_keys=True,
                    ),
                    dumps(
                        obj=request.fingerprint,
                        separators=(",", ":"),
                        sort_keys=True,
                    ),
                ),
            )
        return ObserverAuthorization(
            id=authorization_id,
            token=token,
            session_id=request.session_id,
            observer=request.observer,
            kind=request.kind,
            invitation_id=request.invitation_id,
            expires_at=request.expires_at,
            scopes=request.scopes,
            fingerprint=request.fingerprint,
        )

    def get(self, *, token: str) -> ObserverAuthorization | None:
        """Return an active authorization for a clear cookie credential.

        Args:
            token: Clear bearer credential presented by the browser.

        Returns:
            The matching live authorization, or ``None`` when the token is
            unknown, revoked, or expired.

        """
        with closing(thing=connect(database=self._path)) as database:
            row: AuthorizationRow | None = cast(
                typ="AuthorizationRow | None",
                val=database.execute(
                    "SELECT id,token_digest,session_id,observer,kind,"
                    "invitation_id,expires_at,scopes_json,fingerprint_json,"
                    "revoked FROM observer_authorizations "
                    "WHERE token_digest=?",
                    (self._digest(token=token),),
                ).fetchone(),
            )
        if row is None or bool(row[9]):
            return None
        expires_at: datetime = datetime.fromisoformat(row[6])
        if expires_at <= datetime.now(tz=UTC):
            return None
        return self._from_row(row=row, token="")

    def list(self) -> tuple[ObserverAuthorization, ...]:
        """List every authorization for owner-side management.

        Returns:
            All recorded authorizations ordered by expiry.

        """
        with closing(thing=connect(database=self._path)) as database:
            rows: list[AuthorizationRow] = cast(
                typ="list[AuthorizationRow]",
                val=database.execute(
                    "SELECT id,token_digest,session_id,observer,kind,"
                    "invitation_id,expires_at,scopes_json,fingerprint_json,"
                    "revoked FROM observer_authorizations ORDER BY expires_at",
                ).fetchall(),
            )
        return tuple(self._from_row(row=row, token="") for row in rows)

    def revoke(self, *, authorization_id: str) -> bool:
        """Revoke one authorization by owner-visible identity.

        Args:
            authorization_id: Owner-visible identity of the grant.

        Returns:
            Whether a stored authorization was marked revoked.

        """
        with closing(thing=connect(database=self._path)) as database, database:
            cursor: Cursor = database.execute(
                "UPDATE observer_authorizations SET revoked=1 WHERE id=?",
                (authorization_id,),
            )
        return cursor.rowcount == 1

    @staticmethod
    def _from_row(
        *,
        row: AuthorizationRow,
        token: str,
    ) -> ObserverAuthorization:
        """Decode one trusted SQLite row.

        Args:
            row: Stored authorization columns in schema order.
            token: Clear credential to expose, or empty when withheld.

        Returns:
            The decoded authorization.

        """
        return ObserverAuthorization(
            id=row[0],
            token=token,
            session_id=row[2],
            observer=row[3],
            kind=row[4],
            invitation_id=row[5],
            expires_at=datetime.fromisoformat(row[6]),
            scopes=cast(typ="dict[str, JsonValue]", val=loads(s=row[7])),
            fingerprint=cast(typ="dict[str, JsonValue]", val=loads(s=row[8])),
        )

    @staticmethod
    def _digest(*, token: str) -> str:
        """Return the persistent representation of a bearer credential.

        Args:
            token: Clear bearer credential.

        Returns:
            The credential's SHA-256 hex digest.

        """
        return sha256(data=token.encode(encoding="utf-8")).hexdigest()
