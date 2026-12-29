# Copyright (c) 2026 Project contributors.
"""Test six-digit reverse approval for off-LAN mobile viewers."""

from __future__ import annotations

from typing import TYPE_CHECKING

from district.remote_pairing import Constants, RemotePairing

from .helpers import check

if TYPE_CHECKING:
    from pathlib import Path

    import pytest
    from district.remote_pairing import PendingApproval


def test_remote_code_is_single_use_and_session_bound(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A matching host entry grants one viewer session exactly once.

    Args:
        tmp_path: Isolated District home.
        monkeypatch: Pytest patch helper.

    """

    def skip_window(_pairing: RemotePairing, *, request_id: str) -> None:
        """Avoid opening Qt during the broker unit test.

        Args:
            _pairing: Pairing instance whose window is suppressed.
            request_id: Pending request identity.

        """
        _ = request_id

    monkeypatch.setattr(
        target=RemotePairing,
        name="_open_window",
        value=skip_window,
    )
    pairing: RemotePairing = RemotePairing(home=tmp_path)
    pending: PendingApproval = pairing.create(session_id="abc123")
    check(
        condition=len(pending.code) == Constants.code_length,
        reason="code must have six digits",
    )
    check(condition=pending.code.isdigit(), reason="code must be numeric")
    check(
        condition=not pairing.approve(
            request_id=pending.request_id,
            code="000000" if pending.code != "000000" else "999999",
        ),
        reason="wrong code must not approve",
    )
    check(
        condition=pairing.approve(
            request_id=pending.request_id,
            code=pending.code,
        ),
        reason="matching code must approve",
    )
    check(
        condition=not pairing.consume(
            request_id=pending.request_id,
            session_id="another",
        ),
        reason="approval must stay bound to its requested session",
    )
    check(
        condition=pairing.consume(
            request_id=pending.request_id,
            session_id="abc123",
        ),
        reason="matching mobile poll must consume approval",
    )
    check(
        condition=not pairing.consume(
            request_id=pending.request_id,
            session_id="abc123",
        ),
        reason="approval must be single-use",
    )


def test_invalid_request_identity_is_refused(tmp_path: Path) -> None:
    """A URL-shaped request identity cannot escape or alias the store.

    Args:
        tmp_path: Isolated District home.

    """
    pairing: RemotePairing = RemotePairing(home=tmp_path)
    check(
        condition=not pairing.approve(request_id="../request", code="123456"),
        reason="invalid request identities must fail closed",
    )
