"""Native PySide6 renderer for the Maire installer wizard."""

from __future__ import annotations

from pathlib import Path
from textwrap import dedent
from typing import TYPE_CHECKING, Final, cast, final

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayoutItem,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from maire.model import Answers, AnswerValue

if TYPE_CHECKING:
    from collections.abc import Mapping

    from PySide6.QtCore import QCoreApplication

    from maire.tree import Field, Page

    from .protocol import Choice


@final
class QtConstants:
    """Stable visual constants for the compact installer shell.

    Attributes:
        width: Minimum dialog width in pixels.
        height: Minimum dialog height in pixels.
        content_margin: Outer padding around dialog content in pixels.
        field_spacing: Vertical gap between dialog sections in pixels.

    """

    width: Final[int] = 640
    height: Final[int] = 520
    content_margin: Final[int] = 32
    field_spacing: Final[int] = 16


class InstallerDialog(QDialog):
    """One durable native window reused through the installation flow."""

    def __init__(self, *, title: str) -> None:
        """Create the installer window.

        Args:
            title: Product name shown in the title bar.

        """
        super().__init__()
        self.setWindowTitle(title)
        self.setMinimumSize(QtConstants.width, QtConstants.height)
        self.setModal(True)
        self._root: QVBoxLayout = QVBoxLayout(self)
        self._root.setContentsMargins(
            QtConstants.content_margin,
            QtConstants.content_margin,
            QtConstants.content_margin,
            QtConstants.content_margin,
        )
        self._root.setSpacing(QtConstants.field_spacing)
        self.heading: QLabel = QLabel()
        self.heading.setObjectName("heading")
        self.heading.setWordWrap(True)
        self._root.addWidget(self.heading)
        self.status: QLabel = QLabel()
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        self._root.addWidget(self.status)
        self.body: QWidget = QWidget()
        self.body_layout: QVBoxLayout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        self.body_layout.setSpacing(QtConstants.field_spacing)
        scroll: QScrollArea = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(self.body)
        self._root.addWidget(scroll, 1)
        self.progress_bar: QProgressBar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.hide()
        self._root.addWidget(self.progress_bar)
        actions: QHBoxLayout = QHBoxLayout()
        actions.addStretch(1)
        self.secondary: QPushButton = QPushButton("Cancel")
        self.secondary.clicked.connect(self.reject)
        actions.addWidget(self.secondary)
        self.primary: QPushButton = QPushButton("Continue")
        self.primary.setDefault(True)
        self.primary.clicked.connect(self.accept)
        actions.addWidget(self.primary)
        self._root.addLayout(actions)
        self.setStyleSheet(_style())

    def clear_body(self) -> None:
        """Remove controls belonging to the previous page."""
        while (
            item := cast(
                typ="QLayoutItem | None",
                val=self.body_layout.takeAt(0),
            )
        ) is not None:
            widget: QWidget | None = cast(
                typ="QWidget | None",
                val=item.widget(),
            )
            if widget is not None:
                widget.deleteLater()


@final
class QtRenderer:
    """Render declarative Maire fields with accessible Qt controls."""

    def __init__(self, *, application_name: str = "Installer") -> None:
        """Create or reuse the Qt application and its one installer window.

        Args:
            application_name: Product name used for the window title.

        """
        instance: QCoreApplication | None = QApplication.instance()
        self._application: QApplication = (
            instance
            if isinstance(instance, QApplication)
            else QApplication([])
        )
        self._dialog: InstallerDialog = InstallerDialog(title=application_name)
        self._controls: dict[str, QWidget] = {}

    def show_page(
        self,
        *,
        page: Page,
        fields: tuple[Field, ...],
        answers: Answers,
        choices: Mapping[str, tuple[Choice, ...]],
    ) -> Answers:
        """Show one page and return its collected answers.

        Args:
            page: Declarative page.
            fields: Fields currently visible on the page.
            answers: Answers already collected.
            choices: Runtime choices by provider name.

        Returns:
            A new immutable answer set.

        Raises:
            RuntimeError: When the user cancels the installer.

        """
        self._dialog.clear_body()
        self._controls.clear()
        self._dialog.heading.setText(page.title)
        self._dialog.status.setText(_page_support(page_id=page.id))
        self._dialog.progress_bar.setVisible(page.id == "progress")
        self._dialog.secondary.setVisible(page.id not in ("done", "progress"))
        self._dialog.primary.setText(page.action or "Continue")
        for field in fields:
            self._add_field(field=field, answers=answers, choices=choices)
        if self._dialog.exec() != QDialog.DialogCode.Accepted:
            msg: str = "installation cancelled by the user"
            raise RuntimeError(msg)
        values: dict[str, AnswerValue] = dict(answers.values)
        for field in fields:
            if field.kind not in ("info", "summary", "progress"):
                values[field.id] = self._value(field=field)
        return Answers(values=values)

    def progress(self, *, label: str, fraction: float) -> None:
        """Update progress while keeping the native event loop responsive.

        Args:
            label: Concrete work currently running.
            fraction: Honest completed fraction from zero through one.

        """
        self._dialog.heading.setText("Installing")
        self._dialog.status.setText(label)
        self._dialog.progress_bar.show()
        progress: int = round(number=max(0.0, min(1.0, fraction)) * 100)
        self._dialog.progress_bar.setValue(progress)
        if self._dialog.body_layout.count() == 0:
            phases: QLabel = QLabel(
                dedent(
                    text="""\
    1  Check system

    2  Prepare private runtime

    3  Install application

    4  Finish""",
                ),
            )
            phases.setObjectName("phases")
            self._dialog.body_layout.addWidget(phases)
        self._dialog.primary.hide()
        self._dialog.secondary.setVisible(False)
        self._dialog.show()
        self._application.processEvents()

    def finish(self, *, message: str, success: bool) -> None:
        """Show an explicit final state with a useful next action.

        Args:
            message: Outcome and recovery guidance.
            success: Whether installation completed.

        """
        self._dialog.heading.setText(
            "Installation complete" if success else "Installation stopped",
        )
        self._dialog.status.setText(message)
        self._dialog.progress_bar.setValue(100 if success else 0)
        self._dialog.primary.setEnabled(True)
        self._dialog.primary.show()
        self._dialog.primary.setText("Close" if success else "Try again")
        self._dialog.secondary.setVisible(not success)
        self._application.processEvents()

    def _add_field(
        self,
        *,
        field: Field,
        answers: Answers,
        choices: Mapping[str, tuple[Choice, ...]],
    ) -> None:
        """Create one control in reading and focus order.

        Args:
            field: Declarative field being rendered.
            answers: Answers already collected, used for defaults.
            choices: Runtime choices by provider name.

        """
        value: AnswerValue | None = answers.get(field_id=field.id)
        value = field.default if value is None else value
        if field.kind in ("info", "summary"):
            label: QLabel = QLabel(field.label)
            label.setWordWrap(True)
            self._dialog.body_layout.addWidget(label)
            return
        if field.kind == "progress":
            self._dialog.progress_bar.show()
            return
        label = QLabel(field.label)
        label.setWordWrap(True)
        self._dialog.body_layout.addWidget(label)
        control: QWidget
        if field.kind == "checkbox":
            checkbox: QCheckBox = QCheckBox()
            checkbox.setChecked(value is True)
            control = checkbox
        elif field.kind == "choice":
            combo: QComboBox = QComboBox()
            for choice in choices.get(field.choices or "", ()):
                combo.addItem(choice.label, choice.value)
            if (
                isinstance(value, str)
                and (selected := combo.findData(value)) >= 0
            ):
                combo.setCurrentIndex(selected)
            control = combo
        elif field.kind == "checklist":
            listing: QListWidget = QListWidget()
            selected_values: tuple[str, ...] = (
                value if isinstance(value, tuple) else ()
            )
            for choice in choices.get(field.choices or "", ()):
                item: QListWidgetItem = QListWidgetItem(choice.label)
                item.setData(Qt.ItemDataRole.UserRole, choice.value)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(
                    Qt.CheckState.Checked
                    if choice.value in selected_values
                    else Qt.CheckState.Unchecked,
                )
                listing.addItem(item)
            control = listing
        else:
            line: QLineEdit = QLineEdit(
                value if isinstance(value, str) else "",
            )
            if field.kind == "path":
                row: QWidget = QWidget()
                row_layout: QHBoxLayout = QHBoxLayout(row)
                row_layout.setContentsMargins(0, 0, 0, 0)
                row_layout.addWidget(line, 1)
                browse: QPushButton = QPushButton("Browse")
                browse.clicked.connect(
                    lambda _checked=False, target=line, kind=field.path_kind: (
                        _browse(target=target, directory=kind == "dir")
                    ),
                )
                row_layout.addWidget(browse)
                self._dialog.body_layout.addWidget(row)
                control = line
                self._controls[field.id] = control
                return
            control = line
        control.setAccessibleName(field.label)
        self._controls[field.id] = control
        self._dialog.body_layout.addWidget(control)

    def _value(self, *, field: Field) -> AnswerValue:
        """Read one typed value from its Qt control.

        Args:
            field: Declarative field whose control is read.

        Returns:
            The answer value produced by the control.

        """
        control: QWidget = self._controls[field.id]
        if isinstance(control, QCheckBox):
            return control.isChecked()
        if isinstance(control, QComboBox):
            return cast(typ="str", val=control.currentData())
        if isinstance(control, QListWidget):
            listing: QListWidget = control
            return tuple(
                cast(
                    typ="str",
                    val=listing.item(index).data(Qt.ItemDataRole.UserRole),
                )
                for index in range(listing.count())
                if listing.item(index).checkState() == Qt.CheckState.Checked
            )
        return cast(typ="QLineEdit", val=control).text()


def _page_support(*, page_id: str) -> str:
    """Return concise supporting text for a known installer state.

    Args:
        page_id: Stable page identifier.

    Returns:
        Supporting text, or an empty string for unknown pages.

    """
    messages: dict[str, str] = {
        "welcome": "A private runtime is used when your system needs one.",
        "scope": (
            "User scope is recommended and does not require "
            "administrator access."
        ),
        "interpreter": "Automatic setup keeps this installation isolated.",
        "aliases": (
            "Aliases make the installed command available in new shells."
        ),
        "components": (
            "Choose only the integrations you want District to manage."
        ),
        "summary": "Nothing changes until you choose Install.",
        "progress": "You can keep this window open while setup completes.",
        "done": "The application is ready to use.",
    }
    return messages.get(page_id, "")


def _browse(*, target: QLineEdit, directory: bool) -> None:
    """Choose a file or directory and update a path field.

    Args:
        target: Line edit receiving the chosen path.
        directory: Whether to choose a directory instead of a file.

    """
    selected: str = (
        QFileDialog.getExistingDirectory(parent=target)
        if directory
        else QFileDialog.getOpenFileName(parent=target)[0]
    )
    if selected:
        target.setText(selected)


def _style() -> str:
    """Read the packaged native installer style on window creation.

    Returns:
        The Qt stylesheet text shipped beside this module.

    """
    return (Path(__file__).parent / "installer.qss").read_text(
        encoding="utf-8",
    )
