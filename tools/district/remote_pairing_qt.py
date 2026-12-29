# Copyright (c) 2026 Project contributors.
"""Native PySide approval window for remote District pairing."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QInputDialog,
    QLineEdit,
    QWidget,
)

from .remote_pairing_api import (
    ApprovalCodeApi,
    ApprovalSource,
    ApprovalSubmission,
)

if TYPE_CHECKING:
    from pathlib import Path

    from PySide6.QtCore import QCoreApplication


def run_approval_window(*, home: Path, request_id: str) -> int:
    """Ask the host for the six-digit code.

    Args:
        home: District home directory.
        request_id: Pending approval identity.

    Returns:
        Zero when approved, one otherwise.

    """
    instance: QCoreApplication | None = QApplication.instance()
    application: QApplication = (
        instance if isinstance(instance, QApplication) else QApplication([])
    )
    parent: QWidget = QWidget()
    dialog: QInputDialog = QInputDialog(parent)
    dialog.setWindowTitle("Approve District phone")
    dialog.setLabelText("Enter the six-digit code shown on the phone:")
    dialog.setTextEchoMode(QLineEdit.EchoMode.Normal)
    dialog.setOkButtonText("Approve phone")
    dialog.setCancelButtonText("Cancel")
    accepted: bool = dialog.exec() == QDialog.DialogCode.Accepted
    code: str = dialog.textValue()
    _ = application
    if (
        accepted
        and ApprovalCodeApi(home=home)
        .submit(
            submission=ApprovalSubmission(
                request_id=request_id,
                code=code,
                source=ApprovalSource.NATIVE_DIALOG,
            ),
        )
        .approved
    ):
        return 0
    return 1
