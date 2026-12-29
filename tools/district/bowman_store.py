# Copyright (c) 2026 Project contributors.
"""Transactional SQLite persistence for Bowman URI capabilities."""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from json import dumps, loads
from secrets import token_urlsafe
from sqlite3 import Connection, IntegrityError, connect
from typing import TYPE_CHECKING, Final, cast, final, override
from urllib.parse import SplitResult, urlsplit

from bowman.errors import SessionError
from bowman.shortener import Constants as ShortConstants
from bowman.shortener import UriShortener

from .storage import DistrictDatabase

if TYPE_CHECKING:
    from pathlib import Path

    from .json_config import JsonValue
type BowmanRow = tuple[
    str,
    str,
    str,
    str,
    str,
    str,
    str,
    str,
    str,
    str,
    int,
    str,
    str,
    str,
    int,
    str,
    str,
    int,
    str,
]


@dataclass(frozen=True, slots=True, kw_only=True)
class BowmanRecord:
    """Complete persisted state of one generated Bowman URI.

    Attributes:
        request_id: Unique capability identifier.
        uri: Full signed URI the capability presents.
        operation: Operation the URI performs.
        command: District command the URI runs.
        title: Human-readable capability title.
        subject: Subject the capability acts on.
        trace_id: Trace identifier linking related records.
        values: Presentation values carried by the URI.
        policies: Capability policies carried by the URI.
        properties: Presentation properties carried by the URI.
        destructive: Whether the operation destroys data.
        created_at: Issuance timestamp.
        expires_at: Expiry timestamp.
        state: Lifecycle state of the record.
        use_count: How often the capability was spent.
        used_at: ISO timestamp of the last spend, empty when unused.
        revoked_at: ISO revocation timestamp, empty when active.
        rolled_over: Whether the record aged out of the visible list.

    """

    request_id: str
    uri: str
    operation: str
    command: str
    title: str
    subject: str
    trace_id: str
    values: dict[str, str]
    policies: dict[str, JsonValue]
    properties: dict[str, JsonValue]
    destructive: bool
    created_at: datetime
    expires_at: datetime
    state: str
    use_count: int = 0
    used_at: str = ""
    revoked_at: str = ""
    rolled_over: bool = False


@final
class BowmanStore:
    """Persist and atomically transition Bowman capabilities in SQLite."""

    def __init__(self, *, home: Path) -> None:
        """Open the canonical District database.

        Args:
            home: District state home.

        """
        self.path: Path = DistrictDatabase(home=home).path

    def insert(
        self,
        *,
        record: BowmanRecord,
        visible: int,
        retained: int,
    ) -> None:
        """Insert a record and roll older terminal records over atomically.

        Args:
            record: Capability record to persist.
            visible: Terminal records kept visible before rollover.
            retained: Rolled-over records kept before deletion.

        """
        with closing(thing=self._connection()) as database:
            _ = database.execute("BEGIN IMMEDIATE")
            _ = database.execute(
                "INSERT INTO bowman_uris("
                "request_id,uri,operation,command,title,subject,trace_id,"
                "values_json,policies_json,properties_json,destructive,"
                "created_at,expires_at,state,use_count,used_at,revoked_at,"
                "rolled_over,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,"
                "?,?,?,?,?,?)",
                self._values(record=record),
            )
            self._rollover_on(
                database=database,
                visible=visible,
                retained=retained,
            )
            database.commit()

    def items(self, *, now: datetime) -> tuple[BowmanRecord, ...]:
        """Return visible records newest first after expiring stale rows.

        Args:
            now: Current timestamp used for expiry.

        Returns:
            The visible records, newest first.

        """
        with closing(thing=self._connection()) as database, database:
            self._expire_on(database=database, now=now)
            rows: list[BowmanRow] = cast(
                typ="list[BowmanRow]",
                val=database.execute(
                    self._select()
                    + " WHERE rolled_over=0 ORDER BY created_at DESC",
                ).fetchall(),
            )
        return tuple(self._record(row=row) for row in rows)

    def get(self, *, request_id: str, now: datetime) -> BowmanRecord | None:
        """Return one record, including rolled-over history.

        Args:
            request_id: Capability identifier.
            now: Current timestamp used for expiry.

        Returns:
            The record, or ``None`` when unknown.

        """
        with closing(thing=self._connection()) as database, database:
            self._expire_on(database=database, now=now)
            row: BowmanRow | None = cast(
                typ="BowmanRow | None",
                val=database.execute(
                    self._select() + " WHERE request_id=?",
                    (request_id,),
                ).fetchone(),
            )
        return None if row is None else self._record(row=row)

    def revoke(self, *, request_id: str, now: datetime) -> BowmanRecord | None:
        """Atomically revoke an active capability and return current state.

        Args:
            request_id: Capability identifier.
            now: Current timestamp used for expiry.

        Returns:
            The record after the transition, or ``None`` when unknown.

        """
        stamp: str = now.isoformat()
        with closing(thing=self._connection()) as database:
            _ = database.execute("BEGIN IMMEDIATE")
            self._expire_on(database=database, now=now)
            _ = database.execute(
                "UPDATE bowman_uris SET state='revoked',revoked_at=?,"
                "updated_at=? WHERE request_id=? AND state='active'",
                (stamp, stamp, request_id),
            )
            database.commit()
        return self.get(request_id=request_id, now=now)

    def claim(
        self,
        *,
        request_id: str,
        now: datetime,
    ) -> tuple[bool, str | None]:
        """Spend one active capability exactly once across all processes.

        Args:
            request_id: Capability identifier.
            now: Current timestamp used for expiry.

        Returns:
            ``(True, "used")`` when the claim succeeded; otherwise
            ``(False, <current state or None>)``.

        """
        stamp: str = now.isoformat()
        with closing(thing=self._connection()) as database:
            _ = database.execute("BEGIN IMMEDIATE")
            self._expire_on(database=database, now=now)
            changed: int = database.execute(
                "UPDATE bowman_uris SET state='used',use_count=use_count+1,"
                "used_at=?,updated_at=? WHERE request_id=? AND state='active'",
                (stamp, stamp, request_id),
            ).rowcount
            row: tuple[str] | None = cast(
                typ="tuple[str] | None",
                val=database.execute(
                    "SELECT state FROM bowman_uris WHERE request_id=?",
                    (request_id,),
                ).fetchone(),
            )
            database.commit()
        if changed == 1:
            return True, "used"
        return False, None if row is None else row[0]

    def use(
        self,
        *,
        request_id: str,
        now: datetime,
    ) -> tuple[bool, int, str | None]:
        """Record one use without spending a reusable capability.

        Args:
            request_id: Capability identifier.
            now: Current timestamp used for expiry.

        Returns:
            Success, resulting use count, and current capability state.

        """
        stamp: str = now.isoformat()
        with closing(thing=self._connection()) as database:
            _ = database.execute("BEGIN IMMEDIATE")
            self._expire_on(database=database, now=now)
            changed: int = database.execute(
                "UPDATE bowman_uris SET use_count=use_count+1,used_at=?,"
                "updated_at=? WHERE request_id=? AND state='active'",
                (stamp, stamp, request_id),
            ).rowcount
            row: tuple[str, int] | None = cast(
                typ="tuple[str, int] | None",
                val=database.execute(
                    "SELECT state,use_count FROM bowman_uris "
                    "WHERE request_id=?",
                    (request_id,),
                ).fetchone(),
            )
            database.commit()
        if row is None:
            return False, 0, None
        return changed == 1, row[1], row[0]

    def shortener(self) -> SqliteUriShortener:
        """Return Bowman's URI shortener backed by this transaction store.

        Returns:
            The persistent shortener.

        """
        return SqliteUriShortener(store=self)

    def short_create(self, *, uri: str, alias: str | None = None) -> str:
        """Persist a unique short code and its full signed URI.

        Args:
            uri: Absolute URI to shorten.
            alias: Optional caller-chosen code.

        Returns:
            The persisted short code.

        Raises:
            SessionError: When the URI is unusable, the alias is invalid or
                taken, or no free code could be allocated.

        """
        self._check_target(uri=uri)
        for _ in range(ShortConstants.max_alias):
            code: str = (
                alias
                or sha256(
                    string=(
                        token_urlsafe(nbytes=ShortConstants.code_bytes) + uri
                    ).encode(),
                ).hexdigest()[: ShortConstants.code_length]
            )
            if not code.isalnum() or not code[0].isalpha():
                if alias is None:
                    continue
                msg: str = (
                    "aliases must be alphanumeric and start with a letter"
                )
                raise SessionError(msg)
            try:
                with closing(thing=self._connection()) as database, database:
                    _ = database.execute(
                        "INSERT INTO bowman_short_links(code,uri,created_at) "
                        "VALUES(?,?,CURRENT_TIMESTAMP)",
                        (code, uri),
                    )
            except IntegrityError as error:
                if alias is not None:
                    msg = f"alias already taken: {alias}"
                    raise SessionError(msg) from error
            else:
                return code
        msg = "could not allocate a short code"
        raise SessionError(msg)

    def short_get(self, *, code: str) -> str:
        """Resolve a persisted short code.

        Args:
            code: Short code to resolve.

        Returns:
            The full URI it points to.

        Raises:
            SessionError: When the code is unknown.

        """
        with closing(thing=self._connection()) as database:
            row: tuple[str] | None = cast(
                typ="tuple[str] | None",
                val=database.execute(
                    "SELECT uri FROM bowman_short_links WHERE code=?",
                    (code,),
                ).fetchone(),
            )
        if row is None:
            msg: str = f"unknown short code: {code}"
            raise SessionError(msg)
        return row[0]

    def short_delete(self, *, code: str) -> str:
        """Delete and return one persisted short-code target.

        Args:
            code: Short code to remove.

        Returns:
            The URI it pointed to.

        """
        uri: str = self.short_get(code=code)
        with closing(thing=self._connection()) as database, database:
            _ = database.execute(
                "DELETE FROM bowman_short_links WHERE code=?",
                (code,),
            )
        return uri

    def short_items(self) -> tuple[tuple[str, str], ...]:
        """List persistent short codes in creation order.

        Returns:
            The stored ``(code, uri)`` mappings.

        """
        with closing(thing=self._connection()) as database:
            rows: list[tuple[str, str]] = cast(
                typ="list[tuple[str, str]]",
                val=database.execute(
                    "SELECT code,uri FROM bowman_short_links "
                    "ORDER BY created_at,code",
                ).fetchall(),
            )
        return tuple(rows)

    @staticmethod
    def _select() -> str:
        """Return the shared record-projection SQL.

        Returns:
            The ``SELECT`` prefix listing every record column.

        """
        return (
            "SELECT request_id,uri,operation,command,title,subject,trace_id,"
            "values_json,policies_json,properties_json,destructive,created_at,"
            "expires_at,state,use_count,used_at,revoked_at,rolled_over,"
            "updated_at FROM bowman_uris"
        )

    @staticmethod
    def _values(*, record: BowmanRecord) -> BowmanRow:
        """Serialize one record into its INSERT parameter row.

        Args:
            record: Capability record to serialize.

        Returns:
            The parameter tuple matching the INSERT column order.

        """
        return (
            record.request_id,
            record.uri,
            record.operation,
            record.command,
            record.title,
            record.subject,
            record.trace_id,
            dumps(obj=record.values, separators=(",", ":"), sort_keys=True),
            dumps(obj=record.policies, separators=(",", ":"), sort_keys=True),
            dumps(
                obj=record.properties,
                separators=(",", ":"),
                sort_keys=True,
            ),
            int(record.destructive),
            record.created_at.isoformat(),
            record.expires_at.isoformat(),
            record.state,
            record.use_count,
            record.used_at,
            record.revoked_at,
            int(record.rolled_over),
            record.created_at.isoformat(),
        )

    @staticmethod
    def _record(*, row: BowmanRow) -> BowmanRecord:
        """Deserialize one database row into a record.

        Args:
            row: Row in the ``_select`` projection order.

        Returns:
            The reconstructed record.

        """
        values_raw: dict[str, JsonValue] = cast(
            typ="dict[str, JsonValue]",
            val=loads(s=row[7]),
        )
        return BowmanRecord(
            request_id=row[0],
            uri=row[1],
            operation=row[2],
            command=row[3],
            title=row[4],
            subject=row[5],
            trace_id=row[6],
            values={
                name: str(object=value) for name, value in values_raw.items()
            },
            policies=cast(typ="dict[str, JsonValue]", val=loads(s=row[8])),
            properties=cast(typ="dict[str, JsonValue]", val=loads(s=row[9])),
            destructive=bool(row[10]),
            created_at=datetime.fromisoformat(row[11]),
            expires_at=datetime.fromisoformat(row[12]),
            state=row[13],
            use_count=row[14],
            used_at=row[15],
            revoked_at=row[16],
            rolled_over=bool(row[17]),
        )

    @staticmethod
    def _expire_on(*, database: Connection, now: datetime) -> None:
        """Mark active-but-expired rows as expired inside a transaction.

        Args:
            database: Open SQLite connection.
            now: Current timestamp used for expiry.

        """
        stamp: str = now.isoformat()
        _ = database.execute(
            "UPDATE bowman_uris SET state='expired',updated_at=? "
            "WHERE state='active' AND expires_at<=?",
            (stamp, stamp),
        )

    @staticmethod
    def _rollover_on(
        *,
        database: Connection,
        visible: int,
        retained: int,
    ) -> None:
        """Roll terminal records over and prune orphans inside a transaction.

        Args:
            database: Open SQLite connection.
            visible: Terminal records kept visible before rollover.
            retained: Rolled-over records kept before deletion.

        """
        _ = database.execute(
            "UPDATE bowman_uris SET rolled_over=1 WHERE request_id IN ("
            "SELECT request_id FROM bowman_uris WHERE state<>'active' "
            "AND rolled_over=0 ORDER BY created_at DESC LIMIT -1 OFFSET ?)",
            (visible,),
        )
        _ = database.execute(
            "DELETE FROM bowman_uris WHERE request_id IN ("
            "SELECT request_id FROM bowman_uris WHERE rolled_over=1 "
            "ORDER BY created_at DESC LIMIT -1 OFFSET ?)",
            (retained,),
        )
        _ = database.execute(
            "DELETE FROM bowman_short_links WHERE uri NOT IN ("
            "SELECT uri FROM bowman_uris) AND NOT EXISTS ("
            "SELECT 1 FROM bowman_uris WHERE "
            "bowman_uris.uri='district://s/' || bowman_short_links.code)",
        )

    @staticmethod
    def _check_target(*, uri: str) -> None:
        """Reject URIs that cannot resolve.

        Args:
            uri: URI to validate.

        Raises:
            SessionError: When the URI lacks a scheme or host.

        """
        parts: SplitResult = urlsplit(url=uri)
        if not parts.scheme or (
            parts.scheme in {"http", "https"} and not parts.netloc
        ):
            msg: str = f"cannot shorten an unusable URI: {uri!r}"
            raise SessionError(msg)

    def _connection(self) -> Connection:
        """Return a configured SQLite connection.

        Returns:
            Connection with WAL mode and a busy timeout.

        """
        connection: Connection = connect(database=self.path, timeout=10.0)
        _ = connection.execute("PRAGMA journal_mode=WAL")
        _ = connection.execute("PRAGMA busy_timeout=10000")
        return connection


@final
class SqliteUriShortener(UriShortener):
    """Bowman-compatible shortener whose mappings survive restarts."""

    def __init__(self, *, store: BowmanStore) -> None:
        """Bind the shortener to its transactional store.

        Args:
            store: Backing Bowman store.

        """
        self._store: Final[BowmanStore] = store

    @override
    def create(self, *, uri: str, alias: str | None = None) -> str:
        """Persist and return a short code.

        Args:
            uri: Absolute URI to shorten.
            alias: Optional caller-chosen code.

        Returns:
            The persisted short code.

        """
        return self._store.short_create(uri=uri, alias=alias)

    @override
    def unshorten(self, *, code: str) -> str:
        """Resolve a persistent short code.

        Args:
            code: Short code to resolve.

        Returns:
            The full URI it points to.

        """
        return self._store.short_get(code=code)

    @override
    def delete(self, *, code: str) -> str:
        """Remove a persistent short code.

        Args:
            code: Short code to remove.

        Returns:
            The URI it pointed to.

        """
        return self._store.short_delete(code=code)

    @override
    def items(self) -> tuple[tuple[str, str], ...]:
        """List persistent short codes.

        Returns:
            The stored ``(code, uri)`` mappings.

        """
        return self._store.short_items()
