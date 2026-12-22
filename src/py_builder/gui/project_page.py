"""Step 1: choose the project folder."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDropEvent
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .theme import set_property


class DropZone(QFrame):
    """A box that accepts a dropped folder and also opens a folder picker on request."""

    folderDropped = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("dropZone")
        self.setAcceptDrops(True)
        self.setMinimumHeight(170)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(10)
        self.title = QLabel("Drop your project folder here")
        self.title.setObjectName("pageTitle")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint = QLabel("Py Builder only reads the folder at this step. Nothing is copied or uploaded.")
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint.setWordWrap(True)
        set_property(self.hint, "muted", True)
        self.browse = QPushButton("Choose folder…")
        self.browse.setProperty("primary", True)
        layout.addWidget(self.title)
        layout.addWidget(self.hint)
        layout.addWidget(self.browse, alignment=Qt.AlignmentFlag.AlignCenter)

    @staticmethod
    def _folder_from(event: QDragEnterEvent | QDropEvent) -> str | None:
        for url in event.mimeData().urls():
            if url.isLocalFile() and Path(url.toLocalFile()).is_dir():
                return url.toLocalFile()
        return None

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802 (Qt name)
        if self._folder_from(event):
            set_property(self, "active", True)
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:  # noqa: N802
        set_property(self, "active", False)
        event.accept()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        set_property(self, "active", False)
        folder = self._folder_from(event)
        if folder:
            event.acceptProposedAction()
            self.folderDropped.emit(folder)
        else:
            event.ignore()


class ProjectPage(QWidget):
    folderSelected = Signal(str)

    def __init__(self, recent_folders: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        heading = QLabel("Choose your project")
        heading.setObjectName("pageTitle")
        layout.addWidget(heading)

        self.drop_zone = DropZone()
        self.drop_zone.folderDropped.connect(self.folderSelected)
        self.drop_zone.browse.clicked.connect(self._browse)
        layout.addWidget(self.drop_zone)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.hide()
        layout.addWidget(self.status)

        self.recent_label = QLabel("Recent projects")
        set_property(self.recent_label, "muted", True)
        self.recent = QListWidget()
        self.recent.setMaximumHeight(140)
        self.recent.itemActivated.connect(lambda item: self.folderSelected.emit(item.data(Qt.ItemDataRole.UserRole)))
        layout.addWidget(self.recent_label)
        layout.addWidget(self.recent)
        layout.addStretch(1)
        self.set_recent(recent_folders)

    def set_recent(self, folders: list[str]) -> None:
        self.recent.clear()
        for folder in folders:
            item = QListWidgetItem(Path(folder).name or folder)
            item.setData(Qt.ItemDataRole.UserRole, folder)
            item.setToolTip(folder)
            self.recent.addItem(item)
        has_recent = bool(folders)
        self.recent.setVisible(has_recent)
        self.recent_label.setVisible(has_recent)

    def set_busy(self, busy: bool, folder: str = "") -> None:
        self.drop_zone.setEnabled(not busy)
        self.recent.setEnabled(not busy)
        if busy:
            self.show_status(f"Analyzing {folder}…", "info")
        elif self.status.property("level") == "info":
            self.status.hide()

    def show_status(self, message: str, level: str) -> None:
        self.status.setText(message)
        set_property(self.status, "level", level)
        self.status.show()

    def _browse(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose your project folder")
        if folder:
            self.folderSelected.emit(folder)
