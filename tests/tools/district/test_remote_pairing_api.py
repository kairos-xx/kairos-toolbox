# Copyright (c) 2026 Project contributors.
"""Test the local approval-code API used by native and future recognizers."""

from __future__ import annotations

from typing import TYPE_CHECKING

from district.remote_pairing import RemotePairing
from district.remote_pairing_api import (
    ApprovalCodeApi,
    ApprovalOutcome,
    ApprovalSource,
    ApprovalSubmission,
)

from .helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path

    import pytest
    from district.remote_pairing import PendingApproval
    from district.remote_pairing_api import ApprovalDecision


def test_approval_api_accepts_a_matching_sms_candidate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A future local SMS recognizer can use the same contract as Qt.

    Args:
        tmp_path: Isolated District home.
        monkeypatch: Pytest patch helper.

    """

    def skip_window(_pairing: RemotePairing, *, request_id: str) -> None:
        """Avoid opening Qt during the API contract test.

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
    decision: ApprovalDecision = ApprovalCodeApi(home=tmp_path).submit(
        submission=ApprovalSubmission(
            request_id=pending.request_id,
            code=f"  {pending.code}  ",
            source=ApprovalSource.SMS,
        ),
    )
    check(condition=decision.approved, reason="matching code must approve")
    expect(actual=decision.outcome, expected=ApprovalOutcome.APPROVED)
    expect(actual=decision.source, expected=ApprovalSource.SMS)
    check(
        condition=pairing.consume(
            request_id=pending.request_id,
            session_id="abc123",
        ),
        reason="API approval must unlock only its bound session",
    )


def test_approval_api_rejects_non_ascii_and_malformed_codes(
    tmp_path: Path,
) -> None:
    """Recognizers cannot submit ambiguous or non-six-digit candidates.

    Args:
        tmp_path: Isolated District home.

    """
    api: ApprovalCodeApi = ApprovalCodeApi(home=tmp_path)
    for code in (
        "12345",
        "1234567",
        "".join(chr(value) for value in range(0xFF11, 0xFF17)),
        "12 3456",
        "abcdef",
    ):
        decision: ApprovalDecision = api.submit(
            submission=ApprovalSubmission(
                request_id="request",
                code=code,
                source=ApprovalSource.TEST,
            ),
        )
        expect(actual=decision.outcome, expected=ApprovalOutcome.INVALID_CODE)


def test_approval_api_fails_closed_for_unknown_request(tmp_path: Path) -> None:
    """A well-formed code cannot approve an unknown request.

    Args:
        tmp_path: Isolated District home.

    """
    decision: ApprovalDecision = ApprovalCodeApi(home=tmp_path).submit(
        submission=ApprovalSubmission(
            request_id="unknown-request",
            code="123456",
            source=ApprovalSource.NOTIFICATION,
        ),
    )
    check(condition=not decision.approved, reason="request must exist")
    expect(actual=decision.outcome, expected=ApprovalOutcome.NOT_APPROVED)
