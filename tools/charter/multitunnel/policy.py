# Copyright (c) 2026 MultiTunnel contributors.
"""Per-route HTTP and WebSocket access rules layered over service policy."""

from __future__ import annotations

from dataclasses import dataclass
from sqlite3 import connect
from typing import TYPE_CHECKING, Final, final

if TYPE_CHECKING:
    from pathlib import Path

    from tools.charter.multitunnel.auth import Principal


@final
class Constants:
    """Allowlisted rule values.

    Attributes:
        methods: HTTP and WebSocket method identifiers.
        actions: Accepted authorization actions.

    """

    methods: Final[frozenset[str]] = frozenset(
        {
            "*",
            "GET",
            "POST",
            "PUT",
            "PATCH",
            "DELETE",
            "HEAD",
            "OPTIONS",
            "WEBSOCKET",
        },
    )
    actions: Final[frozenset[str]] = frozenset(
        {"deny", "authenticated", "allow_subject", "allow_email"},
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Rule:
    """One validated route authorization rule.

    Attributes:
        method: HTTP method, WEBSOCKET or wildcard.
        prefix: Absolute URL path prefix.
        action: Deny, require login, or check verified identity.
        value: Allowed subject/email for identity-specific rules.

    """

    method: str
    prefix: str
    action: str
    value: str = ""

    def __post_init__(self) -> None:
        """Enforce safe path boundaries and explicit identity constraints.

        Raises:
            ValueError: Unsupported route rule.

        """
        if (
            self.method not in Constants.methods
            or self.action not in Constants.actions
            or not self.prefix.startswith("/")
            or "?" in self.prefix
            or "#" in self.prefix
            or "//" in self.prefix
            or (self.action.startswith("allow_") and not self.value)
        ):
            msg: str = "Invalid route access rule"
            raise ValueError(msg)


@final
class PolicyStore:
    """Persist deny-first route rules.

    Persist deny-first route rules, scoped independently per upstream
    service.
    """

    def __init__(self, *, path: Path) -> None:
        """Open a protected SQLite policy database.

        Args:
            path: Policy database.

        """
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path: Path = path
        with connect(database=path, timeout=10) as db:
            _ = db.execute("""CREATE TABLE IF NOT EXISTS route_rules (
                service TEXT NOT NULL, method TEXT NOT NULL,
                prefix TEXT NOT NULL,
                action TEXT NOT NULL, value TEXT NOT NULL,
                PRIMARY KEY(service, method, prefix, action, value))""")
        path.chmod(mode=0o600)

    def reconcile(self, *, service: str, rules: tuple[Rule, ...]) -> None:
        """Atomically replace the route policies for one service.

        Args:
            service: Service identifier.
            rules: Complete desired rule set.

        """
        with connect(database=self.path, timeout=10) as db:
            _ = db.execute("BEGIN IMMEDIATE")
            _ = db.execute(
                "DELETE FROM route_rules WHERE service=?",
                (service,),
            )
            _ = db.executemany(
                "INSERT INTO route_rules VALUES (?, ?, ?, ?, ?)",
                [
                    (
                        service,
                        rule.method,
                        rule.prefix,
                        rule.action,
                        rule.value,
                    )
                    for rule in rules
                ],
            )

    def permits(
        self,
        *,
        service: str,
        method: str,
        path: str,
        principal: Principal | None,
    ) -> bool:
        """Evaluate the most specific matching path.

        Evaluate the most specific matching path, denying
        equal-specificity conflicts.

        Args:
            service: Configured local service.
            method: HTTP or WebSocket method.
            path: Request URL path.
            principal: Verified OAuth session, if available.

        Returns:
            Whether the route rule permits the request, defaulting to
            existing service policy.

        """
        with connect(database=self.path, timeout=10) as db:
            matches: list[tuple[str, str, str, str]] = db.execute(
                """SELECT method, prefix, action, value FROM route_rules
                    WHERE service=? AND (method=? OR method='*')
                    ORDER BY length(prefix) DESC""",
                (service, method),
            ).fetchall()
        relevant: list[tuple[str, str, str, str]] = [
            item
            for item in matches
            if path == item[1]
            or (
                path.startswith(item[1])
                and (
                    item[1].endswith("/")
                    or path[len(item[1]) :].startswith("/")
                )
            )
        ]
        if not relevant:
            return True
        most_specific: int = len(relevant[0][1])
        active: list[tuple[str, str, str, str]] = [
            item for item in relevant if len(item[1]) == most_specific
        ]
        return all(
            item[2] != "deny"
            and principal is not None
            and (
                item[2] == "authenticated"
                or (
                    item[2] == "allow_subject" and principal.subject == item[3]
                )
                or (
                    item[2] == "allow_email"
                    and principal.email.casefold() == item[3].casefold()
                )
            )
            for item in active
        )
