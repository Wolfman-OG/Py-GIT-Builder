"""Step 3: choose where to build and for which systems."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QGroupBox, QLabel, QRadioButton, QVBoxLayout, QWidget

from ..generators import TARGETS
from ..jobs import minutes_estimate
from .theme import set_property

GITHUB = "github"
LOCAL = "local"


class TargetsPage(QWidget):
    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        heading = QLabel("Where to build")
        heading.setObjectName("pageTitle")
        layout.addWidget(heading)
        note = QLabel(
            "Building on GitHub makes the app for several systems at once, because each system "
            "is built on its own machine there. Your project is uploaded to a private repository "
            "in your GitHub account and stays there between builds."
        )
        note.setWordWrap(True)
        set_property(note, "muted", True)
        layout.addWidget(note)

        self.github_radio = QRadioButton("On GitHub, for the systems ticked below")
        self.local_radio = QRadioButton("On this computer only")
        self.github_radio.setChecked(True)
        layout.addWidget(self.github_radio)

        box = QGroupBox("Systems")
        box_layout = QVBoxLayout(box)
        self.boxes: dict[str, QCheckBox] = {}
        for target in TARGETS:
            check = QCheckBox(target.label)
            check.setChecked(True)
            check.toggled.connect(self._changed)
            self.boxes[target.id] = check
            box_layout.addWidget(check)
        layout.addWidget(box)
        layout.addWidget(self.local_radio)

        self.estimate = QLabel("")
        self.estimate.setWordWrap(True)
        set_property(self.estimate, "muted", True)
        layout.addWidget(self.estimate)
        self.account = QLabel("")
        self.account.setWordWrap(True)
        layout.addWidget(self.account)
        layout.addStretch(1)

        self.github_radio.toggled.connect(self._changed)
        self._update()

    # ---- state ------------------------------------------------------------

    def mode(self) -> str:
        return GITHUB if self.github_radio.isChecked() else LOCAL

    def targets(self) -> list[str]:
        return [tid for tid, box in self.boxes.items() if box.isChecked()]

    def set_targets(self, targets: list[str]) -> None:
        for tid, box in self.boxes.items():
            box.blockSignals(True)
            box.setChecked(tid in targets)
            box.blockSignals(False)
        self._update()
        self.changed.emit()

    def set_account(self, signed_in: bool, login: str) -> None:
        if self.mode() == LOCAL:
            self.account.setText("")
        elif signed_in:
            self.account.setText(f"Signed in to GitHub as {login or 'your account'}.")
        else:
            self.account.setText("You are not signed in to GitHub. Use \u201cSign in to GitHub\u201d at the top of the window.")
        set_property(self.account, "level", "info" if signed_in else "warning")

    def problem(self) -> str:
        """Why the user cannot continue, or an empty string."""
        if self.mode() == GITHUB and not self.targets():
            return "Tick at least one system."
        return ""

    def _changed(self, *_args) -> None:
        self._update()
        self.changed.emit()

    def _update(self) -> None:
        github = self.mode() == GITHUB
        for box in self.boxes.values():
            box.setEnabled(github)
        self.estimate.setText(minutes_estimate(self.targets()) if github and self.targets() else "")
