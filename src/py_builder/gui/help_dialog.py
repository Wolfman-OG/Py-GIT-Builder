"""The Help window: the user guide, with screenshots, shown inside the app."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QHBoxLayout, QPushButton, QTextBrowser, QVBoxLayout, QWidget

HELP_DIR = Path(__file__).resolve().parent / "help"
GUIDE = HELP_DIR / "guide.md"


def in_app_version(repo_guide: str) -> str:
    """The repository guide with links to other files turned into plain words.

    The Help window cannot open files from the repository, so a link would go nowhere.
    """
    text = repo_guide.replace("[SIGNING.md](../SIGNING.md)", "SIGNING.md in the Py Builder project on GitHub")
    for name, label in (("BUILD_WINDOWS.md", "Windows"), ("BUILD_MACOS.md", "macOS")):
        text = text.replace(f"[{label}]({name})", f"{label} (docs/{name} in the project on GitHub)")
    return text


def guide_text() -> str:
    try:
        return GUIDE.read_text(encoding="utf-8")
    except OSError:
        return "# Help\n\nThe built-in guide could not be found. Please reinstall Py Builder."


class HelpDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Py Builder help")
        self.resize(820, 720)
        layout = QVBoxLayout(self)
        self.browser = QTextBrowser()
        self.browser.setOpenLinks(False)
        self.browser.setSearchPaths([str(HELP_DIR)])
        self.browser.setMarkdown(guide_text())
        self.browser.anchorClicked.connect(self._link)
        layout.addWidget(self.browser, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        layout.addLayout(row)

    @staticmethod
    def _link(url: QUrl) -> None:
        if url.scheme() in {"http", "https"}:
            QDesktopServices.openUrl(url)
