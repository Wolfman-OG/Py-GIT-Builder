"""Sign in to GitHub with the device flow: show a code, the user approves it on github.com."""

from __future__ import annotations

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..github import DeviceCode, GitHubError, GitHubSession
from .theme import set_property

HELP_TEXT = (
    "Py Builder signs in through a GitHub OAuth app. Create one at github.com/settings/developers "
    "(New OAuth App), tick \u201cEnable Device Flow\u201d, and paste its Client ID here. "
    "The Client ID is public; there is no secret to store."
)


class _Signals(QObject):
    code = Signal(object)
    done = Signal(str, str)  # login, error


class _LoginTask(QRunnable):
    def __init__(self, session: GitHubSession) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.session = session
        self.signals = _Signals()
        self.cancelled = False

    def run(self) -> None:
        try:
            client = self.session.client()
            code = client.start_device_login()
            self.signals.code.emit(code)
            token = client.finish_device_login(code, cancelled=lambda: self.cancelled)
            login = client.current_user()
            self.session.sign_in(token, login)
        except GitHubError as error:
            self.signals.done.emit("", str(error))
        except Exception as error:
            self.signals.done.emit("", f"Sign-in failed: {error}")
        else:
            self.signals.done.emit(login, "")


class GitHubSignInDialog(QDialog):
    signedIn = Signal(str)

    def __init__(self, session: GitHubSession, parent: QWidget | None = None, open_browser: bool = True) -> None:
        super().__init__(parent)
        self.setWindowTitle("Sign in to GitHub")
        self.setMinimumWidth(520)
        self._session = session
        self._open_browser = open_browser
        self._task: _LoginTask | None = None
        self._code: DeviceCode | None = None

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        self.message = QLabel("Sign in so Py Builder can build your app on GitHub for Windows, macOS and Linux.")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)

        self.client_label = QLabel("GitHub app Client ID")
        set_property(self.client_label, "muted", True)
        self.client_id = QLineEdit(session.settings.github_client_id)
        self.client_id.setPlaceholderText("For example Iv1.0123456789abcdef")
        self.help = QLabel(HELP_TEXT)
        self.help.setWordWrap(True)
        self.help.setMinimumHeight(72)
        set_property(self.help, "muted", True)
        for widget in (self.client_label, self.client_id, self.help):
            layout.addWidget(widget)

        self.code_label = QLabel("")
        self.code_label.setObjectName("deviceCode")
        self.code_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.code_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.code_label.hide()
        layout.addWidget(self.code_label)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.hide()
        layout.addWidget(self.status)

        row = QHBoxLayout()
        self.start_button = QPushButton("Get a code")
        self.start_button.setProperty("primary", True)
        self.start_button.clicked.connect(self.start)
        self.open_button = QPushButton("Open GitHub")
        self.open_button.clicked.connect(self._open_verification)
        self.open_button.hide()
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        row.addWidget(self.start_button)
        row.addWidget(self.open_button)
        row.addStretch(1)
        row.addWidget(self.cancel_button)
        layout.addLayout(row)

    def _show_status(self, text: str, level: str = "info") -> None:
        self.status.setText(text)
        set_property(self.status, "level", level)
        self.status.show()
        self.adjustSize()

    def start(self) -> None:
        if self._task is not None:
            return
        self._session.settings.github_client_id = self.client_id.text().strip()
        self._session.settings.save()
        self.start_button.setEnabled(False)
        self._show_status("Contacting GitHub\u2026")
        task = _LoginTask(self._session)
        task.signals.code.connect(self._on_code)
        task.signals.done.connect(self._on_done)
        self._task = task
        QThreadPool.globalInstance().start(task)

    def _on_code(self, code: DeviceCode) -> None:
        self._code = code
        self.code_label.setText(code.user_code)
        self.code_label.show()
        self.open_button.show()
        self._show_status(
            f"Enter this code at {code.verification_uri}, then approve Py Builder. "
            "This window continues by itself."
        )
        QGuiApplication.clipboard().setText(code.user_code)
        self.adjustSize()
        if self._open_browser:
            self._open_verification()

    def _open_verification(self) -> None:
        if self._code is not None:
            QDesktopServices.openUrl(QUrl(self._code.verification_uri))

    def _on_done(self, login: str, error: str) -> None:
        self._task = None
        if error:
            self.start_button.setEnabled(True)
            self.code_label.hide()
            self.open_button.hide()
            self._show_status(error, "error")
            return
        self.signedIn.emit(login)
        self.accept()

    def reject(self) -> None:
        if self._task is not None:
            self._task.cancelled = True
            QThreadPool.globalInstance().waitForDone(3000)
        super().reject()
