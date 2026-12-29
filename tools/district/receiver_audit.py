# Copyright (c) 2026 Project contributors.
"""Bounded, unprivileged receiver observations for invitation redemptions."""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from json import dumps
from sqlite3 import connect
from typing import TYPE_CHECKING, Final, final

from .storage import DistrictDatabase

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from .json_config import JsonValue


@final
class Constants:
    """Group audit bounds and recognized passive request hints.

    Attributes:
        value_limit: Maximum characters retained for one observed value.
        headers: Passive HTTP headers retained when supplied by a receiver.

    """

    value_limit: Final[int] = 512
    headers: Final[tuple[str, ...]] = (
        "user-agent",
        "accept-language",
        "sec-ch-ua",
        "sec-ch-ua-platform",
        "sec-ch-ua-mobile",
        "sec-ch-ua-arch",
        "x-forwarded-for",
        "forwarded",
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class ReceiverFingerprint:
    """Transparent receiver facts available without elevated privileges.

    Attributes:
        identifier: Pseudonymous digest of the observed facts.
        peer: Direct network peer observed by the District server.
        transport: Request transport such as ``https`` or ``http``.
        hints: Bounded browser, language, platform, and proxy hints.

    """

    identifier: str
    peer: str
    transport: str
    hints: dict[str, str]

    @classmethod
    def from_http(
        cls,
        *,
        peer: str,
        transport: str,
        headers: Mapping[str, str],
    ) -> ReceiverFingerprint:
        """Build a passive fingerprint from one HTTP request.

        Args:
            peer: Directly observed network peer.
            transport: Request URL scheme.
            headers: Case-insensitive request headers.

        Returns:
            Bounded pseudonymous observation.

        """
        hints: dict[str, str] = {
            name: value[: Constants.value_limit]
            for name in Constants.headers
            if (value := headers.get(name, ""))
        }
        document: str = dumps(
            obj={"peer": peer, "transport": transport, "hints": hints},
            separators=(",", ":"),
            sort_keys=True,
        )
        return cls(
            identifier=sha256(
                data=document.encode(encoding="utf-8"),
            ).hexdigest(),
            peer=peer[: Constants.value_limit],
            transport=transport[: Constants.value_limit],
            hints=hints,
        )

    def as_json(self) -> dict[str, JsonValue]:
        """Render the transparent audit payload.

        Returns:
            JSON-compatible observation.

        """
        serialized_hints: dict[str, JsonValue] = {**self.hints}
        return {
            "id": self.identifier,
            "peer": self.peer,
            "transport": self.transport,
            "hints": serialized_hints,
        }


@final
class ReceiverAuditStore:
    """Persist one bounded observation per invitation use in SQLite."""

    def __init__(self, *, home: Path) -> None:
        """Bind the audit store to the canonical District database.

        Args:
            home: District state owner.

        """
        self._path: Path = DistrictDatabase(home=home).path
        with closing(thing=connect(database=self._path)) as database, database:
            _ = database.execute(
                "CREATE TABLE IF NOT EXISTS invitation_receiver_audit("
                "invitation_id TEXT NOT NULL,use_number INTEGER NOT NULL,"
                "receiver TEXT NOT NULL,fingerprint_id TEXT NOT NULL,"
                "observed_at TEXT NOT NULL,fingerprint_json TEXT NOT NULL,"
                "PRIMARY KEY(invitation_id,use_number))",
            )

    def record(
        self,
        *,
        invitation_id: str,
        use_number: int,
        receiver: str,
        fingerprint: ReceiverFingerprint,
        observed_at: datetime | None = None,
    ) -> None:
        """Persist one receiver observation.

        Args:
            invitation_id: Redeemed capability identifier.
            use_number: Monotonic use number assigned atomically.
            receiver: Derived private receiver instance label.
            fingerprint: Passive, unprivileged request observation.
            observed_at: Optional deterministic timestamp for tests.

        """
        stamp: datetime = (
            datetime.now(tz=UTC) if observed_at is None else observed_at
        )
        with closing(thing=connect(database=self._path)) as database, database:
            _ = database.execute(
                "INSERT OR REPLACE INTO invitation_receiver_audit("
                "invitation_id,use_number,receiver,fingerprint_id,"
                "observed_at,fingerprint_json) VALUES(?,?,?,?,?,?)",
                (
                    invitation_id,
                    use_number,
                    receiver,
                    fingerprint.identifier,
                    stamp.isoformat(),
                    dumps(
                        obj=fingerprint.as_json(),
                        separators=(",", ":"),
                        sort_keys=True,
                    ),
                ),
            )
