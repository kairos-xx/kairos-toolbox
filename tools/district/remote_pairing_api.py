# Copyright (c) 2026 Project contributors.
"""Typed code-submission API shared by native and automated approval inputs."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Final, final

from .remote_pairing import Constants, RemotePairing

if TYPE_CHECKING:
    from pathlib import Path


class ApprovalSource(StrEnum):
    """Known origins of a candidate approval code.

    Attributes:
        NATIVE_DIALOG: Code entered in the native host dialog.
        SMS: Code recognized from an SMS message.
        NOTIFICATION: Code recognized from a notification.
        TEST: Code submitted by an automated test.

    """

    NATIVE_DIALOG = "native-dialog"
    SMS = "sms"
    NOTIFICATION = "notification"
    TEST = "test"


class ApprovalOutcome(StrEnum):
    """Stable outcomes returned to approval input adapters.

    Attributes:
        APPROVED: The code matched and the request was approved.
        INVALID_CODE: The code was malformed for the expected format.
        NOT_APPROVED: The code was well-formed but did not match.

    """

    APPROVED = "approved"
    INVALID_CODE = "invalid-code"
    NOT_APPROVED = "not-approved"


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class ApprovalSubmission:
    """One candidate code received from an input adapter.

    Attributes:
        request_id: Pending request identity.
        code: Candidate six-digit code.
        source: Adapter that supplied the code.

    """

    request_id: str
    code: str
    source: ApprovalSource


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class ApprovalDecision:
    """Machine-readable result of a candidate-code submission.

    Attributes:
        outcome: Result of the submission.
        source: Adapter that supplied the code.

    """

    outcome: ApprovalOutcome
    source: ApprovalSource

    @property
    def approved(self) -> bool:
        """Return whether the pending request was approved.

        Returns:
            Whether the decision outcome is approved.

        """
        return self.outcome is ApprovalOutcome.APPROVED


@final
class ApprovalCodeApi:
    """Validate candidate codes before delegating to the pairing store.

    The API deliberately has no public HTTP transport. Native dialogs, tests,
    and future opt-in SMS or notification recognizers call the same local
    contract, while the existing public tunnel cannot submit host approvals.
    """

    _code_length: Final[int] = Constants.code_length

    def __init__(self, *, home: Path) -> None:
        """Bind the API to one District home.

        Args:
            home: Home directory owning District state.

        """
        self._pairing: RemotePairing = RemotePairing(home=home)

    def submit(self, *, submission: ApprovalSubmission) -> ApprovalDecision:
        """Validate and submit one candidate approval code.

        Args:
            submission: Candidate code and its input-source metadata.

        Returns:
            Stable decision suitable for native and automated adapters.

        """
        code: str = submission.code.strip()
        if (
            len(code) != self._code_length
            or not code.isascii()
            or not code.isdigit()
        ):
            return ApprovalDecision(
                outcome=ApprovalOutcome.INVALID_CODE,
                source=submission.source,
            )
        approved: bool = self._pairing.approve(
            request_id=submission.request_id,
            code=code,
        )
        return ApprovalDecision(
            outcome=(
                ApprovalOutcome.APPROVED
                if approved
                else ApprovalOutcome.NOT_APPROVED
            ),
            source=submission.source,
        )
