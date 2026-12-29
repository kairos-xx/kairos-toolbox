# Copyright (c) 2026 Project contributors.
"""Observer authorization persistence tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from secrets import token_hex
from typing import TYPE_CHECKING

from district.observer_authorization import (
    ObserverAuthorizationRequest,
    ObserverAuthorizationStore,
)

from .helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path

    from district.json_config import JsonValue
    from district.observer_authorization import ObserverAuthorization


def _request(*, expires_at: datetime) -> ObserverAuthorizationRequest:
    """Build one representative authorization request.

    Args:
        expires_at: Expiration timestamp.

    Returns:
        Authorization request fixture.

    """
    return ObserverAuthorizationRequest(
        session_id="s1",
        observer="phone",
        kind="web",
        invitation_id="i1",
        expires_at=expires_at,
        scopes={"surface": "observe"},
        fingerprint={"ip": "127.0.0.1"},
    )


def test_authorization_lifecycle(tmp_path: Path) -> None:
    """Issue, serialize, list, resolve, revoke and reject credentials.

    Args:
        tmp_path: Isolated District home.

    """
    store: ObserverAuthorizationStore = ObserverAuthorizationStore(
        home=tmp_path,
    )
    issued: ObserverAuthorization = store.issue(
        request=_request(expires_at=datetime.now(tz=UTC) + timedelta(hours=1)),
    )
    check(condition=bool(issued.token), reason="issue returns the clear token")
    expect(actual=issued.session_id, expected="s1")
    public: dict[str, JsonValue] = issued.as_json()
    check(
        condition="token" not in public,
        reason="management JSON hides credentials",
    )
    expect(actual=public["observer"], expected="phone")
    resolved: ObserverAuthorization | None = store.get(token=issued.token)
    check(condition=resolved is not None, reason="fresh credentials resolve")
    if resolved is not None:
        expect(actual=resolved.token, expected="")
        expect(actual=resolved.scopes, expected={"surface": "observe"})
    expect(actual=len(store.list()), expected=1)
    expect(actual=store.revoke(authorization_id="missing"), expected=False)
    expect(actual=store.revoke(authorization_id=issued.id), expected=True)
    expect(actual=store.get(token=issued.token), expected=None)
    unknown: str = token_hex(nbytes=4)
    expect(actual=store.get(token=unknown), expected=None)


def test_expired_authorization_is_rejected(tmp_path: Path) -> None:
    """Expired credentials remain manageable but cannot authorize access.

    Args:
        tmp_path: Isolated District home.

    """
    store: ObserverAuthorizationStore = ObserverAuthorizationStore(
        home=tmp_path,
    )
    issued: ObserverAuthorization = store.issue(
        request=_request(
            expires_at=datetime.now(tz=UTC) - timedelta(seconds=1),
        ),
    )
    expect(actual=store.get(token=issued.token), expected=None)
    listed: tuple[ObserverAuthorization, ...] = store.list()
    expect(actual=len(listed), expected=1)
    expect(actual=listed[0].id, expected=issued.id)
